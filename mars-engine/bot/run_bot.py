"""Runs the unmodified lichess-bot client with small observation hooks for Mars.

The hooks record connection state, the live board, search output and results for the
dashboard. They never change which move is played. One further hook chooses the time control of
outgoing challenges, so that the games played keep to the mix in SPEED_SHARE.

lichess-bot starts its game processes with multiprocessing "spawn", which re-imports this
file in every child, so the hooks are installed at module level.
"""
from __future__ import annotations

import datetime
import functools
import json
import logging
import os
import random
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

sys.path.insert(0, str(common.LICHESS_BOT))
import chess  # noqa: E402

from lib import engine_wrapper, lichess, lichess_bot, matchmaking  # noqa: E402

lichess_bot.auto_log_directory = str(common.LOGS / "lichess-bot")

_lock = threading.Lock()
_game: dict = {}          # state of the game this process is playing
_bot: dict = {}           # state of the main process
_last_write = 0.0


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def _publish_game(force: bool = True) -> None:
    global _last_write
    if not _game.get("id") or (not force and time.monotonic() - _last_write < 0.2):
        return
    _last_write = time.monotonic()
    common.write_json(common.STATE / f"game-{_game['id']}.json", _game | {"updated": time.time()})


def _guard(function):
    """A monitoring failure must never affect a game."""
    @functools.wraps(function)
    def safe(*args, **kwargs):
        try:
            function(*args, **kwargs)
        except Exception:
            logging.getLogger(__name__).debug("monitoring hook failed", exc_info=True)
    return safe


# ---- search output -----------------------------------------------------------------------

def _parse_position(command: str) -> chess.Board:
    """The board of a UCI 'position startpos|fen ... [moves ...]' command."""
    setup, _, moves = command.removeprefix("position ").partition(" moves ")
    board = chess.Board() if setup.strip() == "startpos" else chess.Board(setup.strip().removeprefix("fen "))
    for move in moves.split():
        board.push_uci(move)
    return board


class _EngineOutput(logging.Handler):
    """python-chess logs every line the engine prints; pick up the 'info' lines.

    They describe the last position sent to the engine. While pondering that is a predicted
    position, not the one on the live board.
    """

    position: chess.Board | None = None

    @_guard
    def emit(self, record: logging.LogRecord) -> None:
        if len(record.args or ()) < 2:
            return
        if str(record.msg).endswith("<< %s"):
            sent = str(record.args[1])
            if sent.startswith("position "):
                self.position = None  # nothing is shown if this position cannot be read
                self.position = _parse_position(sent)
            return
        if not str(record.msg).endswith(">> %s"):
            return
        words = str(record.args[1]).split()
        if not words or words[0] != "info" or "score" not in words or "board" not in _game:
            return
        info: dict = {}
        for key in ("depth", "nodes", "nps", "time"):
            if key in words:
                info[key] = int(words[words.index(key) + 1])
        at = words.index("score")
        info["score_type"], value = words[at + 1], int(words[at + 2])
        board = self.position
        if board is None:
            return
        info["score_white"] = value if board.turn == chess.WHITE else -value
        if "pv" in words:
            line = [chess.Move.from_uci(m) for m in words[words.index("pv") + 1:]]
            info["pv"] = board.variation_san(line)
        with _lock:
            _game["search"] = info
            _publish_game(force=False)


_handler = _EngineOutput()


# ---- hooks in the game processes ---------------------------------------------------------

_setup_board = lichess_bot.setup_board


@_guard
def _record_position(game, board: chess.Board) -> None:
    with _lock:
        if _game.get("id") != game.id:
            _game.clear()
        state = game.state
        _game.update(
            id=game.id,
            url=game.url(),
            position_at=time.time(),
            board=board.fen(),
            last_move=board.peek().uci() if board.move_stack else None,
            ply=len(board.move_stack),
            white={"name": game.white.name, "title": game.white.title, "rating": game.white.rating},
            black={"name": game.black.name, "title": game.black.title, "rating": game.black.rating},
            my_color="white" if game.is_white else "black",
            speed=game.speed,
            rated=game.pgn_event().lower().startswith("rated"),
            clock_control=game.time_control(),
            wtime=_millis(state.get("wtime")),
            btime=_millis(state.get("btime")),
            status=state.get("status"),
            winner=state.get("winner"),
        )
        _publish_game()


def _millis(value) -> int | None:
    if isinstance(value, datetime.timedelta):
        return int(value.total_seconds() * 1000)
    return int(value) if isinstance(value, (int, float)) else None


def setup_board(game):
    board = _setup_board(game)
    _record_position(game, board)
    return board


_play_move = engine_wrapper.EngineWrapper.play_move


def play_move(self, *args, **kwargs):
    log = logging.getLogger("chess.engine")
    if _handler not in log.handlers:
        log.addHandler(_handler)
    return _play_move(self, *args, **kwargs)


_add_comment = engine_wrapper.EngineWrapper.add_comment


