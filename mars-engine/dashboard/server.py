"""Local monitoring dashboard for the Mars bot. Listens on 127.0.0.1 only.

    .venv\\Scripts\\python dashboard\\server.py
"""
from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import psutil
import requests
import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "bot"))
import common  # noqa: E402

RATING_REFRESH, RATE_LIMIT_PAUSE = 120, 600


def engine_name() -> str:
    try:
        out = subprocess.run([str(common.ENGINE)], input="uci\nquit\n", capture_output=True, text=True,
                             timeout=20, creationflags=subprocess.CREATE_NO_WINDOW).stdout
        return next(line[8:] for line in out.splitlines() if line.startswith("id name "))
    except Exception:
        return "engine not built"


ENGINE_NAME = engine_name()
CONFIG = yaml.safe_load(common.CONFIG.read_text(encoding="utf-8"))
SITE = CONFIG.get("url", "https://lichess.org/").rstrip("/")


def has_token() -> bool:
    try:
        return bool(common.load_token())
    except Exception:
        return False


class Profile:
    """Public lichess profile (no token), fetched rarely and only for the connected account."""

    def __init__(self) -> None:
        self.data: dict = {}
        self.name = ""
        self.next_fetch = 0.0
        self.lock = threading.Lock()

    def get(self, name: str | None) -> dict:
        with self.lock:
            if name and (name != self.name or time.time() >= self.next_fetch):
                if name != self.name:
                    self.name, self.data = name, {}
                self.next_fetch = time.time() + RATING_REFRESH
                threading.Thread(target=self._fetch, args=(name,), daemon=True).start()
            return self.data

    def _fetch(self, name: str) -> None:
        try:
            r = requests.get(f"{SITE}/api/user/{name}", timeout=10,
                             headers={"User-Agent": "mars-engine-dashboard"})
            if r.status_code == 429:
                self.next_fetch = time.time() + RATE_LIMIT_PAUSE
            elif r.ok:
                user = r.json()
                perfs = user.get("perfs", {})
                self.data = {
                    "ratings": {k: {"rating": v["rating"], "games": v["games"], "provisional": v.get("prov", False)}
                                for k in ("bullet", "blitz", "rapid", "classical")
                                if (v := perfs.get(k)) and v.get("games")},
                    "count": {k: user.get("count", {}).get(k, 0) for k in ("win", "draw", "loss")},
                    "title": user.get("title"),
                }
        except (requests.RequestException, ValueError):
            pass


class Machine:
    """CPU and RAM for the whole PC and for the Mars processes."""

    def __init__(self) -> None:
        self.cache: dict[int, psutil.Process] = {}
        self.sample: dict = {"cpu": 0, "ram_used": 0, "ram_total": 1, "mars_cpu": 0, "mars_ram": 0}
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self) -> None:
        while True:
            try:
                root = common.read_json(common.STATE / "supervisor.json").get("pid")
                tree = []
                if root and psutil.pid_exists(root):
                    parent = psutil.Process(root)
                    tree = [parent, *parent.children(recursive=True)]
                cpu = ram = 0.0
                seen = {}
                for process in tree:
                    process = self.cache.get(process.pid, process)
                    seen[process.pid] = process
                    try:
                        cpu += process.cpu_percent()
                        ram += process.memory_info().rss
                    except psutil.Error:
                        pass
                self.cache = seen
                memory = psutil.virtual_memory()
                self.sample = {"cpu": psutil.cpu_percent(), "ram_used": memory.total - memory.available,
                               "ram_total": memory.total, "mars_cpu": cpu / psutil.cpu_count(), "mars_ram": ram}
            except psutil.Error:
                pass
            time.sleep(2)


profile = Profile()
machine = Machine()


def supervisor_alive() -> bool:
    """The supervisor holds a byte lock while it runs."""
    import msvcrt
    try:
        with open(common.LOCK_FILE, "a+") as handle:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        return False
    except OSError:
        return True


def results() -> list[dict]:
    games: dict[str, dict] = {}
    try:
        for line in common.RESULTS.read_text(encoding="utf-8").splitlines():
            try:
                record = json.loads(line)
                games[record["id"]] = record
            except (ValueError, KeyError):
                pass
    except OSError:
        pass
    return sorted(games.values(), key=lambda g: g.get("ended", ""), reverse=True)


