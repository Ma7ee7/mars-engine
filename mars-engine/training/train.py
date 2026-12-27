"""Fine-tune the Mars 0.1 KSN4 network on the labelled game positions.

Run with a Python that has torch. The format follows source/nnue.h.
  python train.py check    compare this model with the engine's own evaluation
  python train.py sweep    try several settings, scored on held-out games
  python train.py final --lr L --anchor A --steps N    train on all games and export
"""
import argparse
import json
import random
import struct
import subprocess
from pathlib import Path

import numpy as np
import torch

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(__file__).parent / "data"
SOURCE = ROOT / "bin" / "mars-0.1.ksn4"
OUTPUT = ROOT / "bin" / "mars-0.2.ksn4"
QA, QB, SCALE, KB, OB, PLANE = 255, 4096, 400, 8, 8, 768
DEVICE = "cuda" if torch.cuda.is_available() else "cpu"
PAD = KB * PLANE  # index of the all-zero feature row


def load(path):
    raw = path.read_bytes()
    assert raw[:4] == b"KSN4"
    header = raw[:64]
    width = struct.unpack_from("<7I", raw, 4)[1]
    kbmap = np.frombuffer(raw, np.uint8, 32, 32)
    at = 64

    def take(dtype, n):
        nonlocal at
        a = np.frombuffer(raw, dtype, n, at).astype(np.float32)
        at += n * np.dtype(dtype).itemsize
        return torch.tensor(a)

    ft = take("<i2", KB * PLANE * width).reshape(KB * PLANE, width) / QA
    bias = take("<i2", width) / QA
    out = take("<i2", OB * 2 * width).reshape(OB, 2 * width) / QB
    out_bias = take("<i4", OB) / (QA * QB)
    assert at == len(raw)
    return header, kbmap, [ft, bias, out, out_bias]


def save(path, header, kbmap, params):
    ft, bias, out, out_bias = [p.detach().cpu().numpy().astype(np.float64) for p in params]

    def q(a, scale, limit, dtype="<i2"):
        return np.clip(np.rint(a * scale), -limit, limit).astype(dtype).tobytes()

    body = (q(ft, QA, 505) + q(bias, QA, 505) + q(out, QB, 127 * 128) +
            q(out_bias, QA * QB, 2**31 - 1, "<i4"))
    path.write_bytes(header + body)


