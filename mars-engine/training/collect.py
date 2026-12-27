"""Mars 0.1 plays Ceibo and Spike; Stockfish then scores the positions and Mars's own games.

Writes data/sparring.pgn and data/stockfish.jsonl. Run with .venv.
"""
import json
import random
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import chess
import chess.engine
import chess.pgn

import match as M

HERE = Path(__file__).parent
DATA = HERE / "data"
DOWNLOADS = Path.home() / "Downloads"
OPPONENTS = {"Ceibo": DOWNLOADS / "Ceibo_1.10/Ceibo_1.10.exe", "Spike": DOWNLOADS / "Spike1.4.2_x64_win.exe"}
STOCKFISH = r"C:\Chess\stockfish\stockfish-windows-x86-64-avx2.exe"
OPENINGS, MOVETIME, JOBS, SAMPLE, NODES = 150, 0.05, 4, 40_000, 200_000
local = threading.local()
opened = []


def engine(path, options):
    e = chess.engine.SimpleEngine.popen_uci(str(path), cwd=str(DATA), timeout=30,
                                            creationflags=subprocess.BELOW_NORMAL_PRIORITY_CLASS)
    e.configure({k: v for k, v in options.items() if k in e.options})
    opened.append(e)
    return e


def mine(name, path, options):
    if not hasattr(local, name):
        setattr(local, name, engine(path, options))
    return getattr(local, name)


def sparring(job):
    fen, opponent, mars_white = job
    mars = mine("mars", M.ENGINE, {"Threads": 1, "Hash": 32})
    other = mine(opponent, OPPONENTS[opponent], {"Hash": 32, "CPUs": 1, "OwnBook": False,
                                                 "Position Learn": False, "Book Learn": False})
    board, game = chess.Board(fen), object()
    while not board.is_game_over(claim_draw=True) and len(board.move_stack) < 300:
        e = mars if board.turn == mars_white else other
        try:
            move = e.play(board, chess.engine.Limit(time=MOVETIME), game=game).move
        except chess.engine.EngineError as ex:
            print(f"abandoned a game against {opponent}: {ex}", flush=True)
            return None
        board.push(move)
    record = chess.pgn.Game.from_board(board)
    record.headers["White"], record.headers["Black"] = ("Mars", opponent) if mars_white else (opponent, "Mars")
    record.headers["Result"] = board.result(claim_draw=True).replace("*", "1/2-1/2")
    return record


def label(item):
    fen, info = item
    sf = mine("sf", STOCKFISH, {"Threads": 1, "Hash": 64})
    board = chess.Board(fen)
    r = sf.analyse(board, chess.engine.Limit(nodes=NODES), game=object())
    best = r["pv"][0] if r.get("pv") else None
    score = r["score"].relative
    info.update(fen=fen, cp=score.score(mate_score=30000), mate=score.is_mate(),
                quiet=bool(best) and not (board.is_check() or board.is_capture(best) or best.promotion))
    return info


def main():
    DATA.mkdir(exist_ok=True)
    judge = engine(M.ENGINE, {"Threads": 1, "Hash": 32})
    fens = M.openings(OPENINGS, judge)
    jobs = [(f, o, w) for f in fens for o in OPPONENTS for w in (True, False)]
    positions, seen, tally = [], set(), {o: [0, 0, 0] for o in OPPONENTS}

    with ThreadPoolExecutor(JOBS) as pool, open(DATA / "sparring.pgn", "w") as pgn:
        for i, (job, game) in enumerate(zip(jobs, pool.map(sparring, jobs)), 1):
            if game is None:
                continue
            print(game, file=pgn, end="\n\n")
            _, opponent, mars_white = job
            white = {"1-0": 1.0, "0-1": 0.0}.get(game.headers["Result"], 0.5)
            mars = white if mars_white else 1 - white
            tally[opponent][0 if mars == 1 else 1 if mars == 0.5 else 2] += 1
            board = game.board()
            for move in game.mainline_moves():
                if board.epd() not in seen:
                    seen.add(board.epd())
                    positions.append((board.fen(), {"source": opponent, "mars": mars,
                                                    "result": white if board.turn else 1 - white}))
                board.push(move)
            if i % 100 == 0:
                print(f"{i}/{len(jobs)} games, Mars win/draw/loss {tally}", flush=True)
        print(f"sparring done: Mars win/draw/loss {tally}; {len(positions)} positions", flush=True)

        random.Random(5).shuffle(positions)
        positions = positions[:SAMPLE]
        for line in open(DATA / "labels.jsonl"):  # Mars's Lichess games
            r = json.loads(line)
            positions.append((r["fen"], {"source": "lichess", "game": r["game"], "mars": r["mars"],
                                         "result": r["result"]}))
        with open(DATA / "stockfish.jsonl", "w") as f:
            for i, rec in enumerate(pool.map(label, positions), 1):
                f.write(json.dumps(rec) + "\n")
                if i % 5000 == 0:
                    print(f"scored {i}/{len(positions)}", flush=True)
    for e in opened:
        e.quit()
    print("done")


if __name__ == "__main__":
    main()
