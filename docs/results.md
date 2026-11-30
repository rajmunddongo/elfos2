# Results on the local simulator

The current implementation and its comparisons are in
[implementation-results.md](implementation-results.md).
The latest comparisons use the official player kit and are in
[official-kit-results.md](official-kit-results.md).

The later review against the PDFs and 72 official game logs, including current
comparisons, is in [game-review.md](game-review.md). The measurements below
describe the original version before those fixes.

All numbers are from `sim/`, a re-implementation of the rules. They are not results on the
site. The opponents here are local baselines, not the site's built-in bots.

Measured on 2026-11-30 at commit "tune: cornering rule, whole-map coverage, constants from
self-play" plus the per-move time guard. Maps: seeds 0-23, two of each kind and number of
elves, sizes drawn 400-1500 nodes.

## Games (`python tools/bench.py mine <opponent> --seeds ...`)

| Opponent | Maps | Won | Lost | Margin |
|---|---|---|---|---|
| greedy (elves walk to the nearest gift, goblins chase the nearest elf) | 24 | 24 | 0 | +0.400 |
| starter (the official starter kit) | 12 | 12 | 0 | +0.927 |
| random | 12 | 12 | 0 | +0.933 |

Margin is gifts delivered as elf minus the opponent's, as a share of the map's gifts,
averaged over maps.

## By role (`python tools/tune.py mine --seeds 0-23`)

Share of gifts delivered, every map counting the same.

| | All | Grid | Walls | Spatial |
|---|---|---|---|---|
| Our elves against chasing goblins | 74.7% | 73.2% | 70.0% | 81.0% |
| Our elves against our own goblins | 54.5% | 54.6% | 46.4% | 62.5% |
| Nearest-gift elves against our goblins (lower is better) | 34.7% | 34.5% | 31.8% | 37.9% |

For comparison, the first working version (before tuning) on seeds 0-23: 73.5%, 55.1%, 35.3%.
Tuning was done on seeds 0-11 only, where the gains looked larger (elves 75.7% to 78.2%
against chasing goblins). On all 24 maps the gain is about one point, so most of that was
fitting to 12 maps.

## Timing over the real protocol

`tests/test_timing.py` and `python -m sim.play mine mine --proc --seeds 3,7,11 --nodes 1500`:
1500 nodes, 4 elves, up to 31 goblins, both sides as subprocesses on a 2-core machine.

| | Worst |
|---|---|
| One move, elf side | 16 ms |
| One move, goblin side | 39 ms |
| Late moves in three full halves | 0 |
| A draft step | 3.6 s (goblin setup on the largest spatial map; capped by a 3.5 s budget) |

The limits are 100 ms per move and 5 s per draft step. A move that runs past 55 ms falls
back to a cheap step for the remaining units.

## What the sweeps showed (seeds 0-11)

- Goblins: weighing the whole map instead of the 160 nodes nearest the elf, with a flatter
  falloff (`COVER_POWER` 1.0 to 0.5), cut the nearest-gift elf from 38.0% to 34.3%. The
  cornering rule took another two points off our own elf. `KAPPA`, `SAME_NODE`,
  `BALANCE_STEPS` and `STAY_ODDS` were already at their best value of those tried.
- Elves: a larger detour allowance (`DETOUR_STEPS` 3 to 6), a longer horizon (`HALF_LIFE`
  10 to 14) and less weight on the way out (`EXIT_WEIGHT` 0.6 to 0.3) each helped on both
  columns. The catch cost `LAMBDA` was flat between 0.4 and 0.8 and worse above.
- Pricing catches of gifts for snowed-in houses lower (`HARD_VALUE`) made no measurable
  difference between 0.35 and 1.0.

## Not tried

- Any slow-tile placement (the bot places none).
- Reading the elf's heading to guess its destination.
- The site's built-in bots: their code is not available, so nothing here is tuned to them.
