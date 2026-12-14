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
import hashlib
import os
import threading
import warnings
import uuid

from mathbank.usage_totals import UsageTotals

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


def make_key(stage: str, *parts) -> str:
    """Build a stable, content-free idempotency key for one logical request.

    Keys live inside a task ledger, so they only need to be unique per task.
    Hash the material instead of embedding prompts, filenames or provider text.
    """

    label = stage or "chat"
    digest = hashlib.sha256(label.encode("utf-8", errors="surrogatepass"))
    for part in parts:
        digest.update(b"\x00")
        if isinstance(part, bytes):
            digest.update(part)
        else:
            digest.update(str(part).encode("utf-8", errors="surrogatepass"))
    return f"{label}:{digest.hexdigest()}"


def task_key(stage: str, *parts) -> str | None:
    """Return a key only inside a task scope, so interactive calls stay unchanged."""

    return make_key(stage, *parts) if _CURRENT_TASK.get() else None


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
        # A delayed finish or stream usage may outlive the detail window.
        # Retain only unresolved entries, bounded by the dispatch budget.
        self.pending: dict[str, _Entry] = {}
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
                existing_id = self.idempotency.get(idempotency_key)
                existing = self.entries.get(existing_id) if existing_id else None
                if existing is not None and existing.status in {"started", "succeeded"}:
                    return existing, True
                # A failed/unknown attempt contains no reusable result.  A new
                # dispatch with the same logical key is billable and replaces
                # the stale mapping instead of being silently ignored.
                self.idempotency.pop(idempotency_key, None)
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
                dropped_entry = self.entries.pop(dropped, None)
                if dropped_entry is not None and (dropped_entry.status == "started" or
                                                   (dropped_entry.stream and not dropped_entry.usage_known)):
                    self.pending[dropped] = dropped_entry
                dropped_key = getattr(dropped_entry, "idempotency_key", None)
                if dropped_key and self.idempotency.get(dropped_key) == dropped:
                    self.idempotency.pop(dropped_key, None)
            return entry, False

    def finish(
        self,
        entry_id: str,
        *,
        status: str | None,
        usage=None,
        error_type: str = "",
    ) -> None:
        with self.lock:
            entry = self.entries.get(entry_id) or self.pending.get(entry_id)
            if entry is None:
                return
            if status is None or entry.status != "started":
                status = entry.status  # Late usage and duplicate finish callbacks.
            elif status not in _STATUSES:
                status = "unknown"
            was_failed = entry.status == "failed"
            entry.status = status
            entry.updated_at = _now()
            if error_type:
                entry.error_type = str(error_type)[:80]
            if status == "failed" and not was_failed:
                self.failed_calls += 1
            # Provider usage fields are per-request totals, not deltas.
            # A delayed stream callback may fill absent fields, never add twice.
            new_usage = {key: value for key, value in normalize_usage(usage).items()
                         if key not in entry.usage}
            if _merge_usage(self.usage, new_usage):
                entry.usage.update(new_usage)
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
                if entry.usage_known or not entry.stream:
                    self.pending.pop(entry_id, None)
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

    def totals(self) -> dict:
        with self.lock:
            return {
                "calls": self.calls,
                "stages": dict(self.by_stage),
                "providers": dict(self.by_provider),
                "usage": dict(self.usage),
                "usage_known_calls": self.usage_known_calls,
                "unknown_usage_calls": self.unknown_usage_calls,
                "failed_calls": self.failed_calls,
            }


def _zero_totals() -> dict:
    return {
        "calls": 0,
        "stages": {},
        "providers": {},
        "usage": {},
        "usage_known_calls": 0,
        "unknown_usage_calls": 0,
        "failed_calls": 0,
        "tasks": 0,
    }


def _merge_totals(target: dict, source: Mapping) -> None:
    for key in ("calls", "usage_known_calls", "unknown_usage_calls", "failed_calls"):
        value = source.get(key)
        if type(value) is int and value >= 0:
            target[key] += value
    for key in ("stages", "providers", "usage"):
        source_values = source.get(key)
        if isinstance(source_values, Mapping):
            bucket = target[key]
            for name, value in source_values.items():
                if type(value) is int and value >= 0:
                    bucket[name] = bucket.get(name, 0) + value
    tasks = source.get("tasks")
    target["tasks"] += tasks if type(tasks) is int and tasks > 0 else 1


