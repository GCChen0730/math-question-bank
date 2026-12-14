"""Cross-restart usage, with no production paths or model calls."""

from concurrent.futures import ThreadPoolExecutor
import json

import pytest

from mathbank import call_ledger as ledger, usage_totals
from mathbank.settings_api import get_ai_usage


@pytest.fixture(autouse=True)
def isolated_history(tmp_path):
    ledger.reset()
    yield tmp_path / "totals.json"
    ledger.reset()


def test_restart_snapshot_is_numeric_and_never_added_twice(isolated_history):
    path = isolated_history
    assert get_ai_usage()["history"] == {"status": "disabled"}
    ledger.enable_history(path)
    assert not path.exists()
    with ledger.task_scope("private-task", budget=1):
        entry = ledger.begin_call(stage="private-stage", model="private-model", provider="private-provider",
                                  idempotency_key="private-key", stream=True)
        assert ledger.begin_call(idempotency_key="private-key") is None
        ledger.finish_call(entry, status="succeeded")
        assert get_ai_usage()["history"]["unknown_usage_calls"] == 1
        ledger.record_usage({"prompt_tokens": 3}, entry_id=entry)
        ledger.record_usage({"prompt_tokens": 3, "completion_tokens": 5}, entry_id=entry)
        ledger.finish_call(entry, status="succeeded", usage={"completion_tokens": 5})
        with pytest.raises(ledger.CallBudgetExhausted):
            ledger.begin_call()
    ledger.release_task("private-task")
    ledger.enable_history(path)
    ledger.save_history()
    ledger.save_history()
    expected = {"calls": 1, "failed_calls": 0, "usage_known_calls": 1, "unknown_usage_calls": 0,
                "usage": {"prompt_tokens": 3, "completion_tokens": 5}}
    assert json.loads(path.read_text()) == expected
    assert get_ai_usage()["history"] == {"status": "ok", **expected}
    assert get_ai_usage()["usage"]["usage"] == expected["usage"]

    ledger.reset()
    ledger.enable_history(path)
    assert get_ai_usage()["usage"]["calls"] == 0
    assert get_ai_usage()["history"]["calls"] == 1
    with ledger.task_scope("other-task", budget=1):
        entry = ledger.begin_call()
        ledger.finish_call(entry, status="failed", error_type="private-error")
        ledger.finish_call(entry, status="failed")
    assert get_ai_usage()["usage"]["calls"] == 1
    assert json.loads(path.read_text()) == {**expected, "calls": 2, "failed_calls": 1, "unknown_usage_calls": 1}


@pytest.mark.parametrize("contents", [b"{", b"\xff", b" " * 4097, b"[]", b'{"calls":1,"calls":1}',
    b'{"calls":1,"failed_calls":0,"usage_known_calls":0,"unknown_usage_calls":0,"usage":{"secret":1}}',
    b'{"calls":true,"failed_calls":0,"usage_known_calls":0,"unknown_usage_calls":0,"usage":{}}',
    b'{"calls":1,"failed_calls":0,"usage_known_calls":1,"unknown_usage_calls":1,"usage":{}}'])
def test_corrupt_history_is_preserved_without_harming_tasks(isolated_history, contents):
    path = isolated_history
    path.write_bytes(contents)
    ledger.enable_history(path)
    with ledger.task_scope("valid"):
        entry = ledger.begin_call()
        ledger.finish_call(entry, status="succeeded", usage={"total_tokens": 1})
    assert get_ai_usage()["usage"]["calls"] == 1
    assert get_ai_usage()["history"] == {"status": "unavailable"}
    assert path.read_bytes() == contents


def test_failed_write_preserves_previous_snapshot_and_recovers(isolated_history, monkeypatch, capsys):
    path = isolated_history
    ledger.enable_history(path)
    with ledger.task_scope("valid"):
        first = ledger.begin_call()
        ledger.finish_call(first, status="succeeded", usage={"total_tokens": 0})
        previous = path.read_bytes()
        with monkeypatch.context() as patch:
            def fail(*args):
                raise OSError("private-error")
            patch.setattr(usage_totals.os, "replace", fail)
            second = ledger.begin_call()
            ledger.finish_call(second, status="failed")
            report = get_ai_usage()
            assert report["usage"]["calls"] == 2
            assert report["history"]["calls"] == 1
            assert report["history"]["status"] == "write_failed"
            assert path.read_bytes() == previous
            assert list(path.parent.iterdir()) == [path]
            assert "private-error" not in str(capsys.readouterr()) + str(report)
        ledger.save_history()
        assert get_ai_usage()["history"]["status"] == "ok"
        assert json.loads(path.read_text())["calls"] == 2


def test_concurrent_release_and_stream_updates_do_not_duplicate(isolated_history):
    ledger.enable_history(isolated_history)

    def worker(index):
        task = f"task-{index}"
        with ledger.task_scope(task):
            entry = ledger.begin_call(stream=True)
            ledger.finish_call(entry, status="succeeded")
            for _ in range(2):
                ledger.record_usage({"total_tokens": index}, entry_id=entry)
        ledger.release_task(task)

    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(worker, range(15)))
    assert json.loads(isolated_history.read_text()) == {
        "calls": 15, "failed_calls": 0, "unknown_usage_calls": 0, "usage_known_calls": 15,
        "usage": {"total_tokens": sum(range(15))},
    }
    assert get_ai_usage()["usage"]["archived_tasks"] == 15


def test_evicted_entry_receives_late_usage_once(isolated_history, monkeypatch):
    monkeypatch.setattr(ledger, "MAX_ENTRIES_PER_TASK", 1)
    ledger.enable_history(isolated_history)
    with ledger.task_scope("small-window"):
        entry = ledger.begin_call(stream=True)
        ledger.finish_call(entry, status="succeeded")
        ledger.begin_call()
        for _ in range(2):
            ledger.record_usage({"total_tokens": 8}, entry_id=entry)
        assert ledger.summary()["usage"] == {"total_tokens": 8}
        assert get_ai_usage()["history"]["unknown_usage_calls"] == 0
        assert get_ai_usage()["history"]["usage_known_calls"] == 1
