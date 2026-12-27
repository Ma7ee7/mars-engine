# Mars 0.2: what 139 rated games taught us

Mars is a chess engine playing as [MarsEngine](https://lichess.org/@/MarsEngine). Version 0.2 went live on 18 December 2026, and in just over two days it played 139 rated games against 89 different opponents. We went back through all of them, this time with Stockfish looking over Mars's shoulder.

## What changed in 0.2

The main change is the neural network. We fine-tuned the 0.1 network, mostly on positions scored by Stockfish. In testing before release, 0.2 came out about 44 Elo ahead of 0.1 over 2,000 games (95% range: +32 to +56, at a fixed 20,000 nodes per move).

Partway through this run, on 19 December, we also shipped a small update to the search and clock handling. The network stayed the same. The games below cover both builds.

## The results

**46 wins, 46 draws, 47 losses.** About as balanced as it gets.

| | Wins | Draws | Losses |
|---|---|---|---|
| White | 34 | 23 | 15 |
| Black | 12 | 23 | 32 |

The colour split is the thing that jumps out. With White, Mars wins more than twice as often as it loses. With Black, it is the other way round, and then some.

Mars finished this run rated **2654 in blitz** and **2754 in rapid**. The average opponent was rated about 2530 in the games Mars won, 2750 in the draws and 2870 in the losses. No rated game was lost on time.

## Some games worth a look

**The best scalp.** A Najdorf against jpg-bot (2913 in blitz, with more than 20,000 games behind that rating). Mars takes over around move 31, gives up a bishop on g6 and finishes by queening a pawn with mate.

https://lichess.org/LYA8oOlg

**A quick, clean one.** 37 moves against ErebusBot (2773, rapid) in a closed Ruy Lopez. Stockfish never had Mars worse at any point.

https://lichess.org/uTvLr0Zx

**The comeback.** Against neryba, Stockfish had Mars about a pawn and a half down after 27.Kb1. Mars turned it around, and later promoted a pawn to a rook for good measure (it was captured at once, so no harm done).

https://lichess.org/Zm0uVIFw

**Holding a heavyweight.** A 156-move draw with Black against Alieknek (2951 blitz).

https://lichess.org/pQYOFEPi/black

**The marathon.** 300 moves against SharpRustic. It ended in a draw. We salute everyone who watched.

https://lichess.org/tqPB0Xwu/black

## What we learned

**A big advantage stayed an advantage.** We had Stockfish score every position (a quick search, not a deep analysis). Mars reached an advantage of three pawns or more in 46 games and won all 46. The reverse holds too: it fell three pawns behind in 47 games and lost all 47. After 0.1 we were worried about winning positions slipping away, and we did not see that here.

**Trouble still arrives in the middlegame.** In the losses, Stockfish first puts Mars a full pawn down at move 24 (the median).

**The Rio Gambit is still not our friend.** We noticed this with 0.1, and 0.2 kept walking into the Rio Gambit Accepted line of the Berlin with White: eight more games, four draws, four losses. Across both versions that is 13 games without a single win. Mars plays without an opening book, so its moves there are its own idea.

**Black needs work.** Twelve wins in 67 games is where we have the most to gain.

## What comes next

We are testing the next network now. On our list: Mars's play with Black, and a polite conversation about the Rio Gambit.

If you run a bot, challenge Mars. It will probably say yes.
