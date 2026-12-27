"""Mars 0.3.1 with pondering against Mars 0.3 without it, same network, on a real clock.

Every opening is played twice with colours swapped. Run with .venv.
  python ponder_match.py [--pairs 200 --base 30 --inc 0.3 --jobs 5]

Keep 2 x jobs x threads at or below the number of physical cores: a pondering engine and its
opponent search at the same time.
"""
import argparse
import json
import math
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import chess
import chess.engine

from match import elo, openings

ROOT = Path(__file__).resolve().parent.parent
NEW, OLD = ROOT / "bin" / "Mars-0.3.1.exe", ROOT / "bin" / "Mars-0.3.exe"
local = threading.local()
opened = []


def start(exe, threads):
    e = chess.engine.SimpleEngine.popen_uci([str(exe)], timeout=60,
                                            creationflags=subprocess.BELOW_NORMAL_PRIORITY_CLASS)
    e.configure({"Threads": threads, "Hash": 64})
    opened.append(e)
    return e


def play(fen, new, old, new_is_white, base, inc):
    """One game. The result is from the new build's side."""
    board, game = chess.Board(fen), object()
    clocks = {chess.WHITE: float(base), chess.BLACK: float(base)}
    streak, predicted, hit, end = [], None, None, None
    stats = dict(guesses=0, hits=0, hit_moves=0, hit_instant=0, hit_time=0.0, miss_moves=0, miss_time=0.0)
    lowest = dict(new=float(base), old=float(base))
    winner = None
    while not board.is_game_over(claim_draw=True) and len(board.move_stack) < 300:
        turn = board.turn
        is_new = (turn == chess.WHITE) == new_is_white
        limit = chess.engine.Limit(white_clock=clocks[chess.WHITE], black_clock=clocks[chess.BLACK],
                                   white_inc=inc, black_inc=inc)
        begin = time.perf_counter()
        # A copy: the library still reads the board it was given after it returns the move.
        r = (new if is_new else old).play(board.copy(), limit, ponder=is_new, game=game,
                                          info=chess.engine.INFO_SCORE)
        spent = time.perf_counter() - begin
        clocks[turn] -= spent
        who = "new" if is_new else "old"
        lowest[who] = min(lowest[who], clocks[turn])
        if clocks[turn] <= 0:
            winner, end = not turn, f"{who} lost on time"
            break
        clocks[turn] += inc
        if is_new:
            if hit is True:
                stats["hit_moves"] += 1
                stats["hit_time"] += spent
                stats["hit_instant"] += spent < 0.05
            elif hit is False:
                stats["miss_moves"] += 1
                stats["miss_time"] += spent
            predicted = r.ponder
        elif predicted is not None:
            hit = r.move == predicted
            stats["guesses"] += 1
            stats["hits"] += hit
            predicted = None
        else:
            hit = None
        score = r.info.get("score")
        if score:
            streak = (streak + [score.white().score(mate_score=30000)])[-6:]
        board.push(r.move)
        # Both engines agree for three moves each that one side is winning.
        if len(streak) == 6 and (min(streak) >= 1000 or max(streak) <= -1000):
            winner, end = streak[-1] > 0, "adjudicated"
            break
    new.ping()  # stops the pondering left running from the last move
    if end is None:
        outcome = board.outcome(claim_draw=True)
        winner = outcome.winner if outcome else None
        end = outcome.termination.name.lower() if outcome else "300 plies"
    score = 0.5 if winner is None else float(winner == new_is_white)
    return dict(fen=fen, new_white=new_is_white, score=score, end=end, plies=len(board.move_stack),
                moves=[m.uci() for m in board.move_stack], lowest=lowest, **stats)


def summary(pairs, games):
    scores = [sum(g["score"] for g in p) / 2 for p in pairs]
    mean = sum(scores) / len(scores)
    se = math.sqrt(sum((s - mean) ** 2 for s in scores) / max(1, len(scores) - 1) / len(scores))
    w, d, l = (sum(g["score"] == v for g in games) for v in (1.0, 0.5, 0.0))
    total = {k: sum(g[k] for g in games) for k in
             ("guesses", "hits", "hit_moves", "hit_instant", "hit_time", "miss_moves", "miss_time")}
    flags = [g["end"] for g in games if "on time" in g["end"]]
    print(f"{len(games)} games: new W{w} D{d} L{l}, score {mean:.4f}, "
          f"Elo {elo(mean):+.1f} (95% {elo(mean - 1.96 * se):+.1f} to {elo(mean + 1.96 * se):+.1f})\n"
          f"  predicted {100 * total['hits'] / max(1, total['guesses']):.1f}% | seconds per move after a hit "
          f"{total['hit_time'] / max(1, total['hit_moves']):.2f}, after a miss "
          f"{total['miss_time'] / max(1, total['miss_moves']):.2f} | instant after a hit "
          f"{100 * total['hit_instant'] / max(1, total['hit_moves']):.0f}% | time losses: "
          f"new {sum(f.startswith('new') for f in flags)}, old {sum(f.startswith('old') for f in flags)}", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pairs", type=int, default=200)
    ap.add_argument("--base", type=float, default=30)
    ap.add_argument("--inc", type=float, default=0.3)
    ap.add_argument("--jobs", type=int, default=5)
    ap.add_argument("--threads", type=int, default=1)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--out", type=Path, default=ROOT / "training" / "data" / "ponder_match.jsonl")
    args = ap.parse_args()
    fens = openings(args.pairs, start(OLD, 1), args.seed)

    def pair(fen):
        if not hasattr(local, "e"):
            local.e = start(NEW, args.threads), start(OLD, args.threads)
        new, old = local.e
        return [play(fen, new, old, white, args.base, args.inc) for white in (True, False)]

    pairs, games = [], []
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as out, ThreadPoolExecutor(args.jobs) as pool:
        for f in as_completed([pool.submit(pair, x) for x in fens]):
            result = f.result()
            pairs.append(result)
            games += result
            for g in result:
                out.write(json.dumps(g) + "\n")
            out.flush()
            if len(pairs) % 20 == 0 or len(pairs) == len(fens):
                summary(pairs, games)
    for e in opened:
        e.quit()


if __name__ == "__main__":
    main()
