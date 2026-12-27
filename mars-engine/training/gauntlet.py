"""Each listed Mars network plays Ceibo and Spike from the same unseen openings. Run with .venv.
  python gauntlet.py a.ksn4 b.ksn4 [--openings 300]
"""
import argparse
import math
import threading
from concurrent.futures import ThreadPoolExecutor

import chess
import chess.engine

import collect as C
import match as M

local = threading.local()
NODES = 20_000


def play(job):
    net, opponent, fen, mars_white = job
    if not hasattr(local, "e"):
        local.e = {}
    if net not in local.e:
        local.e[net] = M.start(net)
    if opponent not in local.e:
        local.e[opponent] = C.engine(C.OPPONENTS[opponent], {"Hash": 32, "CPUs": 1, "OwnBook": False,
                                                            "Position Learn": False, "Book Learn": False})
    board, game = chess.Board(fen), object()
    while not board.is_game_over(claim_draw=True) and len(board.move_stack) < 300:
        mine = board.turn == mars_white
        limit = chess.engine.Limit(nodes=NODES) if mine else chess.engine.Limit(time=C.MOVETIME)
        try:
            board.push(local.e[net if mine else opponent].play(board, limit, game=game).move)
        except (chess.engine.EngineError, chess.engine.EngineTerminatedError):
            # Ceibo can crash; drop both engines so the next game starts fresh ones.
            local.e.pop(net, None)
            local.e.pop(opponent, None)
            return net, opponent, None
    white = {"1-0": 1.0, "0-1": 0.0}.get(board.result(claim_draw=True), 0.5)
    return net, opponent, white if mars_white else 1 - white


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("nets", nargs="+")
    ap.add_argument("--openings", type=int, default=300)
    ap.add_argument("--only", choices=list(C.OPPONENTS))
    args = ap.parse_args()
    C.DATA.mkdir(exist_ok=True)
    fens = M.openings(args.openings, M.start(args.nets[0]), seed=99)
    jobs = [(n, o, f, w) for f in fens for w in (True, False) for o in C.OPPONENTS if args.only in (None, o) for n in args.nets]
    results = {}
    with ThreadPoolExecutor(C.JOBS) as pool:
        for i, (net, opponent, score) in enumerate(pool.map(play, jobs), 1):
            if score is not None:
                results.setdefault((net, opponent), []).append(score)
            if i % 600 == 0 or i == len(jobs):
                print(f"after {i}/{len(jobs)} games", flush=True)
                for (n, o), s in sorted(results.items()):
                    mean = sum(s) / len(s)
                    se = math.sqrt(sum((x - mean) ** 2 for x in s) / max(1, len(s) - 1) / len(s))
                    print(f"  {n} vs {o}: {len(s)} games, score {mean:.3f} +-{1.96 * se:.3f}", flush=True)
    for e in M.opened + C.opened:
        try:
            e.quit()
        except chess.engine.EngineTerminatedError:
            pass


if __name__ == "__main__":
    main()
