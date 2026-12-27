"""Gentle fine-tune of Mars 0.1 on Stockfish 18 scores (sparring + Lichess games) and the older
Stockfish-labelled human positions. Losses and draws count more. Run with a Python that has torch.
  python train_sf.py --blend 0.5 --output ../bin/mars-0.5.ksn4
"""
import argparse
import json
import random
from pathlib import Path

import torch

import train as T
import train_external as E

WEIGHT = {0.0: 3.0, 0.5: 2.0, 1.0: 1.0}
HELD = 4_000


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--blend", type=float, required=True, help="share of Stockfish 18 in the target")
    ap.add_argument("--output", type=Path, required=True)
    ap.add_argument("--lr", type=float, default=2e-5)
    ap.add_argument("--steps", type=int, default=6000)
    args = ap.parse_args()
    header, kbmap, start = T.load(T.SOURCE)
    start_dev = [p.to(T.DEVICE) for p in start]

    def prepare(rows, blend):
        x = T.to_device(T.encode([r["fen"] for r in rows], kbmap))
        cp = torch.tensor([r["cp"] for r in rows], dtype=torch.float32, device=T.DEVICE)
        base = T.predict(start_dev, x)
        fit = cp.abs() < 600
        unit = (cp[fit] * base[fit]).sum() / (cp[fit] ** 2).sum()
        target = blend * torch.sigmoid(cp * unit / T.SCALE) + (1 - blend) * torch.sigmoid(base / T.SCALE)
        weight = torch.tensor([WEIGHT[r.get("mars", 1.0)] for r in rows], device=T.DEVICE)
        print(f"{len(rows)} positions, unit {unit.item():.2f}", flush=True)
        return x, target, weight

    rows = [json.loads(line) for line in open(T.DATA / "stockfish.jsonl")]
    rows = [r for r in rows if r["quiet"] and not r["mate"] and abs(r["cp"]) < 2000]
    random.Random(2).shuffle(rows)
    strong = prepare(rows, args.blend)
    human = prepare(E.external(), 0.25)
    anchors, held_anchors = T.read_anchors(start, kbmap)

    def error(params):
        with torch.no_grad():
            p = torch.sigmoid(T.predict(params, (strong[0][0][:HELD], strong[0][1][:HELD])) / T.SCALE)
            return ((p - strong[1][:HELD]) ** 2).mean().item()

    torch.manual_seed(0)
    params = [p.clone().requires_grad_() for p in start_dev]
    opt = torch.optim.Adam(params, lr=args.lr)
    before = error(start_dev)

    def fit(data, i):
        x, target, weight = data
        p = torch.sigmoid(T.forward(params, x[0][i], x[1][i]) / T.SCALE)
        return ((p - target[i]) ** 2 * weight[i]).sum() / weight[i].sum()

    for step in range(args.steps):
        i = torch.randint(HELD, len(strong[1]), (2048,), device=T.DEVICE)
        j = torch.randint(len(human[1]), (2048,), device=T.DEVICE)
        a = torch.randint(len(anchors[1]), (2048,), device=T.DEVICE)
        keep = torch.sigmoid(T.forward(params, anchors[0][0][a], anchors[0][1][a]) / T.SCALE)
        loss = fit(strong, i) + fit(human, j) + ((keep - anchors[1][a]) ** 2).mean()
        opt.zero_grad()
        loss.backward()
        opt.step()
        with torch.no_grad():
            for p, limit in zip(params, (505 / T.QA, 505 / T.QA, 127 * 128 / T.QB)):
                p.clamp_(-limit, limit)
    T.save(args.output, header, kbmap, params)
    saved = [p.to(T.DEVICE) for p in T.load(args.output)[2]]
    drift = (T.predict(saved, held_anchors[0]) - T.predict(start_dev, held_anchors[0])).abs().median().item()
    print(f"unseen Stockfish 18 error {before:.5f} -> {error(saved):.5f}, median change {drift:.1f} cp; "
          f"wrote {args.output}")


if __name__ == "__main__":
    main()
