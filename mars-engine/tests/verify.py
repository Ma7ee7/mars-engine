"""Verification suite for Mars 0.4.1.

    .venv\\Scripts\\python tests\\verify.py                # everything
    .venv\\Scripts\\python tests\\verify.py --quick        # smaller position sets

Parity tests need the original Kestrel V4 executable and network. They are looked for
one folder above this project; override with --original and --original-net.
"""
from __future__ import annotations

import argparse
import hashlib
import queue
import random
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

import chess

ROOT = Path(__file__).resolve().parent.parent
ENGINE = ROOT / "bin" / "Mars-0.4.1.exe"
NET = ROOT / "bin" / "mars-0.4.ksn4"
NET_SHA256 = "dc7fec04fd334c13fa7abe9e382286a559178aafa2b9d31f98da0cd51e54ef1b"

BENCH_FENS = [
    chess.STARTING_FEN,
    "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",
    "r1bqkbnr/pppp1ppp/2n5/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R b KQkq - 3 3",
    "8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1",
    "r4rk1/1pp1qppp/p1np1n2/2b1p1B1/2B1P1b1/P1NP1N2/1PP1QPPP/R4RK1 w - - 0 10",
    "6k1/5pp1/7p/8/3R4/6P1/5PKP/1r6 w - - 0 40",
]

# Published perft counts (chessprogramming.org "Perft Results").
PERFT = [
    (chess.STARTING_FEN, 5, 4865609),
    (BENCH_FENS[1], 4, 4085603),
    ("8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1", 5, 674624),
    ("r3k2r/Pppp1ppp/1b3nbN/nP6/BBP1P3/q4N2/Pp1P2PP/R2Q1RK1 w kq - 0 1", 4, 422333),
    ("rnbq1k1r/pp1Pbppp/2p5/8/2B5/8/PPP1NnPP/RNBQK2R w KQ - 1 8", 4, 2103487),
    (BENCH_FENS[4], 4, 3894594),
]

failures: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""), flush=True)
    if not ok:
        failures.append(name)


class Uci:
    """Minimal line-level UCI driver, so tests see exactly what the engine prints."""

    def __init__(self, exe: Path, net: Path | None = None) -> None:
        cmd = [str(exe)] + ([str(net)] if net else [])
        self.p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
        self.lines: queue.Queue[str] = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        for line in self.p.stdout:  # type: ignore[union-attr]
            self.lines.put(line.rstrip("\r\n"))

    def send(self, line: str) -> None:
        self.p.stdin.write(line + "\n")  # type: ignore[union-attr]
        self.p.stdin.flush()  # type: ignore[union-attr]

    def until(self, prefix: str, timeout: float = 120) -> list[str]:
        out = []
        end = time.monotonic() + timeout
        while True:
            line = self.lines.get(timeout=max(0.01, end - time.monotonic()))
            out.append(line)
            if line.startswith(prefix):
                return out

    def ready(self) -> None:
        self.send("isready")
        self.until("readyok")

    def configure(self, threads: int, hash_mb: int) -> None:
        self.send(f"setoption name Threads value {threads}")
        self.send(f"setoption name Hash value {hash_mb}")
        self.ready()

    def search(self, position: str, go: str) -> list[str]:
        self.send(position)
        self.send(go)
        return self.until("bestmove")

    def close(self) -> None:
        try:
            self.send("quit")
            self.p.wait(10)
        except Exception:
            self.p.kill()


def strip_timing(lines: list[str]) -> list[str]:
    return [re.sub(r" (nps|time) \d+| ponder \S+$", "", line) for line in lines]


def random_games(n: int, seed: int) -> list[list[str]]:
    """Deterministic random games, biased towards captures and checks to reach varied material."""
    rng = random.Random(seed)
    games = []
    for _ in range(n):
        board, moves = chess.Board(), []
        for _ in range(rng.randint(6, 140)):
            legal = list(board.legal_moves)
            if not legal or board.is_insufficient_material():
                break
            sharp = [m for m in legal if board.is_capture(m) or m.promotion or board.is_castling(m)]
            move = rng.choice(sharp if sharp and rng.random() < 0.35 else legal)
            moves.append(move.uci())
            board.push(move)
        games.append(moves)
    return games


