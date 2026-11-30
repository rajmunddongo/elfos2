# elfos2: Sleigh & Seek bot

Team DROP-TABLE's bot for the hackathon's second mission. One Python file plays both
sides: the Elves, who deliver gifts, and the Goblins, who catch them.

## Upload

```
python tools/make_zip.py
```

writes `dist/sleigh-and-seek-bot.zip` with `bot.py` at its root. On the team page choose
language **python** and entry file **bot.py**. The bot needs Python 3.10 or newer and
nothing else.

## What is here

| Path | What it is |
|---|---|
| `bot/bot.py` | The whole bot. This is the only file that is uploaded. |
| `sim/` | A local simulator: map generator, the rules, a match runner, baseline bots. |
| `sim/replay.py` | Imports official replay maps and reconstructs protocol observations. |
| `tools/bench.py` | Plays games between two bots over many maps. |
| `tools/bench_replays.py` | Compares bots locally on identical map shapes from official exports. |
| `tools/bench_official.py` | Compares bots with the official player kit's engine, maps and subprocess deadlines. |
| `tools/tune.py` | Compares settings of the bot, one role at a time. |
| `tools/analyze_games.py` | Reports results, unfinished gifts, waits and cycles from downloaded replays. |
| `tools/make_zip.py` | Builds the upload. |
| `tests/` | `python -m unittest discover -s tests` (about 40 s). |
| `docs/rules-notes.md` | The rules as the simulator implements them, and where it may differ from the site. |
| `docs/results.md` | Measured results and what tuning showed. |
| `docs/game-review.md` | Findings from the PDFs and 72 official game logs, fixes and validation. |
| `docs/game-review-v3.md` | Version-3 official results and the experiments behind the next changes. |
| `docs/game-review-v4.md` | Version-4 regression, direction-bias correction and dashboard discrepancy. |
| `docs/official-kit-results.md` | Version-5 results, official engine parity and tested endgame improvement. |
| `docs/implementation-results.md` | Current implementation, regression checks, timings and comparisons. |
| `docs/decisions.md` | Every call made while building, and what it costs if it was wrong. |
| `docs/superpowers/` | The design and the implementation plan. |

The simulator was written from the rules pages and has now been corrected
against the official player kit. Use `tools/bench_official.py` with the kit
for strength and deadline checks on the site's actual maps and engine.

## Try it

```
python -m sim.play mine greedy --seeds 0-11          # our elves against chasing goblins
python -m sim.play greedy mine --seeds 0-11          # nearest-gift elves against our goblins
python -m sim.play mine mine --proc --nodes 1500     # over the real protocol, with timings
python tools/bench.py mine greedy --seeds 0-23       # full games, both halves
python tools/tune.py mine mine:LAMBDA=0.8 --seeds 0-11   # try a setting
python tools/analyze_games.py /path/to/sleigh-and-seek-games
python tools/bench_replays.py /path/to/sleigh-and-seek-games old_bot.py mine --role both
python3 -B tools/bench_official.py old_bot.py bot/bot.py --kit /path/to/sleigh-and-seek-player-kit --seeds random:12 --output logs/official.json
```

Bot names: `mine` (`bot/bot.py`), `greedy`, `starter`, `random`, or a path to any `.py` bot.

## How the bot plays

Both sides start from the same table: the walking time between every pair of houses,
worked out once during the draft. With it, "can a goblin be at this house before my elf?"
is a lookup.

**Elves**
- Several elves each get a compact area. Within an elf, the gifts that are hardest to
  deliver are carried first, because a catch always takes the first gift.
- Each elf starts where it can deliver the most gifts before any goblin can interfere.
- Every tick it weighs short routes: gifts delivered, minus the goblins that could be
  waiting, minus the risk of the way back out. It accounts for head-on catches and
  for goblins reaching the end of a long road before the elf.
- Recovery tracks standing, repeated arrival cycles, and distance progress, including
  time on roads. A long useful journey can continue without triggering recovery.
- Short escape routes account for arrival times and goblin destroy timers, retain
  their destination through the planned moves, and rejoin closer to that destination.
  Normal routing uses them for committed head-on threats; recovery can use them to
  escape unsafe roads. Extra travel is bounded until a gift is delivered or caught.
- With two to six gifts left, it can repair a route that would miss the night
  deadline by choosing a feasible complete tour, valued with the same catch model.
- It places no slow tiles.

**Goblins**
- Starts are spread so no house is far from every goblin. Roadblocks go on busy roads
  with a long way round.
- A goblin next to an elf steps onto it. An elf committed to a long road is met where it
  arrives; when waiting would exceed the dwell limit, the goblin walks toward it on
  that road to catch it head on.
- Goblins close to an elf take away its next steps. The others take the step that leaves
  the elf the fewest houses it can reach first, which spreads them around it instead of
  lining them up behind it.
- Coverage uses unweighted destination estimates. Experimental direction weighting
  is disabled after it regressed against all three official opponents on spatial maps.

**Safety**
- Any error in a decision falls back to the starter kit's answer for that message.
- A move that runs long finishes with a cheap step. Stale observations are answered
  without thinking, so one slow tick cannot cascade.

## Settings

The constants at the top of each section of `bot/bot.py` are the knobs. `docs/results.md`
says which ones mattered. Open ideas include slow-tile placement and route planning
against free goblins whose future moves are uncertain.
