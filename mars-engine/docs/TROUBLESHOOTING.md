# Troubleshooting

Start with `logs\supervisor.log`. `logs\lichess-bot\lichess-bot.log` has full detail.

| Symptom | Cause and fix |
|---|---|
| "No Lichess token stored" | Run `scripts\Set-Token.cmd`. |
| "is not a bot account" | Run `scripts\Upgrade-To-Bot.cmd`. |
| "401" or "has the scope" | Token revoked or wrong scope. Create a new `bot:play` token and store it again. |
| "Mars is already running" | Another bot window or the dashboard started it. Stop that one first. |
| "Port 8777 is in use" | The dashboard is already open; or change `dashboard.port`. |
| Challenge declined | Only standard blitz and rapid, 60 s to 30 min base. Edit `challenge` in `config\mars.yml`. |
| Loses on time | Raise `move_overhead` (e.g. 2000). |
| Goes offline overnight | The bot blocks idle sleep while running, but closing the lid, manual sleep or Windows Update restarts still stop it. |
| 429 / rate limited | Lichess asked us to wait. The client waits by itself; don't restart repeatedly. |
| No matchmaking games | `allow_matchmaking` is false, `challenge_timeout` not yet elapsed, or the daily bot-game limit. |
| Build fails | Install the "Desktop development with C++" workload in Visual Studio Build Tools 2022. |
| `.venv` broken (Python updated) | Delete `.venv`, run `scripts\Setup.cmd`. |
| Parity tests skipped | They need `Kestrel-V4.exe` and `kestrel-v4.ksn4` one folder above this project. |

## Recovery behaviour

- A dropped game or event stream is reopened by lichess-bot.
- If the bot process crashes, the supervisor restarts it after 5 s, doubling up to 5 min
  (at least 60 s after a rate limit).
- Account and token errors are not retried.
- A Windows job object ensures no engine or bot process outlives the supervisor.

## Checking the whole chain without Lichess

    .venv\Scripts\python.exe tests\integration.py

Runs dashboard, supervisor, lichess-bot and Mars against a local imitation of the Lichess API.
