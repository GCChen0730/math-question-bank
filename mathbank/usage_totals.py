"""Best-effort numeric usage history; one writer under the server runtime lock."""

from __future__ import annotations

import json
import os
from pathlib import Path
import stat
import tempfile
import threading


_COUNTS = ("calls", "failed_calls", "usage_known_calls", "unknown_usage_calls")
_TOKENS = ("prompt_tokens", "completion_tokens", "total_tokens")
_MAX_BYTES = 4096


def _unique_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate usage field")
    return result


def _validate(totals):
    if not isinstance(totals, dict) or set(totals) != {*_COUNTS, "usage"}:
        raise ValueError("Invalid usage fields")
    tokens = totals["usage"]
    if not isinstance(tokens, dict) or not tokens.keys() <= set(_TOKENS):
        raise ValueError("Invalid token fields")
    for value in [*(totals[key] for key in _COUNTS), *tokens.values()]:
        if type(value) is not int or not 0 <= value <= 2**53 - 1:
            raise ValueError("Invalid usage count")
    if (totals["failed_calls"] > totals["calls"]
            or totals["usage_known_calls"] + totals["unknown_usage_calls"] > totals["calls"]
            or bool(tokens) != bool(totals["usage_known_calls"])):
        raise ValueError("Inconsistent usage counts")
    return totals


def _read(path: Path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return {**dict.fromkeys(_COUNTS, 0), "usage": {}}
    if not stat.S_ISREG(info.st_mode) or info.st_size > _MAX_BYTES:
        raise ValueError("Invalid usage file")
    with path.open("rb") as stream:
        raw = stream.read(_MAX_BYTES + 1)
    if len(raw) > _MAX_BYTES:
        raise ValueError("Invalid usage size")
    return _validate(json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_fields))


def _write(path: Path, totals: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".usage-", delete=False) as stream:
            tmp = Path(stream.name)
            stream.write(json.dumps(totals, allow_nan=False).encode("ascii"))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
        tmp = None
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


class UsageTotals:
    """Overwrite baseline + process snapshot, never add snapshots to each other."""

    def __init__(self, path: Path):
        self._path = path
        self._lock = threading.Lock()
        try:
            self._baseline = _read(path)
        except Exception:
            # Preserve damaged or unreadable history; never silently reset it.
            self._baseline = None
        self._saved = self._baseline
        self._status = "ok" if self._baseline is not None else "unavailable"

    def save(self, snapshot):
        if self._baseline is None:
            return
        with self._lock:
            try:
                # Fetch inside the write lock: a delayed worker must never
                # overwrite a newer snapshot with a stale one.
                current = snapshot()
                base = self._baseline
                totals = {key: base[key] + current[key] for key in _COUNTS}
                tokens = current["usage"]
                totals["usage"] = {
                    key: base["usage"].get(key, 0) + tokens.get(key, 0)
                    for key in _TOKENS if key in tokens or key in base["usage"]
                }
                _validate(totals)
                if totals != self._saved:
                    _write(self._path, totals)
                    self._saved = totals
                self._status = "ok"
            except Exception:
                self._status = "write_failed"

    def summary(self):
        with self._lock:
            if self._saved is None:
                return {"status": self._status}
            return {"status": self._status, **self._saved, "usage": dict(self._saved["usage"])}