def fen_of(moves: list[str]) -> str:
    board = chess.Board()
    for m in moves:
        board.push_uci(m)
    return board.fen()


def cli(exe: Path, *args: str, stdin: str = "") -> str:
    return subprocess.run([str(exe), *args], input=stdin, capture_output=True, text=True, check=True,
                          timeout=900).stdout.strip()


def py_perft(board: chess.Board, depth: int) -> int:
    if depth == 1:
        return board.legal_moves.count()
    total = 0
    for move in board.legal_moves:
        board.push(move)
        total += py_perft(board, depth - 1)
        board.pop()
    return total


def test_identification() -> None:
    print("UCI initialisation and identification")
    e = Uci(ENGINE)
    e.send("uci")
    out = e.until("uciok", 30)
    check("id name Mars 0.4.1", "id name Mars 0.4.1" in out)
    check("id author Kane", "id author Kane" in out)
    check("default Threads 4", "option name Threads type spin default 4 min 1 max 256" in out)
    check("default Hash 256", "option name Hash type spin default 256 min 1 max 4096" in out)
    check("Ponder off by default", "option name Ponder type check default false" in out)
    e.ready()
    check("isready -> readyok", True)
    e.close()
    check("exits cleanly on quit", e.p.returncode == 0)


def test_network() -> None:
    print("Network")
    digest = hashlib.sha256(NET.read_bytes()).hexdigest()
    check("mars-0.4.ksn4 is the released network", digest == NET_SHA256, digest[:16])
    params = (NET.stat().st_size - 64) // 2
    check("about 9.46M parameters", 9_450_000 < params < 9_470_000, f"{params:,} int16 words")
    missing = subprocess.run([str(ENGINE), str(ROOT / "bin" / "nope.ksn4")], capture_output=True, text=True,
                             input="quit\n", timeout=30)
    check("missing network is a clean error", missing.returncode == 1 and "cannot open" in missing.stderr)


def test_movegen(quick: bool) -> None:
    print("Legal move generation and perft")
    for fen, depth, expected in PERFT:
        got = int(cli(ENGINE, "perft", str(depth), fen))
        check(f"perft {depth} {fen.split()[0][:24]}", got == expected, f"{got}")
    games = random_games(60 if quick else 300, seed=7)
    bad = 0
    for moves in games:
        fen = fen_of(moves)
        for depth in (1, 2):
            if int(cli(ENGINE, "perft", str(depth), fen)) != py_perft(chess.Board(fen), depth):
                bad += 1
                print("    mismatch:", depth, fen)
    check(f"perft 1-2 matches python-chess on {len(games)} random positions", bad == 0)


def test_incremental(quick: bool) -> None:
    print("Incremental evaluation parity (incremental accumulators vs full refresh)")
    out = cli(ENGINE, str(NET), "verify", "3" if quick else "4")
    m = re.search(r"checked (\d+) failures (\d+)", out)
    check("incremental == refresh", bool(m) and m.group(2) == "0", out)


