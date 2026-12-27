"""Fine-tune Mars 0.1 on Stockfish-labelled positions from human games plus Mars's own games.

Run with a Python that has torch. Writes bin/mars-0.3.ksn4.
"""
import argparse
import json
import random
from pathlib import Path

import torch

import train as T

EXTERNAL = Path.home() / "PycharmProjects/PythonProject/neural-chess-engine-trainer/data"
OUTPUT = T.ROOT / "bin" / "mars-0.3.ksn4"
HELD = 20_000


def external():
    """Unique quiet positions; the depth-10 label wins over the depth-8 one."""
    rows, moves = {}, {}
    for name in ("labeled_policy", "labeled"):
        with open(EXTERNAL / f"{name}.jsonl") as f:
            for line in f:
                r = json.loads(line)
                key = " ".join(r["fen"].split()[:4])
                rows[key] = r
                if r.get("best_move"):
                    moves[key] = r["best_move"]
    out = []
    for key, r in rows.items():
        move = moves.get(key)
        if r["mate"] is not None or abs(r["cp"]) >= 2000 or not move:
            continue
        if is_quiet(r["fen"], move):
            out.append(r)
    random.Random(1).shuffle(out)
    return out


def is_quiet(fen, move):
    """No promotion and no capture on an occupied square (torch's Python has no python-chess)."""
    if len(move) > 4:
        return False
    file, rank = ord(move[2]) - 97, int(move[3]) - 1
    row = fen.split()[0].split("/")[7 - rank]
    squares = []
    for c in row:
        squares += [None] * int(c) if c.isdigit() else [c]
    return squares[file] is None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--anchor", type=float, default=0.5)
    ap.add_argument("--steps", type=int, default=6000)
    ap.add_argument("--blend", type=float, default=1.0, help="share of Stockfish in the target")
    ap.add_argument("--output", type=Path, default=OUTPUT)
    args = ap.parse_args()
    header, kbmap, start = T.load(T.SOURCE)
    start_dev = [p.to(T.DEVICE) for p in start]

    rows = external()
    x = T.to_device(T.encode([r["fen"] for r in rows], kbmap))
    cp = torch.tensor([r["cp"] for r in rows], dtype=torch.float32, device=T.DEVICE)
    base = T.predict(start_dev, x)
    # Stockfish and Mars use different centipawn units; convert so training does not rescale the network.
    fit = (cp[HELD:].abs() < 600)
    unit = (cp[HELD:][fit] * base[HELD:][fit]).sum() / (cp[HELD:][fit] ** 2).sum()
    target = args.blend * torch.sigmoid(cp * unit / T.SCALE) + (1 - args.blend) * torch.sigmoid(base / T.SCALE)
    print(f"{len(rows)} external positions; 1 Stockfish cp = {unit.item():.2f} Mars cp", flush=True)

    _, usable = T.read_records()
    games = sorted({r["game"] for r in usable})
    random.Random(3).shuffle(games)
    held_games = set(games[:6])
    mine = T.dataset([r for r in usable if r["game"] not in held_games], kbmap, 0.75)
    check = T.dataset([r for r in usable if r["game"] in held_games], kbmap, 0.75)
    anchors, held_anchors = T.read_anchors(start, kbmap)

    def score(params):
        with torch.no_grad():
            e = torch.sigmoid(T.predict(params, (x[0][:HELD], x[1][:HELD])) / T.SCALE)
            g = torch.sigmoid(T.predict(params, check[0]) / T.SCALE)
            drift = (T.predict(params, held_anchors[0]) - T.predict(start_dev, held_anchors[0])).abs()
            return (((e - target[:HELD]) ** 2).mean().item(),
                    (((g - check[1]) ** 2 * check[2]).sum() / check[2].sum()).item(),
                    drift.median().item())

    before = score(start_dev)
    print("before: unseen Stockfish positions %.5f, unseen Mars games %.5f" % before[:2], flush=True)
    best = None
    for lr in (1e-5, 3e-5):
        torch.manual_seed(0)
        params = [p.clone().requires_grad_() for p in start_dev]
        opt = torch.optim.Adam(params, lr=lr)
        for step in range(1, args.steps + 1):
            i = torch.randint(HELD, len(rows), (4096,), device=T.DEVICE)
            m = torch.randint(len(mine[1]), (256,), device=T.DEVICE)
            a = torch.randint(len(anchors[1]), (2048,), device=T.DEVICE)

            def out(data, j):
                return torch.sigmoid(T.forward(params, data[0][j], data[1][j]) / T.SCALE)

            own = ((out(mine[0], m) - mine[1][m]) ** 2 * mine[2][m]).sum() / mine[2][m].sum()
            loss = ((out(x, i) - target[i]) ** 2).mean() + 0.1 * own \
                + args.anchor * ((out(anchors[0], a) - anchors[1][a]) ** 2).mean()
            opt.zero_grad()
            loss.backward()
            opt.step()
            with torch.no_grad():
                for p, limit in zip(params, (505 / T.QA, 505 / T.QA, 127 * 128 / T.QB)):
                    p.clamp_(-limit, limit)
            if step % 1000 == 0:
                s = score(params)
                print(f"lr {lr:g} step {step}: Stockfish {s[0]:.5f}, Mars games {s[1]:.5f}, "
                      f"median change {s[2]:.1f} cp", flush=True)
                if best is None or s[0] < best[0]:
                    best = (s[0], lr, step, [p.detach().clone() for p in params])
    T.save(args.output, header, kbmap, best[3])
    _, _, saved = T.load(args.output)
    after = score([p.to(T.DEVICE) for p in saved])
    print(f"kept lr {best[1]:g} step {best[2]}: Stockfish {before[0]:.5f} -> {after[0]:.5f}, "
          f"Mars games {before[1]:.5f} -> {after[1]:.5f}, median change {after[2]:.1f} cp; wrote {args.output}")


if __name__ == "__main__":
    main()
