"""Play against Mars in the browser. Listens on 127.0.0.1 only.

    .venv\\Scripts\\python play\\server.py [--no-browser]
"""
from __future__ import annotations

import json
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import chess
import chess.engine

HERE = Path(__file__).resolve().parent
ENGINE = HERE.parent / "bin" / "Mars-0.4.1.exe"
PORT = 8778
OPTIONS = {"Threads": 4, "Hash": 128}
LEVELS = {
    "easiest": chess.engine.Limit(nodes=100),
    "easy": chess.engine.Limit(nodes=2000),
    "strong": chess.engine.Limit(time=1.0),
    "full": chess.engine.Limit(time=5.0),
}

engine: chess.engine.SimpleEngine | None = None
engine_lock = threading.Lock()


def think(board: chess.Board, level: str, game: str) -> chess.engine.PlayResult:
    global engine
    with engine_lock:
        for attempt in (1, 2):
            try:
                if engine is None:
                    engine = chess.engine.SimpleEngine.popen_uci(str(ENGINE))
                    engine.configure(OPTIONS)
                return engine.play(board, LEVELS[level], game=game, info=chess.engine.INFO_SCORE)
            except chess.engine.EngineTerminatedError:
                engine = None
                if attempt == 2:
                    raise


def replay(moves: list[str]) -> tuple[chess.Board, list[str]]:
    board, san = chess.Board(), []
    for text in moves:
        move = chess.Move.from_uci(text)
        if move not in board.legal_moves:
            raise ValueError(f"illegal move {text}")
        san.append(board.san(move))
        board.push(move)
    return board, san


def result_of(board: chess.Board) -> dict | None:
    winner = None
    if board.is_checkmate():
        winner = "black" if board.turn == chess.WHITE else "white"
        reason = "checkmate"
    elif board.is_stalemate():
        reason = "stalemate"
    elif board.is_insufficient_material():
        reason = "not enough pieces to mate"
    elif board.is_repetition(3):
        reason = "threefold repetition"
    elif board.is_fifty_moves():
        reason = "fifty-move rule"
    else:
        return None
    return {"winner": winner, "reason": reason}


def state(board: chess.Board, moves: list[str], san: list[str]) -> dict:
    over = result_of(board)
    king = board.king(board.turn)
    return {
        "moves": moves,
        "san": san,
        "pieces": {chess.square_name(s): p.symbol() for s, p in board.piece_map().items()},
        "turn": "white" if board.turn == chess.WHITE else "black",
        "legal": [] if over else [m.uci() for m in board.legal_moves],
        "check": chess.square_name(king) if board.is_check() and king is not None else None,
        "over": over,
    }


class Handler(BaseHTTPRequestHandler):
    def send(self, code: int, body: bytes, kind: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_data(self, code: int, data: dict) -> None:
        self.send(code, json.dumps(data).encode(), "application/json")

    def local(self) -> bool:
        return self.headers.get("Host") in (f"127.0.0.1:{PORT}", f"localhost:{PORT}")

    def do_GET(self) -> None:
        if not self.local() or self.path != "/":
            return self.send(404, b"not found", "text/plain")
        self.send(200, (HERE / "index.html").read_bytes(), "text/html; charset=utf-8")

    def do_POST(self) -> None:
        # Requiring JSON stops other web pages from driving the engine.
        if not self.local() or self.headers.get("Content-Type") != "application/json":
            return self.send_data(403, {"error": "refused"})
        try:
            req = json.loads(self.rfile.read(min(int(self.headers["Content-Length"]), 65536)))
            moves = list(req["moves"])
            board, san = replay(moves)
            if self.path == "/api/state":
                return self.send_data(200, state(board, moves, san))
            if self.path != "/api/reply" or result_of(board):
                return self.send_data(400, {"error": "nothing to answer"})
            result = think(board, req["level"], str(req.get("game")))
            score = result.info.get("score")
            san.append(board.san(result.move))
            board.push(result.move)
            data = state(board, moves + [result.move.uci()], san)
            if score is not None:
                white = score.white()
                data["eval"] = {"mate": white.mate()} if white.is_mate() else {"cp": white.score()}
            self.send_data(200, data)
        except (ValueError, KeyError, TypeError) as error:
            self.send_data(400, {"error": str(error)})
        except (OSError, chess.engine.EngineError) as error:
            self.send_data(500, {"error": f"Mars failed to answer: {error}"})

    def log_message(self, *args) -> None:
        pass


class Server(ThreadingHTTPServer):
    allow_reuse_address = False  # On Windows, reuse would let a second copy share the port.


def main() -> None:
    url = f"http://127.0.0.1:{PORT}"
    if not ENGINE.exists():
        sys.exit(f"Engine not found: {ENGINE}")
    try:
        server = Server(("127.0.0.1", PORT), Handler)
    except OSError:
        print(f"Port {PORT} is busy, so the game is probably already running at {url}")
        webbrowser.open(url)
        return
    print(f"Play Mars at {url}\nClose this window to stop.")
    if "--no-browser" not in sys.argv:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if engine:
            engine.quit()


if __name__ == "__main__":
    main()