def test_special_moves() -> None:
    print("Checkmate, stalemate, promotion, castling, en passant")
    e = Uci(ENGINE)
    e.configure(4, 64)

    def best(position: str, go: str = "go depth 8") -> tuple[str, str]:
        e.send("ucinewgame")
        out = e.search(position, go)
        return out[-1].split()[1], "\n".join(out)

    move, log = best("position fen 6k1/5ppp/8/8/8/8/5PPP/4R1K1 w - - 0 1")
    check("finds mate in 1", move == "e1e8" and "score mate 1" in log, move)
    move, log = best("position fen 7k/8/5K2/8/8/8/8/6Q1 w - - 0 1", "go depth 12")
    b = chess.Board("7k/8/5K2/8/8/8/8/6Q1 w - - 0 1")
    check("reports a short forced mate", "score mate" in log and chess.Move.from_uci(move) in b.legal_moves, move)
    move, _ = best("position fen rnb1kbnr/pppp1ppp/8/4p3/6Pq/5P2/PPPPP2P/RNBQKBNR w KQkq - 1 3")
    check("checkmated position -> bestmove 0000", move == "0000", move)
    move, _ = best("position fen 7k/5Q2/6K1/8/8/8/8/8 b - - 0 1")
    check("stalemate -> bestmove 0000", move == "0000", move)
    # Promotion capture is the only winning move here.
    move, _ = best("position fen 1r5k/P7/8/8/8/8/8/7K w - - 0 1", "go depth 10")
    check("promotes", move in ("a7b8q", "a7b8r"), move)
    move, _ = best("position fen 7k/8/8/8/8/8/p7/1R5K b - - 0 1", "go depth 10")
    check("promotes as black", move in ("a2b1q", "a2b1r"), move)

    def only(position: str, move: str) -> bool:
        got, _ = best(position, f"go depth 2 searchmoves {move}")
        return got == move

    castle = "position fen r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1"
    check("castles king side", only(castle, "e1g1"))
    check("castles queen side", only(castle, "e1c1"))
    e.configure(1, 64)  # deterministic, so whole searches can be compared
    for seq, expected in [("e1g1", "e8c8"), ("e1c1", "e8g8")]:
        # the move list must be applied (both castles), then the right rooks must be there
        after = chess.Board("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1")
        after.push_uci(seq)
        after.push_uci(expected)
        a_ = strip_timing(best(f"{castle} moves {seq} {expected}", "go depth 6")[1].splitlines())
        z = strip_timing(best(f"position fen {after.fen()}", "go depth 6")[1].splitlines())
        check(f"castling in move list {seq} {expected} gives the right position", a_ == z)
    e.configure(4, 64)
    check("en passant available", only("position startpos moves e2e4 a7a6 e4e5 d7d5", "e5d6"))
    check("en passant in move list", only("position startpos moves e2e4 a7a6 e4e5 d7d5 e5d6", "c7d6"))
    check("underpromotion accepted", only("position fen 8/P6k/8/8/8/8/6K1/8 w - - 0 1", "a7a8n"))

    # Every move the engine plays in self-play must be legal according to python-chess.
    board, moves = chess.Board(), []
    e.send("ucinewgame")
    illegal = None
    while not board.is_game_over(claim_draw=True) and len(moves) < 300:
        pos = "position startpos" + (" moves " + " ".join(moves) if moves else "")
        mv = e.search(pos, "go nodes 4000")[-1].split()[1]
        if chess.Move.from_uci(mv) not in board.legal_moves:
            illegal = (board.fen(), mv)
            break
        board.push_uci(mv)
        moves.append(mv)
    check("self-play game is fully legal", illegal is None,
          illegal and str(illegal) or f"{len(moves)} plies, {board.result(claim_draw=True)}")
    e.close()


