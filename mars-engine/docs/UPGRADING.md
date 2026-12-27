# Upgrading to Mars 0.2

Keep 0.1 runnable until 0.2 has proven itself.

1. Copy the whole project folder (for example to `mars-engine-0.1-backup`).
2. New network: put it in `bin\mars-0.2.ksn4`. The loader accepts KSN4 version 1 with width
   256, 512, 768, 1024 or 1536, 8 king buckets and 8 output buckets. Anything else needs
   matching changes in `source\nnue.h`.
3. Rename the version in:

   | File | What |
   |---|---|
   | `source\main.cpp` | `id name`, default network file name, header comment |
   | `source\CMakeLists.txt` | `project(... VERSION 0.2 ...)` |
   | `source\build.ps1` | `Mars-0.1` and `mars-0.1.ksn4` |
   | `bot\common.py` | `ENGINE` |
   | `config\mars.yml` | `engine.name`, greeting |
   | `tests\verify.py` | `ENGINE`, `NET`, `NET_SHA256`, id-name check |
   | `tests\integration.py` | engine version and process name |
   | `dashboard\index.html`, `README.md` | version text |

4. `scripts\Build.cmd`, then `scripts\Verify.cmd`. If you changed evaluation or search on
   purpose, the parity section will fail by design; point `--original` / `--original-net` at
   Mars 0.1 to see how far behaviour moved.
5. Play a few hundred games 0.2 against 0.1 offline before putting it online.
6. Stop the bot, swap the files, start it. The Lichess account and token stay the same.

## Updating lichess-bot

In `bot\lichess-bot` run `git pull`, then `tests\integration.py`. The monitoring hooks in
`bot\run_bot.py` depend on these names: `setup_board`, `final_queue_entries`, `next_event`,
`start`, `load_config`, `auto_log_directory`, `EngineWrapper.play_move` and
`EngineWrapper.add_comment`. If the test passes,
save the new commit: `git rev-parse HEAD` into `bot\lichess-bot.commit`.
