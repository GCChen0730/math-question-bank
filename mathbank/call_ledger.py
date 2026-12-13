"""Task-scoped ledger for billable model calls.

Document imports run in bounded worker threads.  This module records each
HTTP attempt that was actually dispatched, aggregates known token usage, and
enforces one configurable per-document call budget without changing transport
retry, deadline or cancellation semantics.

Recording is opt-in: calls made outside :func:`task_scope` are not stored and
have no budget.  The ledger never stores prompts, responses or credentials.
"""

from __future__ import annotations

from collections import Counter, deque
from collections.abc import Mapping
import contextlib
import contextvars
import datetime as dt
import os
import threading
import warnings
import uuid

DEFAULT_MAX_AI_CALLS_PER_DOCUMENT = 300
MIN_MAX_AI_CALLS_PER_DOCUMENT = 1
MAX_MAX_AI_CALLS_PER_DOCUMENT = 10000
MAX_AI_CALLS_ENV = "MATHBANK_MAX_AI_CALLS_PER_DOCUMENT"
MAX_TASKS = 200
MAX_RECENT_ENTRIES = 80
MAX_ENTRIES_PER_TASK = 600
_USAGE_KEYS = ("prompt_tokens", "completion_tokens", "total_tokens")
_STATUSES = {"started", "succeeded", "failed", "unknown"}


class CallBudgetExhausted(RuntimeError):
    """Raised before a billable dispatch when the task budget is spent."""


def _configured_max_calls(environ: Mapping[str, str], name: str, default: int) -> int:
    raw = environ.get(name)
    if raw is None:
        return default
    text = raw.strip() if isinstance(raw, str) else ""
    # Reject floats, signs and huge integers without echoing the raw setting.
    if 1 <= len(text) <= 5 and text.isascii() and text.isdecimal():
        value = int(text)
        if MIN_MAX_AI_CALLS_PER_DOCUMENT <= value <= MAX_MAX_AI_CALLS_PER_DOCUMENT:
            return value
    warnings.warn(
        f"{name} must be an integer from {MIN_MAX_AI_CALLS_PER_DOCUMENT} to "
        f"{MAX_MAX_AI_CALLS_PER_DOCUMENT}; using default {default}.",
        RuntimeWarning,
        stacklevel=3,
    )
    return default


_POLICY = _configured_max_calls(
    os.environ, MAX_AI_CALLS_ENV, DEFAULT_MAX_AI_CALLS_PER_DOCUMENT
)
MAX_AI_CALLS_PER_DOCUMENT = _POLICY

