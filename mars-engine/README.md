# Mars Engine

Mars 0.4.1 by Kane: a UCI chess engine (9.46M-parameter KSN4 network) and a Lichess bot around it.
Its network was trained from scratch and is not the Kestrel V4
network. The engine code and network format grew out of Kestrel V4, with changes to the search since.

Only the first release, Mars 0.1, was Kestrel V4 renamed. `tests\verify.py` still compares against
Kestrel V4 by default, so its parity checks are expected to fail for Mars 0.4.1.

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

    bin\          Mars-0.4.1.exe, Mars-0.4.1-avx512.exe and mars-0.4.ksn4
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
- [Models](docs/MODELS.md)
- [Account setup](docs/ACCOUNT_SETUP.md)
- [Troubleshooting](docs/TROUBLESHOOTING.md)
- [Upgrading to Mars 0.3](docs/UPGRADING.md)
- [Progress log and test results](PROGRESS.md)

## Engine command line

    Mars-0.4.1.exe [network] [eval|qsearch|verify [depth]|bench [depth threads hashMB]]
    Mars-0.4.1.exe perft <depth> [fen]

With no arguments it speaks UCI and loads `mars-0.4.ksn4` from its own folder. It can be used in
any UCI chess GUI.

`Mars-0.4.1-avx512.exe` plays the same moves at the same node count but searches faster. It needs a CPU
with AVX512-VNNI (AMD Zen 4, Intel Ice Lake or newer). Build it with `source\build.ps1 -Avx512`.
The bot is set to use it; on other CPUs, change `engine.name` in `config\mars.yml` and `ENGINE` in
`bot\common.py` to `Mars-0.4.1.exe`.
