# Progress log

## 2026-12-18

### Done
- **Inspected** Kestrel V4: header-only C++17 engine, KSN4 network (SHA-256 matches the given
  `b1732f2f...e07`). The original `Kestrel-V4.exe` was built with MinGW GCC 13.
- **Rebranded** to Mars 0.1 / Mars Engine / Kane: UCI identification, namespace, default network
  name, CMake, build script. UCI defaults are now 4 threads and 256 MB (were 1 and 32), and
  `Ponder` is advertised. No change to network, evaluation or search code.
- **Built** with MSVC 2022, AVX2, `/favor:AMD64`, link-time and profile-guided optimisation.
- **Lichess**: upstream lichess-bot pinned (`bot\lichess-bot.commit`), unmodified, in `.venv`.
- **Added**: supervisor, encrypted token storage, guarded BOT upgrade, dashboard, Windows
  scripts, documentation.
- **Token** stored (DPAPI) for account `marsengine`. It also carries `engine:read` and
  `engine:write`, which the bot does not need.

### Test results

`tests\verify.py`: all passed.
- UCI identification and defaults; network byte-identical, clean error if missing.
- Perft on 6 published positions; perft 1-2 matches python-chess on 300 random positions.
- Incremental accumulators equal full refresh at every checked node.
- Mate, stalemate, promotion, castling, en passant; a legal self-play game.
- Clock limits, a 10s+0.1 self-play game without flagging; stop, ponderhit, quit.
- Parity with the original: raw evaluation and quiescence identical on 1506 positions; 252
  searches at both 32 and 256 MB identical in every depth, score, node count, PV and best move
  (1 thread); a 60-ply game with retained hash identical; bench node count identical.

`tests\integration.py` (local imitation of Lichess, not Lichess itself): all passed.
Start, single instance, live board, full game, HTTP 429, dropped stream, PGN with evaluations,
crash restart, graceful and forced stop, no orphan processes, token absent from all files.

### Speed
Seven alternating runs of `bench 17` each, median nodes per second:

| Threads | Original (GCC) | Mars 0.1 (MSVC) | Difference |
|---|---|---|---|
| 1 | 1,863,833 | 1,693,787 | -9.1% |
| 4 | 5,912,702 | 5,429,818 | -8.2% |

Same moves at the same node count, but slightly fewer nodes per second under a clock. Compiling
with MinGW-w64 GCC would likely close the gap; no GCC is installed and WSL does not start on
this PC. Not done: it needs a compiler download.

### Found and fixed along the way
- lichess-bot: a re-sent move (rate limit or lost connection) duplicated its engine comment and
  made PGN saving crash. Fixed by a hook in `bot\run_bot.py`.
- Supervisor/dashboard: stale "online" after a crash; over-long restart wait after an old rate
  limit.

### Not yet done
- [x] Upgrade `marsengine` to BOT (done by the user)
- [x] Connect to the real Lichess (2026-12-18 02:17 EST; Lichess reports it online)
- [x] Complete a real game

First game on Lichess, `DnVPxtvO` (casual, no clock, against Lichess AI level 5): connection,
moves, PGN and result recording worked. It ended after 3 half-moves when Mars's side resigned
(automatic resigning is off), so it does not show a full game.

Rated bot matchmaking was switched on at the user's request.

**Verified end to end** with `TZpMppuE`: rated 5+5 rapid against BOT little-0 (2965), started by
Mars's own matchmaking. 164 half-moves, lost by checkmate, no time trouble (lowest clock 82 s),
PGN saved with 82 evaluations, no errors or restarts. Each evaluation is stored at the end of that
move's PV side line, not on the played move; a training converter must read it from there.

## Mars 0.2 (2026-12-18)

