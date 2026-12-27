"""Keeps the Mars bot running: one instance only, restarts after crashes, graceful stop.

Ctrl+C once (or the dashboard's Stop button): finish the current game, then exit.
Ctrl+C twice (or Force stop): kill immediately.
"""
from __future__ import annotations

import ctypes
import logging
import logging.handlers
import msvcrt
import os
import signal
import subprocess
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

FIRST_DELAY, MAX_DELAY, STABLE_SECONDS = 5, 300, 600
# Restarting cannot fix these, and hammering lichess with them would be abusive.
FATAL = ("is not a bot account", "has the scope", "error in retrieving information about the bot's token",
         "401 Client Error", "No Lichess token stored")


class _Limits(ctypes.Structure):
    class Basic(ctypes.Structure):
        _fields_ = [("ProcessTime", ctypes.c_int64), ("JobTime", ctypes.c_int64), ("LimitFlags", wintypes.DWORD),
                    ("MinSet", ctypes.c_size_t), ("MaxSet", ctypes.c_size_t), ("ActiveProcesses", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("Priority", wintypes.DWORD), ("Scheduling", wintypes.DWORD)]
    _fields_ = [("basic", Basic), ("io", ctypes.c_uint64 * 6), ("ProcessMemory", ctypes.c_size_t),
                ("JobMemory", ctypes.c_size_t), ("PeakProcess", ctypes.c_size_t), ("PeakJob", ctypes.c_size_t)]


class Job:
    """A Windows job object: the bot, its game processes and engines die together, never orphaned."""

    def __init__(self) -> None:
        k = self.k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateJobObjectW.restype = wintypes.HANDLE
        k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
        k.CloseHandle.argtypes = [wintypes.HANDLE]
        self.handle = k.CreateJobObjectW(None, None)
        limits = _Limits()
        limits.basic.LimitFlags = 0x2000  # KILL_ON_JOB_CLOSE
        if not k.SetInformationJobObject(self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
            raise ctypes.WinError(ctypes.get_last_error())

    def add(self, process: subprocess.Popen) -> None:
        if not self.k.AssignProcessToJobObject(self.handle, int(process._handle)):
            raise ctypes.WinError(ctypes.get_last_error())

    def close(self) -> None:
        self.k.TerminateJobObject(self.handle, 1)
        self.k.CloseHandle(self.handle)


def make_logger() -> logging.Logger:
    common.STATE.mkdir(parents=True, exist_ok=True)
    log = logging.getLogger("supervisor")
    log.setLevel(logging.INFO)
    file = logging.handlers.RotatingFileHandler(common.LOGS / "supervisor.log", maxBytes=5_000_000,
                                                backupCount=5, encoding="utf-8")
    file.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    log.addHandler(file)
    if sys.stdout is not None:
        sys.stdout.reconfigure(errors="replace")
        log.addHandler(logging.StreamHandler(sys.stdout))
    return log


def acquire_lock():
    common.STATE.mkdir(parents=True, exist_ok=True)
    handle = open(common.LOCK_FILE, "a+")
    try:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        return None
    return handle


def main(command: list[str] | None = None) -> int:
    log = make_logger()
    lock = acquire_lock()
    if not lock:
        log.info("Mars is already running (another supervisor holds the lock).")
        return 1
    if command is None:
        if not common.ENGINE.exists():
            log.info("Engine not built. Run scripts\\Build.cmd first.")
            return 1
        try:
            common.load_token()
        except Exception as error:
            log.info(str(error))
            return 1
        command = [sys.executable, "-u", str(common.ROOT / "bot" / "run_bot.py")]

    common.STOP_FLAG.unlink(missing_ok=True)
    common.KILL_FLAG.unlink(missing_ok=True)

    def on_interrupt(*_):
        flag = common.KILL_FLAG if common.STOP_FLAG.exists() else common.STOP_FLAG
        flag.touch()
        log.info("Force stop." if flag == common.KILL_FLAG else
                 "Stopping after the current game (Ctrl+C again to force).")

    signal.signal(signal.SIGINT, on_interrupt)
    signal.signal(signal.SIGBREAK, on_interrupt)
    ctypes.windll.kernel32.SetThreadExecutionState(0x80000001)  # no idle sleep while the bot runs

    env = os.environ | {"PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1", "COLUMNS": "140"}
    delay, restarts = FIRST_DELAY, 0

    def status(state: str, **extra) -> None:
        common.write_json(common.STATE / "supervisor.json",
                          {"state": state, "pid": os.getpid(), "restarts": restarts, "updated": time.time(), **extra})

    while True:
        started = time.monotonic()
        (common.STATE / "bot.json").unlink(missing_ok=True)  # a dead bot's heartbeat must not read as online
        job = Job()
        child = subprocess.Popen(command, cwd=common.ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 stdin=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace",
                                 creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
        job.add(child)
        status("running", child=child.pid)
        seen = {"fatal": False, "limited": float("-inf")}  # limited = time of last 429

        def pump() -> None:
            for line in child.stdout:  # type: ignore[union-attr]
                line = common.redact(line.rstrip())
                seen["fatal"] |= any(text in line for text in FATAL)
                if "429 Client Error" in line or "rate-limited" in line or "rate limited" in line.lower():
                    seen["limited"] = time.monotonic()
                log.info(line)

        reader = threading.Thread(target=pump, daemon=True)
        reader.start()
        while child.poll() is None:
            if common.KILL_FLAG.exists():
                break
            if common.STOP_FLAG.exists():
                status("stopping", child=child.pid)
            time.sleep(0.5)
        code = child.poll()
        reader.join(2)
        job.close()
        reader.join(5)

        if common.STOP_FLAG.exists() or common.KILL_FLAG.exists():
            log.info("Mars stopped.")
            status("stopped")
            return 0
        if seen["fatal"]:
            log.info("Stopped: the problem above needs fixing by hand (see docs\\TROUBLESHOOTING.md).")
            status("error", error="account or token problem, see logs\\supervisor.log")
            return 2

        if time.monotonic() - started > STABLE_SECONDS:
            delay = FIRST_DELAY
        wait = max(delay, 60) if time.monotonic() - seen["limited"] < 90 else delay
        delay = min(delay * 2, MAX_DELAY)
        restarts += 1
        log.info(f"Bot exited unexpectedly (code {code}). Restarting in {wait}s (restart #{restarts}).")
        status("restarting", retry_in=wait)
        end = time.monotonic() + wait
        while time.monotonic() < end:
            if common.STOP_FLAG.exists():
                status("stopped")
                return 0
            time.sleep(0.5)


if __name__ == "__main__":
    sys.exit(main())
