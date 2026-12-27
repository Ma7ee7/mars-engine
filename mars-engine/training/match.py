"""Play two Mars networks against each other with the same engine and fixed nodes per move.

Every opening is played twice with colours swapped. Run with .venv.
  python match.py NEW.ksn4 OLD.ksn4 [--pairs 1000 --nodes 20000 --jobs 4]
"""
import argparse
import math
import random
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import chess
import chess.engine

ENGINE = Path(__file__).resolve().parent.parent / "bin" / "Mars-0.1.exe"
local = threading.local()
opened = []


def start(net):
    e = chess.engine.SimpleEngine.popen_uci([str(ENGINE), str(Path(net).resolve())],
                                            creationflags=subprocess.BELOW_NORMAL_PRIORITY_CLASS)
    e.configure({"Threads": 1, "Hash": 32})
    opened.append(e)
    return e


def openings(count, judge, seed=7):
    """Random 8-half-move openings that the old network calls roughly level."""
    rng, seen, found = random.Random(seed), set(), []
    while len(found) < count:
        board = chess.Board()
        for _ in range(8):
            moves = list(board.legal_moves)
            if not moves:
                break
            board.push(rng.choice(moves))
        key = board.epd()
        if key in seen or board.is_game_over():
            continue
        seen.add(key)
        info = judge.analyse(board, chess.engine.Limit(nodes=20000), game=object())
        if abs(info["score"].relative.score(mate_score=30000)) <= 80:
            found.append(board.fen())
    return found


def play(fen, engines, nodes):
    """Result from White's side. engines = (white, black)."""
    board, game, streak = chess.Board(fen), object(), []
    while not board.is_game_over(claim_draw=True):
        if len(board.move_stack) >= 300:
            return 0.5
        r = engines[not board.turn].play(board, chess.engine.Limit(nodes=nodes), game=game,
                                         info=chess.engine.INFO_SCORE)
        score = r.info.get("score")
        if score:
            streak = (streak + [score.white().score(mate_score=30000)])[-6:]
            # Both engines agree for three moves each that one side is winning.
            if len(streak) == 6 and (min(streak) >= 1000 or max(streak) <= -1000):
                return 1.0 if streak[-1] > 0 else 0.0
        board.push(r.move)
    return {"1-0": 1.0, "0-1": 0.0}.get(board.result(claim_draw=True), 0.5)


def elo(score):
    score = min(max(score, 1e-6), 1 - 1e-6)
    return -400 * math.log10(1 / score - 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("new")
    ap.add_argument("old")
    ap.add_argument("--pairs", type=int, default=1000)
    ap.add_argument("--nodes", type=int, default=20000)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()
    fens = openings(args.pairs, start(args.old), args.seed)

    def pair(fen):
        if not hasattr(local, "e"):
            local.e = start(args.new), start(args.old)
        new, old = local.e
        return play(fen, (new, old), args.nodes), 1 - play(fen, (old, new), args.nodes)

    scores, wdl = [], [0, 0, 0]
    with ThreadPoolExecutor(args.jobs) as pool:
        for i, f in enumerate(as_completed([pool.submit(pair, x) for x in fens]), 1):
            games = f.result()
            for g in games:
                wdl[0 if g == 1 else 1 if g == 0.5 else 2] += 1
            scores.append(sum(games) / 2)
            if i % 100 == 0 or i == len(fens):
                mean = sum(scores) / len(scores)
                se = math.sqrt(sum((s - mean) ** 2 for s in scores) / max(1, len(scores) - 1) / len(scores))
                print(f"{2 * i} games: new W{wdl[0]} D{wdl[1]} L{wdl[2]}, score {mean:.4f}, "
                      f"Elo {elo(mean):+.1f} (95% {elo(mean - 1.96 * se):+.1f} to {elo(mean + 1.96 * se):+.1f})",
                      flush=True)
    for e in opened:
        e.quit()


if __name__ == "__main__":
    main()
