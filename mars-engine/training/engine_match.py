"""Two Mars builds with the same network against each other, 1 thread each, no pondering.
  python engine_match.py NEW.exe OLD.exe --out NAME (--nodes 40000 | --clock 8+0.08) [--pairs 300 --jobs 2]
Each opening is played with both colours. The range is 95%, from opening pairs."""
import argparse, json, math, subprocess, threading, time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import chess, chess.engine
from match import elo, openings

ROOT = Path(__file__).resolve().parent.parent
NET = str(ROOT / "bin" / "mars-0.4.ksn4")
opened, local = [], threading.local()


def start(exe):
    e = chess.engine.SimpleEngine.popen_uci([str(ROOT / "bin" / exe), NET], timeout=60,
                                            creationflags=subprocess.BELOW_NORMAL_PRIORITY_CLASS)
    e.configure({"Threads": 1, "Hash": 16})
    opened.append(e)
    return e


def play(fen, white, black, a):
    board, game, streak = chess.Board(fen), object(), []
    clock = {True: a.base, False: a.base}
    while not board.is_game_over(claim_draw=True) and len(board.move_stack) < 300:
        t = board.turn
        limit = chess.engine.Limit(nodes=a.nodes) if a.nodes else chess.engine.Limit(
            white_clock=clock[True], black_clock=clock[False], white_inc=a.inc, black_inc=a.inc)
        begin = time.perf_counter()
        r = (white if t else black).play(board, limit, game=game, info=chess.engine.INFO_SCORE)
        if not a.nodes:
            clock[t] -= time.perf_counter() - begin
            if clock[t] <= 0:
                return float(not t), "time", clock
            clock[t] += a.inc
        s = r.info.get("score")
        if s:
            streak = (streak + [s.white().score(mate_score=30000)])[-6:]
        board.push(r.move)
        if len(streak) == 6 and (min(streak) >= 1000 or max(streak) <= -1000):
            return float(streak[-1] > 0), "adjudicated", clock
    return {"1-0": 1.0, "0-1": 0.0}.get(board.result(claim_draw=True), 0.5), "end", clock


def main():
    p = argparse.ArgumentParser()
    p.add_argument("new"), p.add_argument("old"), p.add_argument("--out", required=True)
    p.add_argument("--nodes", type=int, default=0), p.add_argument("--clock", default="8+0.08")
    p.add_argument("--pairs", type=int, default=300), p.add_argument("--jobs", type=int, default=2)
    p.add_argument("--seed", type=int, default=240)
    a = p.parse_args()
    a.base, a.inc = map(float, a.clock.split("+"))
    fens = openings(a.pairs, start(a.old), a.seed)

    def pair(fen):
        if not hasattr(local, "e"):
            local.e = start(a.new), start(a.old)
        n, o = local.e
        x, rx, cx = play(fen, n, o, a)
        y, ry, cy = play(fen, o, n, a)
        flags = [("old" if x else "new")] * (rx == "time") + [("new" if y else "old")] * (ry == "time")
        return dict(fen=fen, scores=(x, 1 - y), time_losses=flags,
                    left_new=(cx[True], cy[False]), left_old=(cx[False], cy[True]))

    rows = []
    with open(ROOT / "training" / "data" / f"{a.out}.jsonl", "x") as out, ThreadPoolExecutor(a.jobs) as pool:
        for i, f in enumerate(as_completed([pool.submit(pair, x) for x in fens]), 1):
            r = f.result(); rows.append(r)
            out.write(json.dumps(r) + "\n"); out.flush()
            if i % 50 == 0 or i == len(fens):
                g = [s for r in rows for s in r["scores"]]
                v = [sum(r["scores"]) / 2 for r in rows]; m = sum(v) / i
                se = math.sqrt(sum((s - m) ** 2 for s in v) / max(1, i - 1) / i)
                fl = [x for r in rows for x in r["time_losses"]]
                left = [sum(sum(r[k]) for r in rows) / 2 / i for k in ("left_new", "left_old")]
                print(f"{a.out}: {2*i} games W{g.count(1)} D{g.count(.5)} L{g.count(0)} Elo {elo(m):+.1f} "
                      f"(95% {elo(m-1.96*se):+.1f} to {elo(m+1.96*se):+.1f}) time losses new {fl.count('new')} "
                      f"old {fl.count('old')} | clock left {left[0]:.1f}/{left[1]:.1f}", flush=True)
    for e in opened:
        e.quit()


if __name__ == "__main__":
    main()
