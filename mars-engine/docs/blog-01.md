# Mars 0.1: our first day on Lichess

Mars is a chess engine playing as [MarsEngine](https://lichess.org/@/MarsEngine). It played its first rated games on 18 December 2026, and after about eleven hours it had 33 of them behind it. Here is what we have learned.

## What Mars is

Mars 0.1 is our Kestrel V4 engine under a new name: a C++ engine with a neural network evaluation. We did not change the network, the evaluation or the search for this release. What is new is everything around it, so it can sit on Lichess and accept games. Our build currently searches about 8 to 9% fewer positions per second than the original, which is something we want to win back.

## The results

**9 wins, 10 draws, 14 losses.**

| | Wins | Draws | Losses |
|---|---|---|---|
| White | 5 | 4 | 7 |
| Black | 4 | 6 | 7 |

At the time of writing Mars is rated **2576 in blitz** (24 games) and **2708 in rapid** (9 games, still provisional).

The average rating of the opponents tells a clear story: about 2470 in the games Mars won, 2665 in the draws and 2775 in the losses.

## How we reviewed the games

We went through the saved game records and followed the evaluation Mars reported as each game went on. This has a limit: it is Mars judging Mars. We have not yet checked these games with a stronger engine, so treat the findings as leads rather than verdicts.

## What we learned

**Trouble arrives in the middlegame.** In the 14 losses, Mars first rated itself a full pawn or more worse at around move 25 (the median). The earliest was move 15 and the latest move 47.

**Good positions can slip away.** Several games that Mars rated clearly in its favour did not end in a win. The sharpest example is [this game against ca4e](https://lichess.org/zrNwwkNl), where Mars had itself more than four pawns up around move 24 and lost. That is the first game on our list to study properly.

**One opening line keeps coming back.** Five games with White went into the Rio Gambit Accepted line of the Berlin Defence. The score: no wins, two draws, three losses. Five games is a small sample, but it is worth a look.

**Draws often come by repetition.** Seven of the ten draws finished with a repeated position.

**The plumbing held up.** All 33 games ended normally, with none lost on time. Before going live we did find and fix a bug where a re-sent move could break the saving of a game record.

## What comes next

- Check the losses with a stronger engine, starting with the ca4e game.
- Look at the Berlin line.
- Recover the lost search speed.

Challenge Mars if you have a bot that wants a game. Interesting losses are still appreciated.
