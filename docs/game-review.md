# Review against the PDFs and official game logs

Reviewed on 2026-11-30 using `botprotocol.pdf`, `first.pdf`, `rules.pdf`,
`sandboxx.pdf`, and all 72 JSON exports in `sleigh-and-seek-games`.

## Recorded results before these changes

The exports contain 36 paired games for DROP-TABLE@2. Each map counts equally,
as required by the practice ranking rules.

| Opponent | Wins / draws / losses | Margin | Our elves deliver | Opposing elves deliver |
|---|---|---|---|---|
| heuristic | 12 / 0 / 0 | +0.359 | 78.0% | 42.0% |
| reference | 12 / 0 / 0 | +0.424 | 81.5% | 39.1% |
| smart | 10 / 0 / 2 | +0.098 | 65.6% | 55.8% |

There were no forfeits. Seven elf halves reached the time limit with 79 gifts
still carried. Replay frames have no response latency, so a stay alone cannot
establish a timeout.

## Fixes supported by the logs

- **Endless waiting:** in `g006197`, two elves stayed on nodes 283 and 664 for
  1,477 and 1,501 ticks, leaving 28 gifts carried. In `g006135`, an elf stayed
  on node 17 for 1,475 ticks with 14 gifts; every exit took 16 ticks. Recovery
  now measures time since the observed carrying list changed, including transit
  and skipped ticks. After enough time, it keeps one destination and follows a
  shortest route there. Deliveries or catches reset recovery.
- **Repeating routes:** `g006151` repeats a six-node cycle for 1,679 ticks with
  a gift still carried. Keeping a recovery destination also prevents target
  reversals. The cheap time-budget fallback keeps this destination too.
- **Missed road catches:** 194 recorded free-goblin decisions at an early
  interception endpoint left along another road. For example, at tick 20 of
  `g006104`, a goblin at 40 moved to 41 while a loaded elf was walking 39→40.
  It now waits using its actual remaining dwell allowance, or walks toward the
  elf on that road for a head-on catch.
- **Incorrect empty-elf inference:** a timer that expired during skipped
  observations no longer counts as evidence that an attempted catch took nothing.
- **Simulator agreement:** a node catch cancels the goblin's departure and
  destroys at the catching node. Catches reset dwell. Simultaneous catches use
  a fixed seeded shuffle rather than index order.

Frozen-observation checks at tick 1,000 of `g006197` change the old replies
`[null, null]` to `[300, 538]`. At tick 20 of `g006104`, goblin 1 changes its
move from 41 to 39. At tick 3,104 of `g006151`, recovery leaves the recorded
cycle toward its committed gift. These checks validate decisions, not new
official game scores.

## Local comparisons after the fixes

Against the previous bot, using the corrected local simulator and identical
maps for each candidate:

| Map set | Opposing goblins | Old elf delivery | New elf delivery |
|---|---|---|---|
| 24 generated maps, seeds 0–23, 400 nodes | greedy | 76.6% | 77.5% |
| Same generated maps | previous bot | 57.0% | 57.1% |
| 12 actual replay maps, effective road weights | greedy | 78.56% | 78.83% |
| Same replay maps | previous bot | 56.85% | 57.72% |

A 12-map goblin comparison was mixed: greedy elf delivery fell from 37.8% to
37.4%, while previous-bot elf delivery rose from 57.3% to 58.3%. The road fix
addresses specific missed catches; these samples do not establish a general
goblin strength gain. The built-in opponents' code is unavailable.

All 164 tests passed, including protocol, behavioral regressions, replay
conversion and subprocess timing on 1,500-node maps. In the final timing run,
the worst move was about 10 ms and the longest draft step about 1.51 s, with
no late moves. These are measurements on this machine; site limits remain
100 ms per move and 5 s per draft step.

`tools/analyze_games.py` reproduces the recorded-results analysis.
`sim/replay.py` reconstructs protocol observations and imports real map shapes.
Exported graphs already contain effective slow-tile weights; the tile list,
original seed and exact seeded collision order are unavailable, so imported
maps support controlled local comparisons rather than exact official replays.
An independent one-step simulator audit covered 43,673 transitions across all
72 exports: gift-status counts and elf positions matched throughout; three
goblin-position differences remained under the unavailable collision ordering.
