"""Make positions near the game positions, used to hold the network to its old behaviour.

Each is a game position followed by 1-6 random legal moves. Run with .venv.
"""
import json
import random
from pathlib import Path

import chess

DATA = Path(__file__).parent / "data"
COUNT = 200_000

rng = random.Random(1)
fens = [json.loads(line)["fen"] for line in open(DATA / "labels.jsonl")]
with open(DATA / "anchors.txt", "w") as f:
    made = 0
    while made < COUNT:
        board = chess.Board(rng.choice(fens))
        for _ in range(rng.randint(1, 6)):
            moves = list(board.legal_moves)
            if not moves:
                break
            board.push(rng.choice(moves))
        if board.is_valid() and not board.is_game_over():
            f.write(board.fen() + "\n")
            made += 1
print("done", made)
