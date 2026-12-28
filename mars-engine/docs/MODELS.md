# Models

Every network is in the KSN4 format. The files below are in `bin/`. Any of them runs in Mars 0.4.1:

    bin\Mars-0.4.1.exe bin\mars-0.2.ksn4

| Network | What it is | Same file as |
|---|---|---|
| `mars-0.4.ksn4` | Current network, trained from scratch, wider than the others (1536 against 1024) | |
| `mars-0.3.ksn4` | Previous release, trained from scratch | `mars-c195.ksn4` |
| `mars-0.2.ksn4` | Older release, fine-tuned from 0.1 on Stockfish 18 scores | `mars-0.2-finetune.ksn4`, `mars-sf0.5.ksn4` |
| `mars-0.1.ksn4` | First release: the Kestrel V4 network, renamed | `kestrel-v4.ksn4` in the repository root |
| `mars-sf0.25.ksn4` | Fine-tuning experiment, a sibling of 0.2 | |
| `mars-exp-0.4.ksn4` | Early fine-tuning experiment, once called 0.4. Unrelated to the released 0.4 | |
| `mars-exp-0.3.ksn4` | Early fine-tuning experiment, once called 0.3. Unrelated to the released 0.3 | |
| `mars-exp-games-only.ksn4` | Earliest fine-tuning experiment, once called 0.2. Unrelated to the released 0.2 | |

`training/data/colab-195/quantised.bin` is the raw training export for Mars 0.3, before it was
converted to KSN4. The engine cannot load it directly.
