# Implemented improvements and verification

Historical verification for `a9be948` follows. Its official version-4 results
and the subsequent direction-bias correction are in [game-review-v4.md](game-review-v4.md).
The latest verification using the actual player kit is in
[official-kit-results.md](official-kit-results.md).

Baseline: committed version 3, `9d3b2ba`. Candidate: the working tree bot after
spatial heading coverage, movement-aware recovery and short escape planning.
These are local comparisons on identical maps; no official practice games have
been played for this candidate. Every percentage averages maps equally.

## What changed

- Spatial goblin coverage gives a normalized 2× prior to destinations along
  the elf's observed shortest continuation. Static graphs with more than
  three distinct weights identify spatial maps. Current transit can update
  the heading across gaps; inferred node moves need consecutive observations
  and a real edge. Deliveries, reversals and stale headings clear the prior.
- Elf recovery observes standing time, repeated arrivals and decreasing
  distance to the selected destination. Transit advances this distance too.
  A 120-step wandering limit and the endgame guard prevent indefinite travel
  without a delivery. Carry changes and map changes reset the state.
- The elf can retain a short, cycle-free escape prefix of up to four edges.
  The search compares the entire prefix's catch risk, arrival time and extra
  travel with the direct step, and must rejoin closer to the same house.
  At most two map steps of extra travel are allowed per unchanged carrying
  list. Cached steps remain available to the cheap time-budget fallback.
  A fixed expansion cap and a deadline bound search time.
- Normal routing only detours around goblins already committed to the
  opposite road. Recovery can also search around unsafe roads. Broader
  speculative detours failed the local comparison and remain disabled.
- Timer prediction distinguishes stationary destruction from free transit.
  A timer-one goblin is busy this tick; a free goblin with one road tick left
  can arrive and catch the departing elf this tick. Arrival rollouts make
  the same distinction and keep caught goblins busy until destruction ends.

The existing draft/loadout strategy remains in place because the earlier
expanded-start and forced-opening-tour experiments regressed in full games.

## Replay-map comparisons

Elf maps are the 12 version-3 exports against heuristic in which our team
played elf. Goblin maps are the 12 exports against smart in which our team
played goblin. Effective weights differ between these source roles because
their elf slow-tile choices differ. Each baseline and candidate sees exactly
the same source map and runs a fresh local draft. The opponents here are
local greedy and committed-version-3 bots, not the site's built-in bots.

| Role / local opponent | Baseline delivery | Candidate delivery | Role improvement |
|---|---|---|---|
| Elf / greedy goblins | 78.83% | 79.40% | +0.57 pp |
| Elf / version-3 goblins | 59.78% | 59.81% | +0.03 pp |
| Goblin / greedy elves | 40.08% | 39.97% | +0.11 pp |
| Goblin / version-3 elves | 58.31% | 57.39% | +0.92 pp |

Lower opposing delivery is better for goblins. The candidate has no forfeits,
invalid draft choices or unresolved gifts in these comparisons.

Disabling the escape planner yields 78.76% elf delivery against greedy and
60.44% against version-3 goblins. Thus the planner improves the greedy
column but gives back some recovery gains against coordinated goblins; the
combined elf gains are small. A broader intermediate planner regressed by
about 1.8 pp against coordinated goblins, which motivated the conservative
activation rule. This is not evidence of a large general strength increase.

## Held-out generated maps

Seeds 12–35, 400 nodes, all three map kinds and one to four elves. Baseline
and candidate each play the same maps against local greedy and version-3
opponents. Values below are rounded to the benchmark's printed precision.

| Role / opponent | Baseline delivery | Candidate delivery |
|---|---|---|
| Elf / greedy goblins | 76.8% | 77.3% |
| Elf / version-3 goblins | 57.6% | 57.7% |
| Goblin / greedy elves | 40.7% | 40.4% |
| Goblin / version-3 elves | 57.6% | 57.1% |

On spatial maps, elf delivery against greedy rises 86.8%→88.7%, and
opposing version-3 elf delivery falls 61.2%→59.9%. Results vary by map kind:
the elf's walled-map greedy column falls 70.6%→70.3%.

## Behavioral and protocol checks

All 203 tests pass, covering graph distances, protocol faults, draft legality,
engine rules, heading history, recovery, cached routes, timer/transit
boundaries, replay imports, benchmark selection and packaging.

Specific regressions include a retained two-step side route that preserves
two carried gifts when a goblin commits to the direct long road; keeping
that route with zero remaining thinking budget; rejecting expired/illegal
cached steps; preventing repeated detour spending; and distinguishing a
timer-one busy goblin from a free goblin finishing its transit.

Frozen official observations preserve the useful move 598→599 at tick 281
of g013168, while the old stranded positions in g006135 and g006197 still
produce movement. These are decision checks, not new official scores.

Three complete subprocess halves on large maps had no forfeits or late
moves:

| Seed / kind | Nodes | Ticks played | Worst elf move | Worst goblin move |
|---|---|---|---|---|
| 3 / grid | 1,482 | 272 | 4 ms | 3 ms |
| 7 / walls | 1,503 | 321 | 4 ms | 3 ms |
| 11 / spatial | 1,500 | 1,465 | 4 ms | 4 ms |

The suite's parallel timing run had a worst move of about 16 ms and a
longest draft step of about 1.49 s. Site limits are 100 ms and 5 s. The bot
remains a standard-library-only Python file with Python 3.10-compatible
syntax. The upload ZIP is verified against the current source.

## Reproduce

Save the committed baseline outside the repository before comparing:

```sh
git show 9d3b2ba:bot/bot.py > /tmp/sleigh-v3.py
python3 -m unittest discover -s tests
python3 tools/bench_replays.py /path/to/sleigh-and-seek-games-2 /tmp/sleigh-v3.py mine --role elf --source-role elf --source-opponent heuristic --opponents greedy baseline --json
python3 tools/bench_replays.py /path/to/sleigh-and-seek-games-2 /tmp/sleigh-v3.py mine --role goblin --source-role goblin --source-opponent smart --opponents greedy baseline --json
python3 tools/tune.py /tmp/sleigh-v3.py mine --seeds 12-35 --nodes 400 --jobs 2
python3 -m sim.play mine mine --proc --seeds 3,7,11 --nodes 1500
python3 tools/make_zip.py
```
