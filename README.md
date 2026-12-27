# Mars Engine

A UCI chess engine with its own neural network, and the Lichess bot that runs it. This repository
also holds Kestrel V4, the original engine whose code Mars grew out of. The Mars 0.3 network was
trained from scratch.

| Engine | Where | Ready to run |
|---|---|---|
| Mars 0.3 | [mars-engine/](mars-engine/) | `mars-engine/bin/Mars-0.3.exe` with `mars-0.3.ksn4` |
| Kestrel V4 | [source/](source/) and this folder | `Kestrel-V4.exe` (Windows) or `kestrel-v4` (Linux) with `kestrel-v4.ksn4` |

Keep each executable in the same folder as its network file, then add it to any UCI chess GUI.

- [Mars setup, bot and dashboard](mars-engine/README.md)
- [All models, including older and experimental ones](mars-engine/docs/MODELS.md)
- [Progress log and test results](mars-engine/PROGRESS.md)
- Kestrel V4 match results: `match-nodes.*` and `match-time.*`

The source in `mars-engine/source` is Mars 0.3.1 (adds pondering, not yet live). The 0.3 versions
of the files it changed are in `mars-engine/source/backup-0.3`.

Both engines use [chess-library](https://github.com/Disservin/chess-library) by Disservin (MIT).
The bot uses [lichess-bot](https://github.com/lichess-bot-devs/lichess-bot), which the setup script
downloads separately.