class CallLedger:
    """Process-wide registry of per-task ledgers; all state stays in memory."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._tasks: dict[str, _TaskLedger] = {}
        self._order: deque[str] = deque()
        self._archived = _zero_totals()
        self._started_at = _now()

    def _archive_locked(self, task_id: str) -> None:
        ledger = self._tasks.pop(task_id, None)
        if ledger is not None:
            _merge_totals(self._archived, ledger.totals())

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
                self._archive_locked(dropped)
            return ledger

    def has_task(self, task_id: str) -> bool:
        with self._lock:
            return task_id in self._tasks

    def release_task(self, task_id: str) -> None:
        with self._lock:
            self._archive_locked(task_id)
            try:
                self._order.remove(task_id)
            except ValueError:
                pass

    def reset(self) -> None:
        with self._lock:
            self._tasks.clear()
            self._order.clear()
            self._archived = _zero_totals()
            self._started_at = _now()

    def cumulative_summary(self) -> dict:
        """Return process-lifetime totals, including released task ledgers."""

        with self._lock:
            active = list(self._tasks.values())
            archived = {
                **self._archived,
                "stages": dict(self._archived["stages"]),
                "providers": dict(self._archived["providers"]),
                "usage": dict(self._archived["usage"]),
            }
            started_at = self._started_at
        totals = {
            **archived,
            "stages": dict(archived["stages"]),
            "providers": dict(archived["providers"]),
            "usage": dict(archived["usage"]),
        }
        for ledger in active:
            _merge_totals(totals, ledger.totals())
        return {
            "started_at": _iso(started_at),
            "generated_at": _iso(_now()),
            "tasks": totals["tasks"],
            "active_tasks": len(active),
            "archived_tasks": archived["tasks"],
            "calls": totals["calls"],
            "stages": dict(totals["stages"]),
            "providers": dict(totals["providers"]),
            "usage": dict(totals["usage"]),
            "usage_known_calls": totals["usage_known_calls"],
            "unknown_usage_calls": totals["unknown_usage_calls"],
            "failed_calls": totals["failed_calls"],
            "default_budget": MAX_AI_CALLS_PER_DOCUMENT,
        }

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
_HISTORY: UsageTotals | None = None


def enable_history(path) -> None:
    """Enable once, only after the production server holds its runtime lock."""
    global _HISTORY
    if _HISTORY is None:
        _HISTORY = UsageTotals(path)


def save_history() -> None:
    if _HISTORY is not None:
        _HISTORY.save(_LEDGER.cumulative_summary)


def history_summary() -> dict:
    if _HISTORY is None:
        return {"status": "disabled"}
    return _HISTORY.summary()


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

    Returns ``None`` outside a task scope or when ``idempotency_key`` repeats a
    started/succeeded logical request (it is not counted again).  Raises
    ``CallBudgetExhausted`` before dispatch when the budget is spent.
    """

    task_id = _CURRENT_TASK.get()
    if not task_id:
        return None
    entry, duplicate = _LEDGER.task(task_id).begin(
        stage=stage or _CURRENT_STAGE.get(),
        provider=provider,
        model=model,
        stream=stream,
        idempotency_key=idempotency_key,
    )
    # A duplicate logical request must not re-count calls or merge its usage
    # again; return no entry id so the caller's late-usage path stays a no-op.
    if duplicate:
        return None
    save_history()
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
    save_history()


def record_usage(usage, *, response=None, entry_id: str | None = None) -> None:
    """Attach late usage (streaming) to an already counted attempt."""

    if entry_id is None and response is not None:
        entry_id = getattr(response, "_mathbank_ledger_entry_id", None)
    task_id = _CURRENT_TASK.get()
    if not entry_id or not task_id:
        return
    _LEDGER.task(task_id).finish(entry_id, status=None, usage=usage)
    save_history()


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


def cumulative_summary() -> dict:
    return _LEDGER.cumulative_summary()


def has_task(task_id: str) -> bool:
    return _LEDGER.has_task(task_id)


def release_task(task_id: str) -> None:
    _LEDGER.release_task(task_id)


def reset() -> None:
    """Clear in-memory history; used by isolated tests and process restarts."""

    global _HISTORY
    _HISTORY = None
    _LEDGER.reset()
