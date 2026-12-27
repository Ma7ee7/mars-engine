"""Clocked games between mars-c195 and mars-0.2 with the bot's own engine settings.

Same executable, 8 threads, 256 MB, no pondering, 3+2, one game at a time. Only the network differs.
Openings are the first 8 half-moves of the bot's Lichess games, each played with both colours.
Appends every game to data/real-c195.pgn. Run with .venv from the training folder.
"""
import glob
import math
import random
import time
from pathlib import Path

import chess
import chess.engine
import chess.pgn

HERE = Path(__file__).parent
BIN = HERE.parent / "bin"
NETS = {"Mars-c195": BIN / "mars-c195.ksn4", "Mars-0.2": BIN / "mars-0.2.ksn4"}
BASE, INC, PAIRS = 180.0, 2.0, 20


def openings():
    found = {}
    for path in sorted(glob.glob(str(HERE.parent / "games" / "*.pgn"))):
        with open(path, encoding="utf-8") as f:
            moves = list(chess.pgn.read_game(f).mainline_moves())[:8]
        if len(moves) == 8:
            board = chess.Board()
            for m in moves:
                board.push(m)
            found.setdefault(board.epd(), moves)
    pool = list(found.values())
    random.Random(12).shuffle(pool)
    return pool[:PAIRS]


def play(engines, names, opening):
    board = chess.Board()
    for m in opening:
        board.push(m)
    clock, game = [BASE, BASE], object()      # [black, white], indexed by board.turn
    while not board.is_game_over(claim_draw=True):
        side = board.turn
        limit = chess.engine.Limit(white_clock=clock[1], black_clock=clock[0], white_inc=INC, black_inc=INC)
        start = time.monotonic()
        move = engines[names[not side]].play(board, limit, game=game).move
        clock[side] -= time.monotonic() - start
        if clock[side] <= 0:
            return board, ("0-1" if side else "1-0"), "time forfeit", clock
        clock[side] += INC
        board.push(move)
    outcome = board.outcome(claim_draw=True)
    return board, outcome.result(), outcome.termination.name.lower(), clock


def main():
    engines = {}
    for name, net in NETS.items():
        e = chess.engine.SimpleEngine.popen_uci([str((BIN / "Mars-0.2.exe").resolve()), str(net.resolve())],
                                                timeout=30)
        e.configure({"Threads": 8, "Hash": 256})
        engines[name] = e
    w = d = l = 0
    games = [(o, names) for o in openings() for names in (("Mars-c195", "Mars-0.2"), ("Mars-0.2", "Mars-c195"))]
    for n, (opening, names) in enumerate(games, 1):
        board, result, why, clock = play(engines, names, opening)    # names = (white, black)
        record = chess.pgn.Game.from_board(board)
        record.headers.update(Event="Mars network test", Round=str(n), White=names[0], Black=names[1],
                              Result=result, TimeControl="180+2", Termination=why)
        with open(HERE / "data" / "real-c195.pgn", "a") as f:
            print(record, file=f, end="\n\n")
        white = {"1-0": 1.0, "0-1": 0.0}.get(result, 0.5)
        score = white if names[0] == "Mars-c195" else 1 - white
        w, d, l = w + (score == 1), d + (score == 0.5), l + (score == 0)
        print(f"game {n}/{len(games)}: {names[0]} vs {names[1]} {result} ({why}, {len(board.move_stack)} half-moves, "
              f"clocks {clock[1]:.0f}s/{clock[0]:.0f}s) | new net W{w} D{d} L{l} = {(w + d / 2) / n:.1%}", flush=True)
    for e in engines.values():
        e.quit()


if __name__ == "__main__":
    main()