_CURRENT_TASK: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "mathbank_call_ledger_task", default=None
)
_CURRENT_STAGE: contextvars.ContextVar[str] = contextvars.ContextVar(
    "mathbank_call_ledger_stage", default="chat"
)


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _iso(value: dt.datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")


def normalize_usage(usage) -> dict[str, int]:
    """Return only non-negative integer usage fields; never invent zeros."""

    if not isinstance(usage, Mapping):
        return {}
    result: dict[str, int] = {}
    for key in _USAGE_KEYS:
        value = usage.get(key)
        if type(value) is int and value >= 0:
            result[key] = value
    return result


def _merge_usage(target: dict[str, int], usage: Mapping) -> bool:
    normalized = normalize_usage(usage)
    for key, value in normalized.items():
        target[key] = target.get(key, 0) + value
    return bool(normalized)


class _Entry:
    __slots__ = (
        "entry_id",
        "task_id",
        "stage",
        "provider",
        "model",
        "stream",
        "idempotency_key",
        "status",
        "usage",
        "usage_known",
        "error_type",
        "created_at",
        "updated_at",
        "unknown_counted",
    )

    def __init__(
        self,
        *,
        task_id: str,
        stage: str,
        provider: str,
        model: str,
        stream: bool,
        idempotency_key: str | None,
    ) -> None:
        self.entry_id = uuid.uuid4().hex
        self.task_id = task_id
        self.stage = stage or "chat"
        self.provider = provider or ""
        self.model = model or ""
        self.stream = bool(stream)
        self.idempotency_key = idempotency_key
        self.status = "started"
        self.usage: dict[str, int] = {}
        self.usage_known = False
        self.error_type = ""
        self.created_at = _now()
        self.updated_at = self.created_at
        self.unknown_counted = False

    def public(self) -> dict:
        return {
            "stage": self.stage,
            "provider": self.provider,
            "model": self.model,
            "stream": self.stream,
            "status": self.status,
            "usage": dict(self.usage) if self.usage_known else None,
            "error_type": self.error_type,
            "created_at": _iso(self.created_at),
            "updated_at": _iso(self.updated_at),
        }


class _TaskLedger:
    def __init__(self, task_id: str, budget: int) -> None:
        self.task_id = task_id
        self.budget = max(0, int(budget))
        self.lock = threading.Lock()
        self.calls = 0
        self.by_stage: Counter[str] = Counter()
        self.by_provider: Counter[str] = Counter()
        self.usage: dict[str, int] = {}
        self.usage_known_calls = 0
        self.unknown_usage_calls = 0
        self.failed_calls = 0
        self.entries: dict[str, _Entry] = {}
        self.order: deque[str] = deque()
        self.idempotency: dict[str, str] = {}
        self.started_at = _now()
        self.updated_at = self.started_at

    def entry(self, entry_id: str) -> _Entry | None:
        return self.entries.get(entry_id)

    def begin(
        self,
        *,
        stage: str,
        provider: str,
        model: str,
        stream: bool,
        idempotency_key: str | None,
    ) -> tuple[_Entry, bool]:
        with self.lock:
            if idempotency_key:
                existing = self.idempotency.get(idempotency_key)
                if existing is not None and existing in self.entries:
                    return self.entries[existing], True
            if self.calls >= self.budget:
                raise CallBudgetExhausted("本次文档任务的模型调用预算已用尽。")
            entry = _Entry(
                task_id=self.task_id,
                stage=stage,
                provider=provider,
                model=model,
                stream=stream,
                idempotency_key=idempotency_key,
            )
            self.calls += 1
            self.by_stage[entry.stage] += 1
            self.by_provider[entry.provider or "unknown"] += 1
            self.entries[entry.entry_id] = entry
            self.order.append(entry.entry_id)
            if idempotency_key:
                self.idempotency[idempotency_key] = entry.entry_id
            self.updated_at = entry.created_at
            if len(self.order) > MAX_ENTRIES_PER_TASK:
                dropped = self.order.popleft()
                self.entries.pop(dropped, None)
            return entry, False

    def finish(
        self,
        entry_id: str,
        *,
        status: str,
        usage=None,
        error_type: str = "",
    ) -> None:
        if status not in _STATUSES:
            status = "unknown"
        with self.lock:
            entry = self.entries.get(entry_id)
            if entry is None:
                # The call already counted at dispatch; keep token totals even
                # if the bounded recent-entry window dropped the detail.
                if _merge_usage(self.usage, usage):
                    self.usage_known_calls += 1
                self.updated_at = _now()
                return
            was_failed = entry.status == "failed"
            entry.status = status
            entry.updated_at = _now()
            if error_type:
                entry.error_type = str(error_type)[:80]
            if status == "failed" and not was_failed:
                self.failed_calls += 1
            if _merge_usage(self.usage, usage):
                _merge_usage(entry.usage, usage)
                if not entry.usage_known:
                    self.usage_known_calls += 1
                    if entry.unknown_counted:
                        self.unknown_usage_calls = max(0, self.unknown_usage_calls - 1)
                        entry.unknown_counted = False
                entry.usage_known = True
            if status in {"succeeded", "failed", "unknown"}:
                if not entry.usage_known and not entry.unknown_counted:
                    self.unknown_usage_calls += 1
                    entry.unknown_counted = True
            self.updated_at = entry.updated_at

    def summary(self, *, recent: int) -> dict:
        with self.lock:
            entries = [self.entries[key].public() for key in self.order][-recent:]
            used = self.calls
            return {
                "task_id": self.task_id,
                "calls": used,
                "stages": dict(self.by_stage),
                "providers": dict(self.by_provider),
                "usage": dict(self.usage),
                "usage_known_calls": self.usage_known_calls,
                "unknown_usage_calls": self.unknown_usage_calls,
                "failed_calls": self.failed_calls,
                "budget": {
                    "limit": self.budget,
                    "used": used,
                    "remaining": max(0, self.budget - used),
                    "exhausted": used >= self.budget,
                },
                "started_at": _iso(self.started_at),
                "updated_at": _iso(self.updated_at),
                "entries": entries,
            }


class CallLedger:
    """Process-wide registry of per-task ledgers; all state stays in memory."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._tasks: dict[str, _TaskLedger] = {}
        self._order: deque[str] = deque()

    def task(self, task_id: str) -> _TaskLedger:
        with self._lock:
            ledger = self._tasks.get(task_id)
            if ledger is not None:
                return ledger
            ledger = _TaskLedger(task_id, MAX_AI_CALLS_PER_DOCUMENT)
            self._tasks[task_id] = ledger
            self._order.append(task_id)
            while len(self._order) > MAX_TASKS:
                dropped = self._order.popleft()
                self._tasks.pop(dropped, None)
            return ledger

    def has_task(self, task_id: str) -> bool:
        with self._lock:
            return task_id in self._tasks

    def release_task(self, task_id: str) -> None:
        with self._lock:
            self._tasks.pop(task_id, None)
            try:
                self._order.remove(task_id)
            except ValueError:
                pass

    def reset(self) -> None:
        with self._lock:
            self._tasks.clear()
            self._order.clear()

    def summary(self, task_id: str | None = None, *, recent: int = 20) -> dict:
        target = _CURRENT_TASK.get() if task_id is None else task_id
        if not target:
            return {"task_id": None, "calls": 0, "stages": {}, "providers": {},
                    "usage": {}, "usage_known_calls": 0, "unknown_usage_calls": 0,
                    "failed_calls": 0,
                    "budget": {"limit": None, "used": 0, "remaining": None, "exhausted": False},
                    "entries": []}
        return self.task(target).summary(recent=max(0, min(int(recent), MAX_RECENT_ENTRIES)))


_LEDGER = CallLedger()


@contextlib.contextmanager
def task_scope(task_id: str, *, budget: int | None = None):
    """Bind subsequent model calls to one document task.

    ``budget`` exists for explicit callers and tests; the normal document
    worker uses the process setting resolved from the environment.
    """

    if not isinstance(task_id, str) or not task_id:
        raise ValueError("模型调用台账需要有效的任务标识。")
    limit = MAX_AI_CALLS_PER_DOCUMENT if budget is None else budget
    if type(limit) is not int or not 0 <= limit <= MAX_MAX_AI_CALLS_PER_DOCUMENT:
        raise ValueError("模型调用预算必须是非负整数。")
    ledger = _LEDGER.task(task_id)
    with ledger.lock:
        ledger.budget = limit
    token = _CURRENT_TASK.set(task_id)
    try:
        yield ledger
    finally:
        _CURRENT_TASK.reset(token)


@contextlib.contextmanager
def stage_scope(stage: str):
    """Label calls made inside this block without touching request payloads."""

    token = _CURRENT_STAGE.set(stage or "chat")
    try:
        yield
    finally:
        _CURRENT_STAGE.reset(token)


def current_task_id() -> str | None:
    return _CURRENT_TASK.get()


def ensure_task(task_id: str, *, budget: int | None = None) -> None:
    """Create a zero-call ledger so queued tasks still expose budget data."""

    if not isinstance(task_id, str) or not task_id:
        return
    ledger = _LEDGER.task(task_id)
    if budget is not None:
        if type(budget) is not int or not 0 <= budget <= MAX_MAX_AI_CALLS_PER_DOCUMENT:
            raise ValueError("模型调用预算必须是非负整数。")
        with ledger.lock:
            ledger.budget = budget


def current_stage() -> str:
    return _CURRENT_STAGE.get()


def copy_context() -> contextvars.Context:
    """Copy the current task/stage context for a child worker thread."""

    return contextvars.copy_context()


def begin_call(
    *,
    stage: str | None = None,
    provider: str = "",
    model: str = "",
    stream: bool = False,
    idempotency_key: str | None = None,
) -> str | None:
    """Record one dispatched attempt and return its entry id.

    Returns ``None`` outside a task scope.  Raises ``CallBudgetExhausted``
    before dispatch when the current task budget is spent.  A repeated
    ``idempotency_key`` returns the original entry without counting again.
    """

    task_id = _CURRENT_TASK.get()
    if not task_id:
        return None
    entry, _duplicate = _LEDGER.task(task_id).begin(
        stage=stage or _CURRENT_STAGE.get(),
        provider=provider,
        model=model,
        stream=stream,
        idempotency_key=idempotency_key,
    )
    return entry.entry_id


def finish_call(
    entry_id: str | None,
    *,
    status: str,
    usage=None,
    error_type: str = "",
) -> None:
    task_id = _CURRENT_TASK.get()
    if not entry_id or not task_id:
        return
    _LEDGER.task(task_id).finish(
        entry_id, status=status, usage=usage, error_type=error_type
    )


def record_usage(usage, *, response=None, entry_id: str | None = None) -> None:
    """Attach late usage (streaming) to an already counted attempt."""

    if entry_id is None and response is not None:
        entry_id = getattr(response, "_mathbank_ledger_entry_id", None)
    task_id = _CURRENT_TASK.get()
    if not entry_id or not task_id:
        return
    with _LEDGER.task(task_id).lock:
        entry = _LEDGER.task(task_id).entry(entry_id)
        status = entry.status if entry is not None else "succeeded"
    finish_call(entry_id, status=status, usage=usage)


def attach_entry(response, entry_id: str | None):
    """Best-effort link a response to its ledger entry for late stream usage."""

    if not entry_id or response is None:
        return response
    try:
        setattr(response, "_mathbank_ledger_entry_id", entry_id)
    except Exception:
        pass
    return response


def budget_snapshot(task_id: str | None = None) -> dict:
    target = _CURRENT_TASK.get() if task_id is None else task_id
    if not target:
        return {"limit": None, "used": 0, "remaining": None, "exhausted": False}
    ledger = _LEDGER.task(target)
    with ledger.lock:
        return {"limit": ledger.budget, "used": ledger.calls,
                "remaining": max(0, ledger.budget - ledger.calls),
                "exhausted": ledger.calls >= ledger.budget}


def budget_exhausted(task_id: str | None = None) -> bool:
    return bool(budget_snapshot(task_id)["exhausted"])


def summary(task_id: str | None = None, *, recent: int = 20) -> dict:
    return _LEDGER.summary(task_id, recent=recent)


def has_task(task_id: str) -> bool:
    return _LEDGER.has_task(task_id)


def release_task(task_id: str) -> None:
    _LEDGER.release_task(task_id)


def reset() -> None:
    """Clear in-memory history; used by isolated tests and process restarts."""

    _LEDGER.reset()
