"""A local stand-in for the parts of the Lichess Bot API that lichess-bot uses.

For integration testing only; it binds to 127.0.0.1. The "opponent" plays random legal
moves and resigns after a set number of plies. It deliberately answers one move with HTTP
429 and drops one game stream, to exercise rate-limit handling and reconnection.
"""
from __future__ import annotations

import json
import random
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import chess
import chess.pgn

BOT = {"id": "marsengine", "name": "MarsEngine", "title": "BOT", "rating": 1500}
OPPONENT = {"id": "testhuman", "name": "TestHuman", "title": None, "rating": 1500}


class Game:
    def __init__(self, game_id: str, bot_white: bool, max_plies: int, base_ms: int, inc_ms: int) -> None:
        self.id, self.bot_white, self.max_plies = game_id, bot_white, max_plies
        self.base_ms, self.inc_ms = base_ms, inc_ms
        self.board = chess.Board()
        self.clock = [float(base_ms), float(base_ms)]  # white, black
        self.status, self.winner = "started", None
        self.turn_started = time.monotonic()
        self.changed = threading.Condition()
        self.version = 0
        self.rng = random.Random(game_id)

    def state(self) -> dict:
        s = {"type": "gameState", "moves": " ".join(m.uci() for m in self.board.move_stack),
             "wtime": int(self.clock[0]), "btime": int(self.clock[1]), "winc": self.inc_ms, "binc": self.inc_ms,
             "status": self.status}
        if self.winner:
            s["winner"] = self.winner
        return s

    def full(self) -> dict:
        white, black = (BOT, OPPONENT) if self.bot_white else (OPPONENT, BOT)
        return {"type": "gameFull", "id": self.id, "variant": {"key": "standard", "name": "Standard", "short": "Std"},
                "speed": "blitz", "perf": {"name": "Blitz"}, "rated": True, "createdAt": int(time.time() * 1000),
                "white": white, "black": black, "initialFen": "startpos",
                "clock": {"initial": self.base_ms, "increment": self.inc_ms}, "state": self.state()}

    def push(self, move: chess.Move) -> None:
        side = 0 if self.board.turn == chess.WHITE else 1
        if len(self.board.move_stack) >= 2:
            self.clock[side] += self.inc_ms - (time.monotonic() - self.turn_started) * 1000
        self.turn_started = time.monotonic()
        self.board.push(move)
        outcome = self.board.outcome(claim_draw=True)
        if outcome:
            self.status = ("mate" if outcome.termination == chess.Termination.CHECKMATE else
                           "stalemate" if outcome.termination == chess.Termination.STALEMATE else "draw")
            if outcome.winner is not None:
                self.winner = "white" if outcome.winner else "black"
        elif len(self.board.move_stack) >= self.max_plies:
            self.status, self.winner = "resign", "white" if self.bot_white else "black"
        self.bump()

    def bump(self) -> None:
        with self.changed:
            self.version += 1
            self.changed.notify_all()

    def bot_to_move(self) -> bool:
        return (self.board.turn == chess.WHITE) == self.bot_white

    def opponent_move(self) -> None:
        time.sleep(0.2)
        if self.status == "started" and not self.bot_to_move():
            self.push(self.rng.choice(list(self.board.legal_moves)))

    def pgn(self) -> str:
        game = chess.pgn.Game.from_board(self.board)
        white, black = (BOT, OPPONENT) if self.bot_white else (OPPONENT, BOT)
        result = "*" if self.status == "started" else {"white": "1-0", "black": "0-1"}.get(self.winner, "1/2-1/2")
        game.headers.update(Event="Rated blitz game", Site=f"https://lichess.org/{self.id}",
                            White=white["name"], Black=black["name"], Result=result)
        return str(game)