def test_clock() -> None:
    print("Clock management")
    e = Uci(ENGINE)
    e.configure(4, 256)
    pos = "position fen " + BENCH_FENS[4]

    def timed(go: str) -> float:
        e.send("ucinewgame")
        e.ready()
        start = time.monotonic()
        e.search(pos, go)
        return (time.monotonic() - start) * 1000

    for go, low, high in [
        ("go movetime 500", 450, 600),
        ("go wtime 180000 btime 180000 winc 2000 binc 2000", 1000, 26500),
        ("go wtime 600000 btime 600000 winc 5000 binc 5000", 3000, 85000),
        ("go wtime 5000 btime 5000 winc 0 binc 0", 20, 700),
        ("go wtime 200 btime 200 winc 0 binc 0", 0, 150),
        ("go wtime 250 btime 180000 winc 2000 binc 2000", 0, 130),
        ("go wtime 20 btime 20", 0, 60),
        ("go wtime 1000 btime 1000 winc 1000 binc 1000", 100, 700),
        ("go wtime 60000 btime 60000 movestogo 1", 1000, 42100),
    ]:
        ms = timed(go)
        check(go, low <= ms <= high, f"{ms:.0f} ms")

    forced = "position fen 7k/8/5K2/8/8/8/7R/8 b - - 0 1"
    clock_reply = e.search(forced, "go wtime 180000 btime 180000 winc 2000 binc 2000")
    check("game clock returns the only legal move immediately",
          len(clock_reply) == 1 and clock_reply[0].split()[:2] == ["bestmove", "h8g8"])
    fixed_depth = e.search(forced, "go depth 4")
    check("fixed-depth search analyses the forced move",
          any(line.startswith("info depth 4 ") for line in fixed_depth) and fixed_depth[-1].split()[1] == "h8g8")

    # A whole 10+0.1 clock game against itself must never flag.
    e.send("ucinewgame")
    board, moves = chess.Board(), []
    clocks = [10_000.0, 10_000.0]
    lowest = 10_000.0
    while not board.is_game_over(claim_draw=True) and len(moves) < 200:
        side = 0 if board.turn == chess.WHITE else 1
        pos_cmd = "position startpos" + (" moves " + " ".join(moves) if moves else "")
        start = time.monotonic()
        mv = e.search(pos_cmd, f"go wtime {int(clocks[0])} btime {int(clocks[1])} winc 100 binc 100")[-1].split()[1]
        clocks[side] -= (time.monotonic() - start) * 1000
        lowest = min(lowest, clocks[side])
        if clocks[side] <= 0:
            break
        clocks[side] += 100
        board.push_uci(mv)
        moves.append(mv)
    check("10s+0.1 self-play never flags", lowest > 0, f"lowest clock {lowest:.0f} ms, {len(moves)} plies")
    e.close()


def test_interrupt() -> None:
    print("Search interruption")
    e = Uci(ENGINE)
    e.configure(4, 256)
    e.send("position startpos")
    worst = 0.0
    for go in ["go infinite", "go wtime 600000 btime 600000", "go ponder wtime 60000 btime 60000"]:
        for _ in range(5):
            e.send(go)
            time.sleep(0.3)
            start = time.monotonic()
            e.send("stop")
            e.until("bestmove", 10)
            worst = max(worst, (time.monotonic() - start) * 1000)
    check("stop -> bestmove", worst < 150, f"worst {worst:.0f} ms over 15 stops")

    e.send("go ponder wtime 3000 btime 3000")
    time.sleep(1.0)
    early = [e.lines.get() for _ in range(e.lines.qsize())]
    check("pondering does not move before ponderhit", not any(x.startswith("bestmove") for x in early))
    start = time.monotonic()
    e.send("ponderhit")
    e.until("bestmove", 10)
    check("ponderhit -> timed bestmove", time.monotonic() - start < 1.0)

    # The reply to ponder on must be a legal answer to the move played.
    e.send("ucinewgame")
    e.ready()
    words = e.search("position startpos", "go wtime 60000 btime 60000")[-1].split()
    board = chess.Board()
    board.push_uci(words[1])
    check("bestmove names a legal expected reply",
          len(words) == 4 and words[2] == "ponder" and chess.Move.from_uci(words[3]) in board.legal_moves, " ".join(words))

    # With 60 s on the clock the soft target is about 1.4 s (at most 2.0 s when the best move is unsettled).
    def ponder_then_hit(seconds: float) -> tuple[float, str]:
        e.send("ucinewgame")
        e.ready()
        e.send("position startpos moves e2e4 e7e5")
        e.send("go ponder wtime 60000 btime 60000")
        time.sleep(seconds)
        while not e.lines.empty():
            e.lines.get()
        begin = time.monotonic()
        e.send("ponderhit")
        lines = e.until("bestmove", 30)
        return (time.monotonic() - begin) * 1000, lines

    # Lines printed before ponderhit are drained first: a GUI may ignore them.
    ms, lines = ponder_then_hit(3.0)
    check("ponderhit after the target has passed answers at once", ms < 150, f"{ms:.0f} ms")
    check("a score and line still precede the move", any(" score " in x and " pv " in x for x in lines[-3:-1]))
    ms, _ = ponder_then_hit(0.1)
    check("early ponderhit keeps searching up to the target", 500 < ms < 6000, f"{ms:.0f} ms")

    e.send("go infinite")
    e.send("isready")
    start = time.monotonic()
    e.until("readyok", 5)
    check("isready answered during search", time.monotonic() - start < 1.0)
    e.send("quit")
    e.p.wait(10)
    check("quit during search exits", e.p.returncode == 0)


