"""Paths, state files and encrypted token storage shared by the bot, supervisor and dashboard."""
from __future__ import annotations

import ctypes
import json
import os
import re
import time
from ctypes import wintypes
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
# The MARS_* overrides let the integration test run without touching real data.
CONFIG = Path(os.environ.get("MARS_CONFIG") or ROOT / "config" / "mars.yml")
DATA = Path(os.environ.get("MARS_DATA") or ROOT)
TOKEN_FILE = ROOT / "config" / "token.dpapi"
LICHESS_BOT = ROOT / "bot" / "lichess-bot"
ENGINE = ROOT / "bin" / "Mars-0.4.1-avx512.exe"
LOGS = DATA / "logs"
STATE = LOGS / "state"
GAMES = DATA / "games"
STOP_FLAG = STATE / "stop.flag"
KILL_FLAG = STATE / "kill.flag"
LOCK_FILE = STATE / "supervisor.lock"
RESULTS = LOGS / "results.jsonl"

TOKEN_PATTERN = re.compile(r"\b(lip|lio)_[A-Za-z0-9]+")


def redact(text: str) -> str:
    return TOKEN_PATTERN.sub("<token redacted>", text)


def write_json(path: Path, data: Any) -> None:
    """Atomic replace; Windows refuses while a reader has the file open, so retry briefly."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    for _ in range(20):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            time.sleep(0.01)
    tmp.unlink(missing_ok=True)


def read_json(path: Path) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


# ---- token storage: Windows DPAPI, readable only by this Windows user ---------------------

class _Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]


def _dpapi(function: str, data: bytes) -> bytes:
    buffer = ctypes.create_string_buffer(data, len(data))
    source = _Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
    result = _Blob()
    crypt = getattr(ctypes.windll.crypt32, function)
    if not crypt(ctypes.byref(source), None, None, None, None, 0, ctypes.byref(result)):
        raise OSError(f"{function} failed: {ctypes.FormatError()}")
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        ctypes.windll.kernel32.LocalFree(result.data)


def save_token(token: str) -> None:
    TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    TOKEN_FILE.write_bytes(_dpapi("CryptProtectData", token.encode()))


def load_token() -> str:
    """Return the token, or raise with instructions. Never print the return value."""
    if os.environ.get("LICHESS_BOT_TOKEN"):
        return os.environ["LICHESS_BOT_TOKEN"]
    if not TOKEN_FILE.exists():
        raise RuntimeError("No Lichess token stored. Run scripts\\Set-Token.cmd first.")
    return _dpapi("CryptUnprotectData", TOKEN_FILE.read_bytes()).decode()
