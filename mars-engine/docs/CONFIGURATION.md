# Configuration

Everything is in `config\mars.yml` (the lichess-bot format). Restart the bot after editing.

| Setting | Key | Default |
|---|---|---|
| CPU threads per game | `engine.uci_options.Threads` | 4 |
| Hash (MB) per game | `engine.uci_options.Hash` | 256 |
| Simultaneous games | `challenge.concurrency` | 1 |
| Pondering | `engine.ponder` | false |
| Network-delay reserve (ms) | `move_overhead` | 1000 |
| Accepted speeds | `challenge.time_controls` | blitz, rapid |
| Casual / rated | `challenge.modes` | both |
| Accept bots | `challenge.accept_bot` | true |
| Automatic matchmaking | `matchmaking.allow_matchmaking` | false |
| Dashboard port | `dashboard.port` | 8777 |

Keep `Threads x concurrency` at or below 12 (the 7900X's physical cores). With pondering on, the
engine also uses its threads during the opponent's turn.

## Matchmaking against bots

Set `matchmaking.allow_matchmaking: true`. After `challenge_timeout` idle minutes Mars challenges
an online bot using a random time from `challenge_initial_time` (seconds) plus
`challenge_increment`. Set `challenge_mode: casual` while testing. Lichess limits how many games a
bot may play against other bots per day; the client waits when it hits that limit.

## Staying self-contained

Opening books, cloud evaluation, the opening explorer and tablebases are all disabled, and so are
resigning and draw offers. Mars plays every move with its own search and network.

## Time use

The first move of each game takes a fixed 10 seconds (lichess-bot behaviour; it is not charged
to the clock). After that the engine manages its own time from the real clock values.