def test_parity(original: Path, original_net: Path, quick: bool) -> None:
    print("Parity with the original Kestrel V4 executable")
    games = random_games(120 if quick else 1500, seed=11)
    fens = BENCH_FENS + [fen_of(g) for g in games]
    stdin = "\n".join(fens) + "\n"
    for mode in ("eval", "qsearch"):
        a = cli(original, str(original_net), mode, stdin=stdin)
        b = cli(ENGINE, str(NET), mode, stdin=stdin)
        check(f"{mode}: {len(fens)} positions identical", a == b and len(a.split()) == len(fens))
    a = cli(original, str(original_net), "bench", "13", "1", "64").splitlines()[-1].split()
    b = cli(ENGINE, str(NET), "bench", "13", "1", "64").splitlines()[-1].split()
    check("bench depth 13 node count identical", a[0] == "nodes" and a[1] == b[1], f"{a[1]} vs {b[1]} nodes")

    old, new = Uci(original, original_net), Uci(ENGINE, NET)
    for hash_mb in (32, 256):
        for engine in (old, new):
            engine.configure(1, hash_mb)
        compared, differences = 0, 0
        positions = BENCH_FENS + [fen_of(g) for g in games[: (20 if quick else 120)]]
        for go in ("go depth 10", "go nodes 50000"):
            for fen in positions:
                for engine in (old, new):
                    engine.send("ucinewgame")
                a_ = strip_timing(old.search("position fen " + fen, go))
                b_ = strip_timing(new.search("position fen " + fen, go))
                compared += 1
                if a_ != b_:
                    differences += 1
                    print("    differs:", go, fen)
        check(f"search output identical (1 thread, {hash_mb} MB)", differences == 0,
              f"{compared} searches: every depth, score, node count, PV and bestmove")

    # Consecutive moves of one game without ucinewgame: TT and history carry over.
    for engine in (old, new):
        engine.send("ucinewgame")
    moves = max(games, key=len)[:60]
    differences = 0
    for ply in range(len(moves)):
        pos = "position startpos" + (" moves " + " ".join(moves[:ply]) if ply else "")
        differences += strip_timing(old.search(pos, "go nodes 20000")) != strip_timing(new.search(pos, "go nodes 20000"))
    check(f"stateful {len(moves)}-ply game identical", differences == 0)
    old.close()
    new.close()


def test_performance(original: Path | None, original_net: Path | None) -> None:
    print("Performance")

    def nps(exe: Path, net: Path, threads: int) -> int:
        runs = [int(cli(exe, str(net), "bench", "15" if threads == 1 else "16", str(threads), "256").split()[-1])
                for _ in range(3)]
        return sorted(runs)[1]

    for threads in (1, 4):
        mars = nps(ENGINE, NET, threads)
        line = f"    {threads} thread(s): Mars {mars:,} nps"
        if original:
            base = nps(original, original_net, threads)  # type: ignore[arg-type]
            line += f"  |  original {base:,} nps  |  {100 * (mars / base - 1):+.1f}%"
        print(line)
        check(f"{threads}-thread bench runs", mars > 0)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--original", type=Path, default=ROOT.parent / "Kestrel-V4.exe")
    ap.add_argument("--original-net", type=Path, default=ROOT.parent / "kestrel-v4.ksn4")
    args = ap.parse_args()

    test_identification()
    test_network()
    test_movegen(args.quick)
    test_incremental(args.quick)
    test_special_moves()
    test_clock()
    test_interrupt()
    if args.original.exists() and args.original_net.exists():
        test_parity(args.original, args.original_net, args.quick)
        test_performance(args.original, args.original_net)
    else:
        print("Original Kestrel V4 not found: parity NOT tested.")
        failures.append("parity skipped")
        test_performance(None, None)

    print(f"\n{'ALL TESTS PASSED' if not failures else f'{len(failures)} FAILED: {failures}'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