def encode(fens, kbmap):
    """Feature indices [n, 2 (side to move, other), 32] and the output bucket."""
    idx = np.full((len(fens), 2, 32), PAD, np.int64)
    bucket = np.zeros(len(fens), np.int64)
    for n, fen in enumerate(fens):
        placement, stm = fen.split()[:2]
        pieces, rank, file = [], 7, 0
        for c in placement:
            if c == "/":
                rank, file = rank - 1, 0
            elif c.isdigit():
                file += int(c)
            else:
                pieces.append(("PNBRQKpnbrqk".index(c), rank * 8 + file))
                file += 1
        kings = {p // 6: sq for p, sq in pieces if p % 6 == 5}
        for half in range(2):
            persp = (stm == "b") ^ half
            k = kings[persp] ^ (56 if persp else 0)
            mirror = (k & 7) >= 4
            kb = int(kbmap[(k >> 3) * 4 + ((k ^ (7 if mirror else 0)) & 7)])
            flip = (56 if persp else 0) ^ (7 if mirror else 0)
            for i, (p, sq) in enumerate(pieces):
                idx[n, half, i] = kb * PLANE + ((p // 6 != persp) * 6 + p % 6) * 64 + (sq ^ flip)
        bucket[n] = (len(pieces) - 2) // 4
    return torch.tensor(idx), torch.tensor(bucket)


def forward(params, idx, bucket):
    """Raw network output in centipawns for the side to move."""
    ft, bias, out, out_bias = params
    table = torch.cat([ft, ft.new_zeros(1, ft.shape[1])])
    acc = torch.nn.functional.embedding_bag(idx.reshape(-1, 32), table, mode="sum") + bias
    a = acc.clamp(0, 1).reshape(len(bucket), -1)
    return ((a * a * out[bucket]).sum(1) + out_bias[bucket]) * SCALE


@torch.no_grad()
def predict(params, x, chunk=8192):
    return torch.cat([forward(params, x[0][i:i + chunk], x[1][i:i + chunk])
                      for i in range(0, len(x[1]), chunk)])


def to_device(x):
    return tuple(t.to(DEVICE) for t in x)


def dataset(records, kbmap, lam):
    x = to_device(encode([r["fen"] for r in records], kbmap))
    score = torch.tensor([r["score"] for r in records], dtype=torch.float32, device=DEVICE)
    result = torch.tensor([r["result"] for r in records], device=DEVICE)
    target = lam * torch.sigmoid(score / SCALE) + (1 - lam) * result
    # Losses count most, then draws.
    weight = torch.tensor([{0.0: 3.0, 0.5: 2.0, 1.0: 1.0}[r["mars"]] for r in records], device=DEVICE)
    return x, target, weight, torch.sigmoid(score / SCALE)


def train(start, data, anchors, lr, anchor_weight, steps, watch=None, seed=0):
    torch.manual_seed(seed)
    x, target, weight, _ = data
    ax, ay = anchors
    params = [p.clone().to(DEVICE).requires_grad_() for p in start]
    opt = torch.optim.Adam(params, lr=lr)
    for step in range(1, steps + 1):
        i = torch.randint(len(target), (512,), device=DEVICE)
        j = torch.randint(len(ay), (2048,), device=DEVICE)
        fit = torch.sigmoid(forward(params, x[0][i], x[1][i]) / SCALE)
        keep = torch.sigmoid(forward(params, ax[0][j], ax[1][j]) / SCALE)
        loss = ((fit - target[i]) ** 2 * weight[i]).sum() / weight[i].sum() \
            + anchor_weight * ((keep - ay[j]) ** 2).mean()
        opt.zero_grad()
        loss.backward()
        opt.step()
        with torch.no_grad():
            params[0].clamp_(-505 / QA, 505 / QA)
            params[1].clamp_(-505 / QA, 505 / QA)
            params[2].clamp_(-127 * 128 / QB, 127 * 128 / QB)
        if watch and step % 100 == 0:
            watch(step, params)
    return params


def read_records():
    records = [json.loads(line) for line in open(DATA / "labels.jsonl")]
    return records, [r for r in records
                     if r["quiet"] and not r["mate"] and abs(r["score"]) < 2500 and r["ply"] >= 8]


def read_anchors(start, kbmap):
    fens = open(DATA / "anchors.txt").read().splitlines()
    x = to_device(encode(fens, kbmap))
    y = torch.sigmoid(predict([p.to(DEVICE) for p in start], x) / SCALE)
    n = len(fens) - 10_000  # the last 10k are never trained on
    return ((x[0][:n], x[1][:n]), y[:n]), ((x[0][n:], x[1][n:]), y[n:])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["check", "sweep", "final"])
    ap.add_argument("--lr", type=float)
    ap.add_argument("--anchor", type=float)
    ap.add_argument("--steps", type=int)
    ap.add_argument("--lam", type=float, default=0.75)
    args = ap.parse_args()
    header, kbmap, start = load(SOURCE)
    start_dev = [p.to(DEVICE) for p in start]
    records, usable = read_records()
    print(f"{len(records)} positions, {len(usable)} quiet, {len({r['game'] for r in usable})} games")

    if args.mode == "check":
        fens = [r["fen"] for r in records]
        mine = predict(start_dev, to_device(encode(fens, kbmap))).cpu().numpy()
        run = subprocess.run([str(ROOT / "bin" / "Mars-0.1.exe"), str(SOURCE), "eval"],
                             input="\n".join(fens) + "\n", capture_output=True, text=True, check=True)
        engine = np.array(run.stdout.split(), np.float32)
        diff = np.abs(mine - engine)
        print(f"vs engine: max difference {diff.max():.2f} cp over {len(fens)} positions")
        save(DATA / "roundtrip.ksn4", header, kbmap, start)
        print("unchanged export is byte-identical:", (DATA / "roundtrip.ksn4").read_bytes() == SOURCE.read_bytes())
        return

    anchors, held_anchors = read_anchors(start, kbmap)

    if args.mode == "sweep":
        # Split by game so held-out positions come from games never trained on.
        games = sorted({r["game"] for r in usable})
        random.Random(3).shuffle(games)
        folds = [set(games[i::4]) for i in range(4)]
        results = {}
        for lr in (3e-6, 1e-5, 3e-5):
            for aw in (0.5, 2.0):
                for held in folds:
                    tr = dataset([r for r in usable if r["game"] not in held], kbmap, args.lam)
                    va = dataset([r for r in usable if r["game"] in held], kbmap, args.lam)

                    def watch(step, params):
                        with torch.no_grad():
                            p = torch.sigmoid(predict(params, va[0]) / SCALE)
                            a = predict(params, held_anchors[0])
                            drift = (a - predict(start_dev, held_anchors[0])).abs().median()
                        results.setdefault((lr, aw, step), []).append(
                            [((p - va[1]) ** 2 * va[2]).sum().item() / va[2].sum().item(),
                             ((p - va[3]) ** 2).mean().item(), drift.item()])

                    train(start, tr, anchors, lr, aw, 1500, watch)
                base = []
                for held in folds:
                    va = dataset([r for r in usable if r["game"] in held], kbmap, args.lam)
                    p = torch.sigmoid(predict(start_dev, va[0]) / SCALE)
                    base.append([((p - va[1]) ** 2 * va[2]).sum().item() / va[2].sum().item(),
                                 ((p - va[3]) ** 2).mean().item()])
                base = np.mean(base, 0)
                mean = {k: np.mean(v, 0) for k, v in results.items() if k[:2] == (lr, aw)}
                step = min(mean, key=lambda k: mean[k][0])
                m = mean[step]
                print(f"lr {lr:g} anchor {aw:g} best step {step[2]}: held-out error {m[0]:.5f} "
                      f"(before {base[0]:.5f}), vs deep search {m[1]:.5f} (before {base[1]:.5f}), "
                      f"median change on other positions {m[2]:.1f} cp", flush=True)
        return

    data = dataset(usable, kbmap, args.lam)
    params = train(start, data, anchors, args.lr, args.anchor, args.steps)
    save(OUTPUT, header, kbmap, params)
    _, _, saved = load(OUTPUT)
    saved = [p.to(DEVICE) for p in saved]
    for name, p in (("before", start_dev), ("after", saved)):
        pred = torch.sigmoid(predict(p, data[0]) / SCALE)
        print(f"{name}: error on game positions {((pred - data[1]) ** 2 * data[2]).sum().item() / data[2].sum().item():.5f}")
    drift = (predict(saved, held_anchors[0]) - predict(start_dev, held_anchors[0])).abs()
    print(f"median change on unseen positions {drift.median().item():.1f} cp; wrote {OUTPUT}")


if __name__ == "__main__":
    main()
