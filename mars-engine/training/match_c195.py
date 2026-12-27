"""Test matches for mars-c195 with the current 0.2 engine: fixed nodes, fixed time, then Spike.
Run with .venv from the training folder."""
import math
import sys
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed

import chess.engine

import collect as C
import gauntlet as G
import match as M

M.ENGINE = M.ENGINE.parent / "Mars-0.2.exe"
NEW, OLD = str(M.ENGINE.parent / "mars-c195.ksn4"), str(M.ENGINE.parent / "mars-0.2.ksn4")


def timed(pairs, seconds, jobs):
    fens = M.openings(pairs, M.start(OLD), seed=31)
    local = threading.local()
    limit = chess.engine.Limit(time=seconds)
    M.chess.engine.Limit = lambda nodes=None, **kw: limit      # play() then uses a time limit

    def pair(fen):
        if not hasattr(local, "e"):
            local.e = M.start(NEW), M.start(OLD)
        new, old = local.e
        return play_one(fen, (new, old)), 1 - play_one(fen, (old, new))

    def play_one(fen, engines):
        return M.play(fen, engines, None)

    report(pair, fens, jobs, f"{seconds}s per move")


def report(pair, fens, jobs, label):
    scores, wdl = [], [0, 0, 0]
    with ThreadPoolExecutor(jobs) as pool:
        for i, f in enumerate(as_completed([pool.submit(pair, x) for x in fens]), 1):
            games = f.result()
            for g in games:
                wdl[0 if g == 1 else 1 if g == 0.5 else 2] += 1
            scores.append(sum(games) / 2)
            if i % 50 == 0 or i == len(fens):
                mean = sum(scores) / len(scores)
                se = math.sqrt(sum((s - mean) ** 2 for s in scores) / max(1, len(scores) - 1) / len(scores))
                print(f"{label}: {2 * i} games W{wdl[0]} D{wdl[1]} L{wdl[2]} score {mean:.4f} "
                      f"Elo {M.elo(mean):+.0f} ({M.elo(mean - 1.96 * se):+.0f} to {M.elo(mean + 1.96 * se):+.0f})",
                      flush=True)


if __name__ == "__main__":
    mode = sys.argv[1]
    if mode == "nodes":
        sys.argv = ["match.py", NEW, OLD, "--pairs", "500", "--nodes", "20000", "--jobs", "10", "--seed", "21"]
        M.main()
    elif mode == "time":
        timed(200, 0.2, 10)
        for e in M.opened:
            e.quit()
    else:
        C.JOBS = 10
        sys.argv = ["gauntlet.py", NEW, OLD, "--openings", "200", "--only", "Spike"]
        G.main()
        for e in M.opened + C.opened:
            try:
                e.quit()
            except chess.engine.EngineError:
                pass
