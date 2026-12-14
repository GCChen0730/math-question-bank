"""Run long test/check commands with a timeout, live log and process-tree cleanup.

Usage:
    python -B -m scripts.run_checks --timeout 1200 -- -q
    python -B -m scripts.run_checks --timeout 600 --stall-timeout 180 -- -v tests/test_api.py

The command is always executed from the project root. The child gets its own
process group/session so a timeout can kill pytest and every node/xelatex/
uvicorn descendant instead of leaving orphans behind.
"""

from __future__ import annotations

import argparse
import datetime as dt
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

from mathbank.paths import PROJECT_ROOT


DEFAULT_TIMEOUT = 1200
DEFAULT_STALL_TIMEOUT = 300
POLL_SECONDS = 1.0
HEARTBEAT_SECONDS = 30.0


def _log_path(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit).expanduser().resolve()
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    directory = PROJECT_ROOT / ".system_generated" / "test-runs"
    directory.mkdir(parents=True, exist_ok=True)
    return directory / f"run-{stamp}.log"


def _kill_tree(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    else:
        try:
            os.killpg(os.getpgid(process.pid), signal.SIGKILL)
        except ProcessLookupError:
            pass
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()


def _tail(path: Path, lines: int) -> str:
    try:
        content = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    return "\n".join(content[-lines:])


def _last_started_test(path: Path) -> str:
    lines = _tail(path, 400).splitlines()
    for line in reversed(lines):
        stripped = line.strip()
        if stripped.startswith("tests/") and "::" in stripped:
            return stripped
    # Quiet (-q) runs only print progress dots and percentages; show the last
    # non-empty line so heartbeats still prove the child is making progress.
    for line in reversed(lines):
        stripped = line.strip()
        if stripped:
            return stripped[:160]
    return ""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(add_help=True)
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT,
                        help="hard wall-clock limit in seconds")
    parser.add_argument("--stall-timeout", type=float, default=DEFAULT_STALL_TIMEOUT,
                        help="kill when the log stops growing for this many seconds")
    parser.add_argument("--log", default=None)
    parser.add_argument("--tail", type=int, default=40)
    options, rest = parser.parse_known_args(argv)
    if rest and rest[0] == "--":
        rest = rest[1:]
    command = [sys.executable, "-u", "-B", "-m", "pytest", *rest]
    log_path = _log_path(options.log)
    environment = os.environ.copy()
    environment.setdefault("PYTHONUTF8", "1")
    environment["PYTHONUNBUFFERED"] = "1"

    creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) if os.name == "nt" else 0
    with log_path.open("wb") as log:
        process = subprocess.Popen(
            command,
            cwd=str(PROJECT_ROOT),
            stdout=log,
            stderr=subprocess.STDOUT,
            env=environment,
            creationflags=creationflags,
            start_new_session=os.name != "nt",
        )
        print(f"[run_checks] pid={process.pid} log={log_path}", flush=True)
        started = time.monotonic()
        last_size = log_path.stat().st_size if log_path.exists() else 0
        last_growth = started
        last_heartbeat = started
        timed_out = False
        stalled = False
        while process.poll() is None:
            time.sleep(POLL_SECONDS)
            now = time.monotonic()
            try:
                size = log_path.stat().st_size
            except OSError:
                size = last_size
            if size != last_size:
                last_size = size
                last_growth = now
            if options.timeout and now - started >= options.timeout:
                timed_out = True
                print("[run_checks] hard timeout; killing process tree", flush=True)
                _kill_tree(process)
                break
            if options.stall_timeout and now - last_growth >= options.stall_timeout:
                stalled = True
                print("[run_checks] log stopped growing; killing process tree", flush=True)
                _kill_tree(process)
                break
            if now - last_heartbeat >= HEARTBEAT_SECONDS:
                last_heartbeat = now
                print(
                    f"[run_checks] elapsed={int(now-started)}s "
                    f"last={_last_started_test(log_path) or 'starting'}",
                    flush=True,
                )
        code = process.wait()
    tail = _tail(log_path, max(1, options.tail))
    last = _last_started_test(log_path)
    print("=" * 72)
    print(f"[run_checks] exit={code} elapsed={int(time.monotonic()-started)}s log={log_path}")
    if last:
        print(f"[run_checks] last test: {last}")
    if tail:
        print("-" * 72)
        print(tail)
    print("=" * 72)
    if timed_out or stalled:
        return 124
    return code


if __name__ == "__main__":
    raise SystemExit(main())