class FakeLichess:
    def __init__(self) -> None:
        self.events: list[dict] = []
        self.games: dict[str, Game] = {}
        self.pending: dict[str, Game] = {}
        self.log: list[str] = []
        self.rate_limit_once = True
        self.drop_stream_once = True
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self.server.daemon_threads = True
        self.server.handle_error = lambda *args: None  # killed bot processes reset their connections
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def challenge(self, game_id: str, bot_white: bool = True, max_plies: int = 40) -> Game:
        game = self.pending[game_id] = Game(game_id, bot_white, max_plies, 60_000, 1_000)
        self.events.append({"type": "challenge", "challenge": {
            "id": game_id, "status": "created", "rated": True, "speed": "blitz", "color": "random", "finalColor": "white" if bot_white else "black",
            "variant": {"key": "standard", "name": "Standard"}, "challenger": OPPONENT, "destUser": BOT,
            "perf": {"name": "Blitz"}, "timeControl": {"type": "clock", "limit": 180, "increment": 2, "show": "3+2"}}})
        return game

    def current(self, event: dict) -> bool:
        if event["type"] == "challenge":
            return event["challenge"]["id"] in self.pending
        return self.games[event["game"]["id"]].status == "started"

    def _handler(self):
        fake = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"  # Lichess streams are chunked, so each line arrives at once

            def log_message(self, *args) -> None:
                pass

            def reply(self, data, code: int = 200, kind: str = "application/json") -> None:
                body = data.encode() if isinstance(data, str) else json.dumps(data).encode()
                self.send_response(code)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def start_stream(self) -> None:
                self.send_response(200)
                self.send_header("Content-Type", "application/x-ndjson")
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()

            def stream_line(self, data) -> None:
                line = (json.dumps(data) if data else "").encode() + b"\n"
                self.wfile.write(f"{len(line):x}\r\n".encode() + line + b"\r\n")
                self.wfile.flush()

            def end_stream(self) -> None:
                self.wfile.write(b"0\r\n\r\n")
                self.close_connection = True

            def do_GET(self) -> None:
                path = self.path.split("?")[0]
                fake.log.append("GET " + path)
                if path == "/api/account":
                    self.reply({"id": BOT["id"], "username": BOT["name"], "title": "BOT", "perfs": {}})
                elif path == "/api/account/playing":
                    self.reply({"nowPlaying": [{"gameId": g.id, "fullId": g.id, "speed": "blitz",
                                                "isMyTurn": g.bot_to_move(), "secondsLeft": 60,
                                                "opponent": {"username": OPPONENT["name"]}}
                                               for g in fake.games.values() if g.status == "started"]})
                elif path == "/api/users/status":
                    self.reply([{"id": BOT["id"], "online": True}])
                elif path == f"/api/user/{BOT['name']}":
                    self.reply({"title": "BOT", "count": {"win": 0, "draw": 0, "loss": 0},
                                "perfs": {"blitz": {"rating": 1500, "games": 1, "prov": True}}})
                elif path.startswith("/game/export/"):
                    self.reply(fake.games[path.rsplit("/", 1)[1]].pgn(), kind="application/x-chess-pgn")
                elif path == "/api/stream/event":
                    self.start_stream()
                    sent = 0
                    try:
                        while True:
                            while sent < len(fake.events):
                                event, sent = fake.events[sent], sent + 1
                                if fake.current(event):  # like Lichess, never replay finished business
                                    self.stream_line(event)
                            self.stream_line(None)
                            time.sleep(0.5)
                    except OSError:
                        pass
                elif path.startswith("/api/bot/game/stream/"):
                    self.game_stream(fake.games[path.rsplit("/", 1)[1]])
                else:
                    self.reply({"error": "not found"}, 404)

            def game_stream(self, game: Game) -> None:
                self.start_stream()
                seen = game.version
                try:
                    self.stream_line(game.full())
                    if not game.bot_to_move():
                        threading.Thread(target=game.opponent_move, daemon=True).start()
                    while True:
                        with game.changed:
                            game.changed.wait_for(lambda: game.version != seen, timeout=1)
                        if game.version != seen:
                            seen = game.version
                            self.stream_line(game.state())
                        else:
                            self.stream_line(None)
                        if game.status != "started":
                            time.sleep(1)
                            self.end_stream()
                            return
                        if fake.drop_stream_once and len(game.board.move_stack) >= 12:
                            fake.drop_stream_once = False
                            fake.log.append("DROPPED game stream")
                            self.end_stream()
                            return
                except OSError:
                    pass

            def do_POST(self) -> None:
                path = self.path.split("?")[0]
                body = self.rfile.read(int(self.headers.get("Content-Length", 0))).decode()
                fake.log.append("POST " + path)
                parts = path.strip("/").split("/")
                if path == "/api/token/test":
                    self.reply({body: {"userId": BOT["id"], "scopes": "bot:play"}})
                elif len(parts) == 4 and parts[1] == "challenge" and parts[3] == "accept":
                    game = fake.games[parts[2]] = fake.pending.pop(parts[2])
                    self.reply({"ok": True})
                    fake.events.append({"type": "gameStart", "game": {
                        "gameId": game.id, "id": game.id, "speed": "blitz", "isMyTurn": game.bot_to_move(),
                        "opponent": {"username": OPPONENT["name"]}, "secondsLeft": 60}})
                elif len(parts) == 6 and parts[4] == "move":
                    game, move = fake.games[parts[3]], chess.Move.from_uci(parts[5])
                    if fake.rate_limit_once and len(game.board.move_stack) >= 6:
                        fake.rate_limit_once = False
                        fake.log.append("SENT 429")
                        self.reply({"error": "Too Many Requests"}, 429)
                    elif game.status != "started" or not game.bot_to_move() or move not in game.board.legal_moves:
                        fake.log.append(f"ILLEGAL {parts[5]} in {game.board.fen()}")
                        self.reply({"error": "illegal move"}, 400)
                    else:
                        game.push(move)
                        self.reply({"ok": True})
                        threading.Thread(target=game.opponent_move, daemon=True).start()
                else:
                    self.reply({"ok": True})

        return Handler
