# Version 4: official regression and conservative correction

Reviewed on 2026-11-30 from `sleigh-and-seek-games-3`. The folder contains
100 halves: 72 for DROP-TABLE@4 and 28 older version-3 halves. The 72 current
halves pair into 36 complete games against heuristic, reference and smart.
All match version-3 games in `sleigh-and-seek-games-2` by map and opponent.
These games use only 12 distinct map topologies, including four spatial maps.

## Dashboard discrepancy

The user reports this dashboard row:

| Version | Points | Margin | Wins | Draws | Losses |
|---|---:|---:|---:|---:|---:|
| DROP-TABLE@4 | 91.7% | +22.73% | 90% | 3% | 7% |

The supplied exports instead yield 35 wins, no draws and one loss in
36 games: 97.22% points, +31.40% mean margin and 2.78% losses. They cannot
reproduce that dashboard row. The reason is unknown: the dashboard's underlying
game set or aggregation is not present in these files. The conclusions below
apply to the exported games and do not explain the entire reported 7% loss rate.

## Matched official results

Percentages average maps equally, following the rules. Opposing elf delivery
measures our goblin performance; lower is better.

| Measure | Version 3 | Version 4 | Change |
|---|---:|---:|---:|
| Wins / draws / losses | 35 / 0 / 1 | 35 / 0 / 1 | Same count, different loss |
| Our elf delivery | 76.12% | 76.88% | +0.76 percentage points |
| Opposing elf delivery | 44.60% | 45.48% | +0.88 pp, worse |
| Mean game margin | +31.52% | +31.40% | -0.12 pp |
| Our delivered gifts, pooled | 3,710 / 4,758 | 3,742 / 4,758 | +32 gifts |
| Opposing delivered gifts, pooled | 2,196 / 4,758 | 2,217 / 4,758 | +21 gifts |

There are no forfeits or gifts left carried at the end. Our elf halves improve
in nine cases, regress in two and remain unchanged in 25. All 24 grid/walled
goblin halves retain the same delivered scores. Among 12 spatial goblin halves,
eight regress, three improve and one remains unchanged.

| Spatial opposing elf delivery | Version 3 | Version 4 |
|---|---:|---:|
| heuristic | 44.27% | 46.74% |
| reference | 39.50% | 43.21% |
| smart | 60.31% | 62.03% |
| All opponents | 48.02% | 50.66% |

The old walled-map loss improves from 33-34 in g013168/g013171 to 38-34 in
g019587/g019588. The new spatial loss is g019607/g019608, 31-33. Its previous
game won 31-25 in g013185/g013186: our elf score stays at 31, while smart
delivers eight additional gifts against our goblins.

## Cause: direction does not reliably predict the next destination

Version 4 doubles the coverage weight of houses along the observed elf
direction on spatial maps. This is the sole change to the goblin decision
policy. Setting `HEADING_FORWARD = 1.0` in the current implementation reproduces
all 26,712 actionable goblin decisions across the 12 version-3 spatial halves,
with zero mismatches. This check uses the full recorded observation history,
effective maps, recorded roadblocks and completed distance tables.

In the new loss, the first changed action is at tick 1. Goblin 12 at 698
previously stayed; the direction prior sends it to 818 on a four-tick road.
The elf is walking 669 to 717, delivers at 717 at tick 2, and turns toward 189.
Clearing the heading after delivery cannot undo the goblin's road commitment.
This identifies the first divergence; it does not attribute all eight
additional deliveries to that one action.

The earlier direction statistic measured travel toward the current gift.
Coverage also weighs houses beyond the road endpoint, which may already be
that gift's destination. In the new spatial logs, direction aligns with the
next delivered destination beyond the endpoint at these rates:

| Opponent | Endpoint is a delivery | Endpoint is not a delivery |
|---|---:|---:|
| heuristic | 40.61% (119/293) | 68.69% (147/214) |
| reference | 38.06% (94/247) | 99.25% (527/531) |
| smart | 48.60% (173/356) | 96.71% (411/425) |

These are retrospective, delivery-conditional measurements. Goblins cannot
know the endpoint's destination status beforehand. They demonstrate why the
earlier high alignment rate did not justify the broad direction prior.

## Implemented correction and validation

`HEADING_FORWARD` now defaults to 1.0, restoring unweighted coverage. The
experimental direction code remains available for controlled comparisons.
The elf recovery, escape planning and timer corrections are retained because
their matched official results improve overall.

- All 203 tests pass, including the disabled production prior and optional
  direction weighting, protocol checks and subprocess timing.
- The corrected bot stays at 698 in the frozen g019608 tick-1 observation.
- The equivalent direction-disabled policy matched all 26,712 actionable
  version-3 spatial goblin decisions before the default was changed.
- Suite timing peaks: elf about 4 ms, goblin about 8 ms; longest draft
  about 1.35 seconds. Site limits remain 100 ms and 5 seconds.
- Python 3.10 syntax passes. `dist/sleigh-and-seek-bot.zip` contains only
  `bot.py` and matches the corrected source.

Combining the recorded version-4 elf halves with the recorded version-3
goblin halves retrospectively yields 36 wins and +32.28% mean margin. This
is an arithmetic projection from independent recorded halves, not a new
official result or a promise about the dashboard. The corrected bot still
needs official games.

## Next improvement priorities

1. Use matched official results as the release check for strategy changes.
   Local greedy and self-play gains did not transfer to the site's built-ins.
   Local comparisons also use fresh drafts and cannot reproduce their private
   reactions. Add reactive opponents and held-out maps at official sizes
   before adopting another coverage prior.
2. If direction is revisited, model the possibility of a delivery and turn at
   the current endpoint before committing a goblin to a long road. Neither
   weaker weighting nor exemptions for single-elf maps have established gains.
3. Obtain the games underlying the reported dashboard row before attributing
   its additional losses or draw to a particular behavior.

A separate engine audit replayed 37,574 version-4 transitions from official
pre-states with recorded actions. Every next score and elf position matched.
Twenty-three transitions differed in other fields, mainly unavailable catch
ordering. One shared-start/shared-arrival catch leaves the goblin at 16 on the
site but at 46 locally (g019587 tick 361); older logs also contain this case.
Another shared-start case catches at the starting node, so simply preferring
arrival would contradict existing evidence. This simulator ambiguity needs
the official player kit or broader evidence; it does not explain the spatial
regression. The simulator was not changed in this correction.

## Reproduce the official summaries

```sh
python3 tools/analyze_games.py /Users/I771824/Downloads/sleigh-and-seek-games-2 --team DROP-TABLE@3
python3 tools/analyze_games.py /Users/I771824/Downloads/sleigh-and-seek-games-3 --team DROP-TABLE@4
python3 -m unittest discover -s tests
python3 tools/make_zip.py
```

Detailed temporary audits are under `/private/tmp/elfos2-review-3`: matched
records in `comparison.json`, goblin evidence in `goblin/findings.md` and
`goblin/noheading-reproduction.json`, and engine evidence in
`validation/findings.md`, `validation/audit.py` and `validation/results.json`.