def live_games(running: bool) -> list[dict]:
    games = []
    for path in common.STATE.glob("game-*.json"):
        game = common.read_json(path)
        if not game:
            continue
        # A finished game stays on screen for a minute; a stale "started" one means its process died.
        age = time.time() - game.get("updated", 0)
        over = game.get("status") not in ("started", "created")
        if (over and age > 60) or (not over and (not running or age > 900)):
            continue
        games.append(game)
    return sorted(games, key=lambda g: g.get("updated", 0), reverse=True)


def status() -> dict:
    supervisor = common.read_json(common.STATE / "supervisor.json")
    bot = common.read_json(common.STATE / "bot.json")
    running = supervisor_alive()
    if not running:
        state = "error" if supervisor.get("state") == "error" else "offline"
    elif common.STOP_FLAG.exists():
        state = "stopping"
    elif supervisor.get("state") == "restarting":
        state = "restarting"
    elif time.time() - bot.get("last_event", 0) < 30:
        state = "online"
    else:
        state = "connecting"
    username = bot.get("username")
    history = results()
    tally = {k: sum(g["result"] == k for g in history) for k in ("win", "draw", "loss")}
    return {
        "engine": ENGINE_NAME,
        "state": state,
        "running": running,
        "error": supervisor.get("error") if state == "error" else None,
        "restarts": supervisor.get("restarts", 0) if running else 0,
        "username": username,
        "connected_since": bot.get("connected_since") if state == "online" else None,
        "token_stored": has_token(),
        "profile": profile.get(username),
        "tally": tally,
        "recent": history[:15],
        "games": live_games(running),
        "machine": machine.sample,
        "now": time.time(),
    }


def start_bot() -> str:
    if supervisor_alive():
        return "Mars is already running."
    if not has_token():
        return "No Lichess token stored yet. Run scripts\\Set-Token.cmd first."
    # python.exe with a hidden console: children (bot, engine) inherit it, so no windows pop up.
    python = Path(sys.executable).with_name("python.exe")
    subprocess.Popen([str(python), str(common.ROOT / "bot" / "supervisor.py")], cwd=common.ROOT,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP)
    return "Starting Mars."


def stop_bot(force: bool) -> str:
    if not supervisor_alive():
        return "Mars is not running."
    common.STOP_FLAG.touch()
    if force:
        common.KILL_FLAG.touch()
        return "Stopping now."
    return "Stopping after the current game."


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, body: bytes, kind: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, data: dict, code: int = 200) -> None:
        self._send(code, json.dumps(data).encode(), "application/json")

    def _local(self) -> bool:
        # Rejects DNS-rebinding: the browser must be addressing this machine by a local name.
        host = self.headers.get("Host", "").rsplit(":", 1)[0]
        if host in ("127.0.0.1", "localhost"):
            return True
        self._json({"message": "local requests only"}, 403)
        return False

    def do_GET(self) -> None:
        if not self._local():
            return
        if self.path == "/":
            self._send(200, (HERE / "index.html").read_bytes(), "text/html; charset=utf-8")
        elif self.path == "/api/status":
            self._json(status())
        else:
            self._json({"message": "not found"}, 404)

    def do_POST(self) -> None:
        if not self._local():
            return
        # A custom header cannot be sent cross-site without a preflight this server never approves.
        if self.headers.get("X-Mars") != "1":
            self._json({"message": "forbidden"}, 403)
            return
        actions = {"/api/start": start_bot, "/api/stop": lambda: stop_bot(False),
                   "/api/force-stop": lambda: stop_bot(True)}
        action = actions.get(self.path)
        if action:
            self._json({"message": action()})
        else:
            self._json({"message": "not found"}, 404)

    def log_message(self, *args) -> None:
        pass


def main() -> None:
    port = int(CONFIG.get("dashboard", {}).get("port", 8777))
    common.STATE.mkdir(parents=True, exist_ok=True)
    try:
        server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    except OSError:
        print(f"Port {port} is in use: the dashboard is probably already running at http://127.0.0.1:{port}")
        return
    print(f"Mars dashboard: http://127.0.0.1:{port}   (Ctrl+C closes the dashboard, not the bot)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