def add_comment(self, move, board):
    """Fix for lichess-bot: a move that is searched again (rate limit, lost connection) was
    recorded twice, which shifts every later comment and makes saving the PGN fail."""
    if self.comment_start_index >= 0:
        del self.move_commentary[max(0, len(board.move_stack) - self.comment_start_index) // 2:]
    return _add_comment(self, move, board)


_final_queue_entries = lichess_bot.final_queue_entries


@_guard
def _record_result(game) -> None:
    status, winner = game.state.get("status"), game.state.get("winner")
    if status in ("started", "created"):
        return
    mine = "white" if game.is_white else "black"
    if status in ("aborted", "noStart"):
        result = "aborted"
    else:
        result = "draw" if not winner else ("win" if winner == mine else "loss")
    record = {
        "id": game.id, "url": game.url(), "ended": _now(), "result": result, "status": status, "color": mine,
        "opponent": game.opponent.name, "opponent_title": game.opponent.title,
        "opponent_rating": game.opponent.rating, "speed": game.speed,
        "rated": game.pgn_event().lower().startswith("rated"),
    }
    common.LOGS.mkdir(parents=True, exist_ok=True)
    with open(common.RESULTS, "a", encoding="utf-8") as f:
        f.write(json.dumps(record) + "\n")
    with _lock:
        _game.update(status=status, winner=winner, result=result)
        _publish_game()


def final_queue_entries(control_queue, correspondence_queue, game, *args, **kwargs):
    _record_result(game)
    return _final_queue_entries(control_queue, correspondence_queue, game, *args, **kwargs)


# ---- hooks in the main process ------------------------------------------------------------

_next_event = lichess_bot.next_event


@_guard
def _heartbeat(event) -> None:
    if event:  # includes the pings lichess sends every few seconds
        _bot["last_event"] = time.time()
        if time.time() - _bot.get("written", 0) > 2:
            _bot["written"] = time.time()
            common.write_json(common.STATE / "bot.json", _bot)


def next_event(control_queue):
    event = _next_event(control_queue)
    _heartbeat(event)
    return event


_start = lichess_bot.start


def start(li, user_profile, config, *args, **kwargs):
    _bot.clear()
    _bot.update(username=user_profile["username"], connected_since=_now(), pid=os.getpid(), last_event=0)
    common.write_json(common.STATE / "bot.json", _bot)
    return _start(li, user_profile, config, *args, **kwargs)


_load_config = lichess_bot.load_config


def load_config(path):
    token = common.load_token()
    previous = os.environ.get("LICHESS_BOT_TOKEN")
    os.environ["LICHESS_BOT_TOKEN"] = token
    try:
        return _load_config(path)
    finally:
        if previous is None:
            os.environ.pop("LICHESS_BOT_TOKEN", None)


lichess_bot.setup_board = setup_board
lichess_bot.final_queue_entries = final_queue_entries
lichess_bot.next_event = next_event
lichess_bot.start = start
lichess_bot.load_config = load_config
engine_wrapper.EngineWrapper.play_move = play_move
engine_wrapper.EngineWrapper.add_comment = add_comment


# ---- mix of time controls ----------------------------------------------------------------

SPEED_SHARE = {"bullet": 2, "blitz": 9, "rapid": 5}   # out of every 16 games
SPEED_SINCE = "2026-12-22T05:46:00+00:00"             # games before bullet was enabled do not count
SPEED_WINDOW = 48                                     # only recent games count, so no long backlog builds up


def next_speed() -> str:
    """The speed furthest behind its share, counting incoming and outgoing games alike."""
    played = []
    if common.RESULTS.exists():
        for line in common.RESULTS.read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            if r["ended"] >= SPEED_SINCE and r["result"] != "aborted" and r["speed"] in SPEED_SHARE:
                played.append(r["speed"])
    played = played[-(SPEED_WINDOW - 1):]
    total = sum(SPEED_SHARE.values())
    return max(SPEED_SHARE, key=lambda s: SPEED_SHARE[s] / total * (len(played) + 1) - played.count(s))


_choose_opponent = matchmaking.Matchmaking.choose_opponent


def choose_opponent(self):
    original = self.matchmaking_cfg
    try:
        speed = next_speed()
        controls = [(base, inc) for base in original.challenge_initial_time for inc in original.challenge_increment
                    if matchmaking.game_category("standard", base, inc, 0) == speed]
        base, inc = random.choice(controls)
        self.matchmaking_cfg = original | {"challenge_initial_time": [base], "challenge_increment": [inc]}
        logging.getLogger(__name__).info(f"Speed mix: challenging for {speed} ({base}+{inc}).")
    except Exception:  # never stop matchmaking over this; fall back to the random choice
        logging.getLogger(__name__).warning("speed mix not applied", exc_info=True)
    try:
        return _choose_opponent(self)
    finally:
        self.matchmaking_cfg = original


matchmaking.Matchmaking.choose_opponent = choose_opponent


def _watch_stop_flag() -> None:
    while not common.STOP_FLAG.exists():
        time.sleep(1)
    logging.getLogger(__name__).info("Stop requested: no new games; finishing any game in progress.")
    lichess.stop.terminated = True


if __name__ == "__main__":
    os.chdir(common.ROOT)
    threading.Thread(target=_watch_stop_flag, daemon=True).start()
    if "--config" not in sys.argv:
        sys.argv += ["--config", str(common.CONFIG)]
    lichess_bot.start_program()
