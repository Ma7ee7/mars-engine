"""Re-analyse every position of the collected games with a deep Mars search.

Writes data/labels.jsonl. Games with fewer than MIN_PLIES half-moves are skipped.
Run with the project's .venv (needs python-chess).
"""
import argparse
import glob
import json
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from queue import Queue

import chess
import chess.engine
import chess.pgn

ROOT = Path(__file__).resolve().parent.parent
MIN_PLIES = 10
BOT = "MarsEngine"


def positions():
    for path in sorted(glob.glob(str(ROOT / "games" / "*.pgn"))):
        with open(path, encoding="utf-8") as f:
            game = chess.pgn.read_game(f)
        moves = list(game.mainline_moves())
        result = game.headers["Result"]
        if len(moves) < MIN_PLIES or result == "*" or game.errors:
            print(f"skipped {os.path.basename(path)}: {len(moves)} half-moves")
            continue
        white = {"1-0": 1.0, "0-1": 0.0, "1/2-1/2": 0.5}[result]
        mars = white if game.headers["White"] == BOT else 1 - white
        board = game.board()
        for ply, move in enumerate(moves):
            yield {"game": game.headers["GameId"], "ply": ply, "fen": board.fen(),
                   "result": white if board.turn else 1 - white, "mars": mars}
            board.push(move)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--nodes", type=int, default=1_500_000)
    ap.add_argument("--jobs", type=int, default=4)
    args = ap.parse_args()

    engines = Queue()
    for _ in range(args.jobs):
        e = chess.engine.SimpleEngine.popen_uci(
            str(ROOT / "bin" / "Mars-0.1.exe"), creationflags=subprocess.BELOW_NORMAL_PRIORITY_CLASS)
        e.configure({"Threads": 1, "Hash": 64})
        engines.put(e)

    def label(rec):
        board = chess.Board(rec["fen"])
        engine = engines.get()
        try:
            # A new game object per call clears the hash, so labels do not depend on job order.
            info = engine.analyse(board, chess.engine.Limit(nodes=args.nodes), game=object())
        finally:
            engines.put(engine)
        score = info["score"].relative
        best = info["pv"][0] if info.get("pv") else None
        rec["score"] = score.score(mate_score=30000)
        rec["mate"] = score.is_mate()
        # Quiet positions only are safe targets for a static evaluation.
        rec["quiet"] = bool(best) and not (board.is_check() or board.is_capture(best) or best.promotion)
        return rec

    todo = list(positions())
    print(f"{len(todo)} positions from {len({r['game'] for r in todo})} games", flush=True)
    out = Path(__file__).parent / "data"
    out.mkdir(exist_ok=True)
    with ThreadPoolExecutor(args.jobs) as pool, open(out / "labels.jsonl", "w") as f:
        for i, rec in enumerate(pool.map(label, todo), 1):
            f.write(json.dumps(rec) + "\n")
            if i % 250 == 0:
                print(f"{i}/{len(todo)}", flush=True)
    while not engines.empty():
        engines.get().quit()
    print("done")


if __name__ == "__main__":
    main()
