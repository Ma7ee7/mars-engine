# Mars Engine

Mars 0.3 by Kane: a UCI chess engine (6.31M-parameter KSN4 network) and a Lichess bot around it.
It is Kestrel V4 renamed. The network file and the search are unchanged, and `tests\verify.py`
checks move and evaluation parity against the original executable.

## Quick start

| Step | Run | Notes |
|---|---|---|
| 1. Python environment | `scripts\Setup.cmd` | Creates `.venv` and fetches lichess-bot if missing |
| 2. Build the engine | `scripts\Build.cmd` | Needs Visual Studio 2022 Build Tools (C++) |
| 3. Check it | `scripts\Verify.cmd` | Several minutes; close heavy programs first |
| 4. Create the account | [docs/ACCOUNT_SETUP.md](docs/ACCOUNT_SETUP.md) | Once |
| 5. Play | `scripts\Start-Mars.cmd` | Starts the bot and the dashboard at http://127.0.0.1:8777 |

Stop: Ctrl+C once in the bot window, `scripts\Stop-Mars.cmd`, or the dashboard button. All of
these finish the current game first. Ctrl+C twice or "Stop now" ends it immediately.

`scripts\Dashboard.cmd` opens the dashboard alone; it can start and stop the bot.

## Layout

    bin\          Mars-0.3.exe and mars-0.3.ksn4
    source\       engine source, build.ps1, CMakeLists.txt
    bot\          supervisor, lichess-bot launcher with monitoring hooks, token tools
    bot\lichess-bot\   the unmodified upstream client (commit in bot\lichess-bot.commit)
    dashboard\    local web dashboard
    config\       mars.yml (settings); token.dpapi (your encrypted token)
    games\        one PGN per finished game
    logs\         supervisor.log, results.jsonl, lichess-bot\ (7 days of detail)
    tests\        engine verification and end-to-end integration test

## Documentation

- [Configuration](docs/CONFIGURATION.md)
- [Account setup](docs/ACCOUNT_SETUP.md)
- [Troubleshooting](docs/TROUBLESHOOTING.md)
- [Upgrading to Mars 0.3](docs/UPGRADING.md)
- [Progress log and test results](PROGRESS.md)

## Engine command line

    Mars-0.3.exe [network] [eval|qsearch|verify [depth]|bench [depth threads hashMB]]
    Mars-0.3.exe perft <depth> [fen]

With no arguments it speaks UCI and loads `mars-0.3.ksn4` from its own folder. It can be used in
any UCI chess GUI.
