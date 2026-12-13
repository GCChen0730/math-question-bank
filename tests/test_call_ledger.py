"""Per-document AI call ledger: counting, budget, usage and thread context."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
import threading
import time

import pytest

from mathbank import call_ledger


@pytest.fixture(autouse=True)
def _clean_ledger():
    call_ledger.reset()
    yield
    call_ledger.reset()


class FakeResponse:
    def __init__(self, status_code=200, body=None, request_id=""):
        self.status_code = status_code
        self._body = body
        self.headers = {"x-request-id": request_id} if request_id else {}
        self.closed = False

    def json(self):
        if isinstance(self._body, Exception):
            raise self._body
        return self._body

    def close(self):
        self.closed = True


def fake_provider():
    return SimpleNamespace(
        provider_label="test-provider",
        api_key="secret",
        credential_label="密钥",
        chat_completions_url="https://example.invalid/chat",
        api_protocol="chat_completions",
    )


def test_explicit_config_parser_rejects_invalid_values_without_echo(capsys):
    assert call_ledger._configured_max_calls({}, "X", 300) == 300
    assert call_ledger._configured_max_calls({"X": "17"}, "X", 300) == 17
    assert call_ledger._configured_max_calls({"X": " 5 "}, "X", 300) == 5
    for raw in ("0", "10001", "1.5", "+5", "abc", "５"):
        with pytest.warns(RuntimeWarning):
            assert call_ledger._configured_max_calls({"X": raw}, "X", 300) == 300
    assert "5" not in capsys.readouterr().err


def test_normalize_usage_only_accepts_real_non_negative_ints():
    assert call_ledger.normalize_usage(
        {"prompt_tokens": 3, "completion_tokens": 4, "total_tokens": 7}
    ) == {"prompt_tokens": 3, "completion_tokens": 4, "total_tokens": 7}
    assert call_ledger.normalize_usage(
        {"prompt_tokens": True, "completion_tokens": -1, "total_tokens": "9"}
    ) == {}
    assert call_ledger.normalize_usage(None) == {}


def test_calls_outside_task_scope_are_not_recorded():
    assert call_ledger.begin_call(provider="p", model="m") is None
    assert call_ledger.summary()["calls"] == 0
    call_ledger.record_usage({"total_tokens": 5})
    assert call_ledger.summary()["usage"] == {}


def test_counting_usage_and_unknown_usage():
    with call_ledger.task_scope("task-a", budget=5):
        first = call_ledger.begin_call(stage="ocr", provider="p", model="m")
        call_ledger.finish_call(
            first, status="succeeded", usage={"prompt_tokens": 2, "total_tokens": 2}
        )
        second = call_ledger.begin_call(provider="p", model="m")
        call_ledger.finish_call(second, status="failed", error_type="HTTP 500")
        third = call_ledger.begin_call(provider="p", model="m", stream=True)
        call_ledger.finish_call(third, status="succeeded")
        data = call_ledger.summary("task-a")

    assert data["calls"] == 3
    assert data["budget"] == {"limit": 5, "used": 3, "remaining": 2, "exhausted": False}
    assert data["usage"] == {"prompt_tokens": 2, "total_tokens": 2}
    assert data["usage_known_calls"] == 1
    assert data["unknown_usage_calls"] == 2
    assert data["failed_calls"] == 1
    assert [item["stage"] for item in data["entries"]] == ["ocr", "chat", "chat"]
    assert data["entries"][1]["usage"] is None


def test_late_usage_moves_a_call_from_unknown_to_known():
    with call_ledger.task_scope("task-late"):
        entry = call_ledger.begin_call(stream=True)
        call_ledger.attach_entry(FakeResponse(), entry)
        call_ledger.finish_call(entry, status="succeeded")
        assert call_ledger.summary()["unknown_usage_calls"] == 1
        call_ledger.record_usage(
            {"completion_tokens": 8, "total_tokens": 8}, entry_id=entry
        )
        data = call_ledger.summary()
    assert data["usage_known_calls"] == 1
    assert data["unknown_usage_calls"] == 0
    assert data["usage"] == {"completion_tokens": 8, "total_tokens": 8}
    assert data["entries"][0]["usage"] == {"completion_tokens": 8, "total_tokens": 8}


def test_idempotency_key_does_not_double_count_or_spend_budget():
    with call_ledger.task_scope("task-idem", budget=1):
        first = call_ledger.begin_call(idempotency_key="same")
        second = call_ledger.begin_call(idempotency_key="same")
        assert first is not None
        assert second is None
        call_ledger.finish_call(
            first, status="succeeded", usage={"prompt_tokens": 1, "total_tokens": 1}
        )
        assert call_ledger.begin_call(idempotency_key="same") is None
        assert call_ledger.summary()["usage"] == {"prompt_tokens": 1, "total_tokens": 1}
        with pytest.raises(call_ledger.CallBudgetExhausted):
            call_ledger.begin_call(idempotency_key="different")
        assert call_ledger.summary()["calls"] == 1


def test_failed_idempotent_attempt_can_be_retried_and_counted():
    with call_ledger.task_scope("task-idem-retry", budget=3):
        first = call_ledger.begin_call(idempotency_key="same")
        call_ledger.finish_call(first, status="failed", error_type="HTTP 503")
        second = call_ledger.begin_call(idempotency_key="same")
        assert second is not None and second != first
        call_ledger.finish_call(second, status="succeeded")
        data = call_ledger.summary()
    assert data["calls"] == 2
    assert data["failed_calls"] == 1


def test_make_key_is_stable_and_content_free():
    first = call_ledger.make_key("pdf_source_verify", "page-hash", "1,2")
    second = call_ledger.make_key("pdf_source_verify", "page-hash", "1,2")
    other = call_ledger.make_key("pdf_source_verify", "page-hash", "2,3")
    assert first == second
    assert first != other
    assert first.startswith("pdf_source_verify:")
    assert "page-hash" not in first


def test_budget_exhaustion_blocks_next_dispatch():
    with call_ledger.task_scope("task-budget", budget=1):
        call_ledger.begin_call()
        assert call_ledger.budget_exhausted()
        assert call_ledger.budget_snapshot() == {
            "limit": 1,
            "used": 1,
            "remaining": 0,
            "exhausted": True,
        }
        with pytest.raises(call_ledger.CallBudgetExhausted):
            call_ledger.begin_call()


def test_ensure_task_exposes_zero_call_budget_before_work_starts():
    call_ledger.ensure_task("task-queued", budget=4)
    assert call_ledger.has_task("task-queued")
    data = call_ledger.summary("task-queued")
    assert data["calls"] == 0
    assert data["budget"] == {"limit": 4, "used": 0, "remaining": 4, "exhausted": False}


def test_cumulative_summary_keeps_released_task_totals():
    with call_ledger.task_scope("task-cumulative", budget=5):
        entry = call_ledger.begin_call(stage="ocr", provider="p", model="m")
        call_ledger.finish_call(entry, status="succeeded", usage={"total_tokens": 4})
    call_ledger.release_task("task-cumulative")
    assert not call_ledger.has_task("task-cumulative")

    data = call_ledger.cumulative_summary()
    assert data["calls"] == 1
    assert data["usage"] == {"total_tokens": 4}
    assert data["stages"] == {"ocr": 1}
    assert data["tasks"] == 1
    assert data["active_tasks"] == 0
    assert data["archived_tasks"] == 1
    assert data["default_budget"] == call_ledger.MAX_AI_CALLS_PER_DOCUMENT

    with call_ledger.task_scope("task-active"):
        call_ledger.begin_call()
    data = call_ledger.cumulative_summary()
    assert data["calls"] == 2
    assert data["tasks"] == 2
    assert data["active_tasks"] == 1
    assert data["archived_tasks"] == 1


def test_release_and_bounded_registry():
    for index in range(call_ledger.MAX_TASKS + 3):
        call_ledger.ensure_task(f"task-{index}")
    assert call_ledger.has_task(f"task-{call_ledger.MAX_TASKS + 2}")
    assert not call_ledger.has_task("task-0")
    call_ledger.release_task(f"task-{call_ledger.MAX_TASKS + 2}")
    assert not call_ledger.has_task(f"task-{call_ledger.MAX_TASKS + 2}")


def test_child_thread_inherits_task_and_stage_with_copied_context():
    seen = {}

    def worker():
        seen["task"] = call_ledger.current_task_id()
        seen["stage"] = call_ledger.current_stage()
        entry = call_ledger.begin_call(model="child")
        call_ledger.finish_call(entry, status="succeeded", usage={"total_tokens": 3})

    with call_ledger.task_scope("task-thread"):
        with call_ledger.stage_scope("pdf_page"):
            context = call_ledger.copy_context()
            thread = threading.Thread(target=context.run, args=(worker,))
            thread.start()
            thread.join()
        data = call_ledger.summary()

    assert seen == {"task": "task-thread", "stage": "pdf_page"}
    assert data["calls"] == 1
    assert data["stages"] == {"pdf_page": 1}
    assert data["usage"] == {"total_tokens": 3}


def test_plain_thread_does_not_inherit_context():
    seen = {}

    def worker():
        seen["task"] = call_ledger.current_task_id()
        seen["entry"] = call_ledger.begin_call()

    with call_ledger.task_scope("task-plain"):
        thread = threading.Thread(target=worker)
        thread.start()
        thread.join()

    assert seen == {"task": None, "entry": None}


def test_parallel_workers_each_receive_context():
    def worker(_index):
        entry = call_ledger.begin_call(model="parallel")
        time.sleep(0.01)
        call_ledger.finish_call(entry, status="succeeded")
        return call_ledger.current_task_id()

    with call_ledger.task_scope("task-parallel", budget=10):
        executor = ThreadPoolExecutor(max_workers=3)
        futures = [
            executor.submit(call_ledger.copy_context().run, worker, index)
            for index in range(3)
        ]
        assert [future.result() for future in futures] == ["task-parallel"] * 3
        executor.shutdown()

    data = call_ledger.summary("task-parallel")
    assert data["calls"] == 3
    assert data["usage_known_calls"] == 0
    assert data["unknown_usage_calls"] == 3


def test_http_helper_records_success_and_known_usage(monkeypatch):
    response = FakeResponse(body={"usage": {"prompt_tokens": 1, "total_tokens": 6}})
    calls = []

    def fake_post(url, **kwargs):
        calls.append((url, kwargs))
        return response

    monkeypatch.setattr(call_ledger, "_CURRENT_TASK", call_ledger._CURRENT_TASK)
    import mathbank.ai_http as ai_http

    monkeypatch.setattr(ai_http, "robust_request_post", fake_post)
    with call_ledger.task_scope("task-http"):
        with call_ledger.stage_scope("metadata"):
            returned = ai_http.post_chat_completion(
                fake_provider(), {"model": "m", "messages": []}, timeout=10
            )
        data = call_ledger.summary()

    assert returned is response
    assert calls[0][0] == "https://example.invalid/chat"
    assert data["calls"] == 1
    assert data["stages"] == {"metadata": 1}
    assert data["usage"] == {"prompt_tokens": 1, "total_tokens": 6}
    assert data["usage_known_calls"] == 1


def test_http_helper_records_failures_and_never_retries_internally(monkeypatch):
    import mathbank.ai_http as ai_http

    attempts = []

    def fake_post(url, **kwargs):
        attempts.append(url)
        return FakeResponse(status_code=503, request_id="req-1")

    monkeypatch.setattr(ai_http, "robust_request_post", fake_post)
    with call_ledger.task_scope("task-http-fail"):
        with pytest.raises(ai_http.AIProviderHTTPError):
            ai_http.post_chat_completion(
                fake_provider(), {"model": "m", "messages": []}, timeout=10
            )
        data = call_ledger.summary()

    assert len(attempts) == 1
    assert data["calls"] == 1
    assert data["failed_calls"] == 1
    assert data["entries"][0]["error_type"] == "HTTP 503"


def test_http_helper_transport_exception_is_recorded(monkeypatch):
    import mathbank.ai_http as ai_http

    def fake_post(url, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(ai_http, "robust_request_post", fake_post)
    with call_ledger.task_scope("task-http-exc"):
        with pytest.raises(RuntimeError):
            ai_http.post_chat_completion(
                fake_provider(), {"model": "m", "messages": []}, timeout=10
            )
        data = call_ledger.summary()

    assert data["calls"] == 1
    assert data["failed_calls"] == 1
    assert data["entries"][0]["error_type"] == "RuntimeError"


def test_http_helper_budget_exhaustion_happens_before_dispatch(monkeypatch):
    import mathbank.ai_http as ai_http

    attempts = []

    def fake_post(url, **kwargs):
        attempts.append(url)
        return FakeResponse()

    monkeypatch.setattr(ai_http, "robust_request_post", fake_post)
    with call_ledger.task_scope("task-http-budget", budget=1):
        ai_http.post_chat_completion(
            fake_provider(), {"model": "m", "messages": []}, timeout=10
        )
        with pytest.raises(call_ledger.CallBudgetExhausted):
            ai_http.post_chat_completion(
                fake_provider(), {"model": "m", "messages": []}, timeout=10
            )
        data = call_ledger.summary()

    assert len(attempts) == 1
    assert data["calls"] == 1


def test_task_manager_merges_call_ledger_summary():
    from mathbank.task_manager import TaskManager

    manager = TaskManager(max_workers=1, max_queue=1)
    manager.create("task-tm", source="doc.pdf")
    finished = threading.Event()

    def work():
        with call_ledger.stage_scope("ocr"):
            entry = call_ledger.begin_call(provider="p", model="m")
            call_ledger.finish_call(entry, status="succeeded", usage={"total_tokens": 4})
        finished.set()

    manager.submit("task-tm", work)
    assert finished.wait(5)
    assert call_ledger.has_task("task-tm")

    data = manager.snapshot("task-tm")
    assert data["call_ledger"]["calls"] == 1
    assert data["call_ledger"]["stages"] == {"ocr": 1}
    assert data["call_ledger"]["usage"] == {"total_tokens": 4}

    manager.remove("task-tm")
    assert not call_ledger.has_task("task-tm")
    manager.shutdown()

def test_usage_endpoint_reports_process_totals():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from mathbank.settings_api import create_settings_router

    with call_ledger.task_scope("task-endpoint", budget=5):
        entry = call_ledger.begin_call(stage="ocr", provider="p", model="m")
        call_ledger.finish_call(entry, status="succeeded", usage={"prompt_tokens": 2, "total_tokens": 3})

    app = FastAPI()
    app.include_router(create_settings_router())
    response = TestClient(app).get("/api/ai/usage")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "success"
    usage = body["usage"]
    assert usage["calls"] == 1
    assert usage["stages"] == {"ocr": 1}
    assert usage["usage"] == {"prompt_tokens": 2, "total_tokens": 3}
    assert usage["active_tasks"] == 1

def test_document_status_attaches_ledger_summary_without_mutating_task():
    import copy
    import hashlib
    import json

    from mathbank.document_pipeline import _document_status

    host = SimpleNamespace(
        copy=copy,
        hashlib=hashlib,
        json=json,
        PDF_CLOUD_ONLY=False,
        DOCUMENT_PROJECTS=None,
        DOCUMENT_TASK_STORE=None,
        DOCUMENT_TASK_INPUTS={},
        _can_resume_cloud_pdf_partial=lambda *_args: False,
        _can_retry_pdf_split=lambda *_args: False,
    )
    with call_ledger.task_scope("task-status", budget=5):
        entry = call_ledger.begin_call(stage="ocr")
        call_ledger.finish_call(entry, status="succeeded", usage={"total_tokens": 2})
    task = {"status": "completed", "diagnostics": {"kept": True}, "data": []}

    result = _document_status(host, "task-status", task)

    assert result["ledger_summary"]["calls"] == 1
    assert result["diagnostics"]["ledger_summary"]["calls"] == 1
    assert result["diagnostics"]["kept"] is True
    assert task["diagnostics"] == {"kept": True}