- Network fine-tuned from 0.1 on Stockfish 18 scores (Ceibo/Spike sparring and Lichess games) plus
  older Stockfish labels; scripts in `training\`. Search code unchanged. Bot uses 8 threads.
- 2,000 games against 0.1 at 20,000 nodes: +44 Elo (95% +32 to +56).
- Against Spike 1.4.2, 600 games each: 40.3% (0.1: 35.2%). Ceibo comparison incomplete
  (Ceibo crashes; replay not finished).
- Before going live: `bench` and `verify 2` passed (8365 nodes, 0 failures). The full
  `tests\verify.py` run was stopped before finishing; `tests\integration.py` not run.
- 0.1 is kept in `..\mars-engine-0.1-backup`.

## Mars 0.3 (2026-12-22)

- New network trained from scratch with `training\mars_train_colab.ipynb` (stopped at superbatch 195
  of 200), rescaled to Mars 0.2's evaluation scale. Search code unchanged; rebuilt as Mars-0.3.exe.
- Against 0.2: 400 games at 20,000 nodes 339W 33D 28L; 3+2 with 8 threads, stopped after 7 games,
  4W 3D 0L.
- `tests\verify.py --quick`: only the 6 parity checks against Kestrel V4 fail (expected, new network).
  `tests\integration.py` passed with the new network under the 0.2 name; the rerun on the 0.3 build
  was stopped before finishing.
- Launched on Lichess 2026-12-22. 0.2 files are kept in `bin\`; the old experiment formerly called
  `mars-0.3.ksn4` is now `mars-exp-0.3.ksn4`.

- 2026-12-22: bullet enabled. `bot\run_bot.py` picks outgoing time controls so games keep to 2 bullet / 9 blitz / 5 rapid in 16.

## Mars 0.3.1 (2026-12-23), built, not live

- Pondering support: `bestmove` names the expected reply, time spent pondering counts toward the
  move's soft target (the hard limit still counts from ponderhit), and the last info line is
  repeated after a ponderhit. Same network. Old sources are in `source\backup-0.3`.
- `tests\verify.py --quick --original bin\Mars-0.3.exe --original-net bin\mars-0.3.ksn4`: all
  passed, so searches without pondering are identical to 0.3. `tests\integration.py` not run.
- `training\ponder_match.py` (30s+0.3, 0.3.1 pondering against 0.3 not): stopped at 102 of 400
  games because the PC ran too hot with 5 games at once. +16 =77 -9, +24 Elo (95% -6 to +55),
  so not yet conclusive. Results in `training\data\ponder_match.jsonl`.
- To resume: the script overwrites that file and starts from the first opening, so first make it
  skip openings already there, and run with `--jobs 2`. Wait for the user's go-ahead.
- Before going live: set `engine.name` and `ponder: true` in `config`, and check that the bot
  really ponders (`ponderhit` in the log). Pondering roughly doubles CPU use during games.

## Mars 0.4 (2026-12-27)

- New, wider network (1536 against 1024) trained from scratch. Search as in 0.3.1; pondering is
  supported but still off in `config`.
- New AVX-512 build, `Mars-0.4-avx512.exe`, which the bot uses. Results are identical to the AVX2 build.
- Network against 0.3, both on the Mars-0.3 executable, 1 thread: 400 games at 20,000 nodes
  125W 180D 95L, +26 Elo (95% +2 to +50); 600 games at 5s+0.05 127W 357D 116L, +6 Elo (-10 to +22).
  Not tested with 8 threads or longer clocks.
- Speed with 8 threads, median of 3 runs of `bench 19`: 0.3 10.0M nodes/s, 0.4 AVX2 8.3M,
  0.4 AVX-512 9.6M.
- The old experiment formerly called `mars-0.4.ksn4` is now `mars-exp-0.4.ksn4`.

## Mars 0.4.1 (2026-12-27)

- Same network as 0.4 (`mars-0.4.ksn4`). The transposition table key now groups nearby fifty-move
  counters instead of using the exact count, so more earlier results are reused.
- Against 0.4, 1 thread, 16 MB hash, no pondering: 1,200 games at 40,000 nodes 306W 643D 251L,
  +16 Elo (95% +3 to +29); 800 games at 5s+0.05 157W 527D 116L, +18 Elo (+5 to +30).
  Not tested with 8 threads, pondering or longer clocks. Played with `training\engine_match.py`.
- Bot settings: pondering on and Hash 1024 MB (was off and 256). Neither was measured in a match.
- Dashboard: engine output while pondering is read against the predicted position, which stops
  the "monitoring hook failed" errors.
- Tried and left off: using more of the clock (`build.ps1 -Tag clock2 -Define MARS_CLOCK2`),
  600 games at 5s+0.05 107W 395D 98L, +5 Elo (-9 to +20), not conclusive.
- `tests\verify.py --quick` all passed, with the AVX-512 build as the parity reference: both builds
  search identically. `tests\integration.py` all passed on a copy of the project with 3 threads.
