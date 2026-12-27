"""End-to-end test of dashboard -> supervisor -> lichess-bot -> Mars against a local fake Lichess.

    .venv\\Scripts\\python tests\\integration.py
Takes about two minutes and uses no network beyond 127.0.0.1.
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import chess.pgn
import psutil
import requests
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
from fake_lichess import FakeLichess  # noqa: E402

failures: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""), flush=True)
    if not ok:
        failures.append(name)


def wait_for(condition, timeout: float):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            value = condition()
        except (requests.RequestException, OSError, ValueError):
            value = None
        if value:
            return value
        time.sleep(0.25)
    return None


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def mars_processes() -> list[psutil.Process]:
    found = []
    for p in psutil.process_iter(["name", "cmdline"]):
        line = " ".join(p.info["cmdline"] or [])
        if str(ROOT) in line and any(x in line for x in ("run_bot.py", "supervisor.py", "Mars-0.3.exe")):
            found.append(p)
    return found


def main() -> int:
    if mars_processes():
        print("Mars is already running. Stop it before running the integration test.")
        return 1
    data = Path(tempfile.mkdtemp(prefix="mars-it-"))
    fake = FakeLichess()
    port = free_port()
    config = yaml.safe_load((ROOT / "config" / "mars.yml").read_text(encoding="utf-8"))
    config["url"] = fake.url
    config["pgn_directory"] = str(data / "games")
    config["dashboard"]["port"] = port
    (data / "mars.yml").write_text(yaml.safe_dump(config), encoding="utf-8")
    env = os.environ | {"MARS_CONFIG": str(data / "mars.yml"), "MARS_DATA": str(data),
                        "LICHESS_BOT_TOKEN": "lip_integrationTestNotARealToken"}

    dashboard = subprocess.Popen([sys.executable, str(ROOT / "dashboard" / "server.py")], env=env,
                                 stdout=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{port}"
    api = lambda: requests.get(base + "/api/status", timeout=5).json()
    post = lambda action: requests.post(base + f"/api/{action}", headers={"X-Mars": "1"}, timeout=5).json()
    try:
        print("Dashboard")
        first = wait_for(api, 30)
        check("serves status while offline", bool(first) and first["state"] == "offline")
        check("reports the engine version", bool(first) and first["engine"] == "Mars 0.3")
        check("serves the page", "Mars Engine" in requests.get(base, timeout=5).text)
        check("rejects a cross-site style POST", requests.post(base + "/api/start", timeout=5).status_code == 403)
        check("rejects a foreign Host header",
              requests.get(base + "/api/status", headers={"Host": "evil.example"}, timeout=5).status_code == 403)

        print("Start and play")
        post("start")
        online = wait_for(lambda: api()["state"] == "online" and api(), 60)
        check("Start button brings the bot online", bool(online), online and online["username"] or "")
        second = subprocess.run([sys.executable, str(ROOT / "bot" / "supervisor.py")], env=env, capture_output=True,
                                text=True, timeout=30)
        check("a second instance is refused", "already running" in second.stdout)

        game = fake.challenge("itgame01", bot_white=True, max_plies=40)
        live = wait_for(lambda: (lambda s: s["games"] and s["games"][0].get("search") and s)(api()), 60)
        check("live board and search output reach the dashboard", bool(live),
              live and f"depth {live['games'][0]['search']['depth']}, pv {live['games'][0]['search'].get('pv', '')[:30]}")
        busy = wait_for(lambda: (lambda m: m["mars_ram"] > 100e6 and m)(api()["machine"]), 15)
        check("CPU/RAM of Mars processes is reported", bool(busy), busy and f"{busy['mars_ram'] / 1e6:.0f} MB")
        done = wait_for(lambda: game.status != "started" and api()["tally"]["win"] == 1 and api(), 150)
        check("game is played to the end and counted", bool(done), f"{len(game.board.move_stack)} plies, {game.status}")
        check("Mars made only legal moves", not any(x.startswith("ILLEGAL") for x in fake.log))
        check("recovered from HTTP 429 on a move", "SENT 429" in fake.log and game.status != "started")
        check("reconnected a dropped game stream",
              "DROPPED game stream" in fake.log and fake.log.count("GET /api/bot/game/stream/itgame01") >= 2)
        pgn = wait_for(lambda: list((data / "games").glob("*itgame01*.pgn")), 20)
        record = chess.pgn.read_game(open(pgn[0], encoding="utf-8")) if pgn else None
        check("PGN saved with engine evaluations",
              bool(record) and record.end().ply() == len(game.board.move_stack) and "%eval" in str(record))

        print("Crash recovery")
        before = [p for p in mars_processes() if "run_bot.py" in " ".join(p.cmdline())]
        for p in before:
            try:
                p.kill()
            except psutil.NoSuchProcess:
                pass
        restarted = wait_for(lambda: (lambda s: s["state"] == "online" and s["restarts"] >= 1 and s)(api()), 150)
        check("bot process killed -> restarted and online again", bool(restarted))

        print("Graceful stop")
        game = fake.challenge("itgame02", bot_white=False, max_plies=30)
        check("second game is under way", bool(wait_for(lambda: len(game.board.move_stack) >= 4, 90)))
        post("stop")
        check("shows 'stopping' while the game continues", bool(wait_for(lambda: api()["state"] == "stopping", 5)))
        stopped = wait_for(lambda: api()["state"] == "offline", 120)
        check("finishes the game before exiting", bool(stopped) and game.status != "started",
              f"{len(game.board.move_stack)} plies, {game.status}")
        check("its PGN is saved too", bool(list((data / "games").glob("*itgame02*.pgn"))))
        check("no Mars processes left behind", bool(wait_for(lambda: not mars_processes(), 15)))

        print("Force stop and secrets")
        post("start")
        wait_for(lambda: api()["state"] == "online", 60)
        post("force-stop")
        check("Stop now ends everything",
              bool(wait_for(lambda: api()["state"] == "offline" and not mars_processes(), 20)))
        leaked = [str(p) for p in data.rglob("*") if p.is_file()
                  and b"lip_integrationTestNotARealToken" in p.read_bytes()]
        check("token appears in no log, state or game file", not leaked, ", ".join(leaked))
    finally:
        for p in mars_processes():
            try:
                p.kill()
            except psutil.Error:
                pass
        dashboard.terminate()
        fake.server.shutdown()

    if failures:
        print(f"\n{len(failures)} FAILED: {failures}\nLogs kept in {data}")
        return 1
    shutil.rmtree(data, ignore_errors=True)
    print("\nALL INTEGRATION TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
