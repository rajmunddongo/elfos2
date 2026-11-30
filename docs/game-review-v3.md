# Version 3: official results and next improvements

The second export folder contains 100 halves: 72 for DROP-TABLE@3 and 28 older
DROP-TABLE@2 halves. This review compares the 72 new halves with the original
72 version-2 halves, pairing by opponent, map topology, coordinates, gift
destinations and configuration. All 36 games match. Percentages below average
maps equally, following the competition rules.

## Actual improvement

| Measure | Version 2 | Version 3 | Change |
|---|---|---|---|
| Games won | 34/36 | 35/36 | +1 win |
| Our elf delivery | 75.04% | 76.12% | +1.08 percentage points |
| Opposing elf delivery | 45.65% | 44.60% | −1.05 percentage points |
| Mean game margin | +29.39% | +31.52% | +2.13 percentage points |
| Gifts still carried at timeouts | 79 | 0 | All unfinished halves resolved |

| Opponent | Version-2 wins | Version-3 wins | Old margin | New margin |
|---|---|---|---|---|
| heuristic | 12/12 | 12/12 | +35.92% | +36.69% |
| reference | 12/12 | 12/12 | +42.44% | +46.28% |
| smart | 10/12 | 11/12 | +9.82% | +11.58% |

There are no forfeits. The worst former stall, g006197, improves from 58 to 78
delivered gifts in g013189; 28 were previously left carried, and zero remain
now. All seven unfinished elf halves now finish. The longest recorded cycle
shrinks from 1,679 ticks to 74. These are results on the same practice maps,
not a general estimate for unseen tournament maps. The exports do not include
response latency.

## Best tested next change: use heading on spatial maps

The immediate goblin fixes are working: the new logs contain 1,021 loaded-elf
same-node/1-tick-road catch opportunities with no missed decisions. The old
early-endpoint abandonment pattern falls from 194 observations to zero.

The remaining coverage policy distributes goblins without a directional prior.
For smart elves on spatial maps, 97.17% of 389 departures followed a shortest
continuation toward the next delivered gift beyond the current road endpoint;
only 26.70% of arbitrary nodes fit that direction. This measurement is
conditional on a later delivery and does not reveal destinations during play.

A temporary prototype uses only public movement. For an observed road a→b of
weight w, it gives a house v twice the prior weight when
DE[a][v] == w + DE[b][v]. It preserves total coverage weight, expires stale
direction information, and clears it after deliveries. Applying the bias only
to spatial-like graphs avoids grid regressions seen in the first experiment.
The protocol omits map kind; the prototype identifies these graphs by more
than three distinct road weights.

Lower opposing delivery is better in these controlled local comparisons:

| Spatial map set / elf opponent | Current goblins | Heading prototype |
|---|---|---|
| Imported replay maps / greedy | 44.19% | 43.85% |
| Imported replay maps / our elves | 69.53% | 66.76% |
| Held-out generated maps / greedy | 45.6% | 44.5% |
| Held-out generated maps / our elves | 61.2% | 59.9% |

Across all 24 held-out generated maps, delivery fell from 40.7% to 40.4%
against greedy elves and from 57.6% to 57.1% against ours. The prototype's
subprocess timing check on 1,500-node maps had no late moves, a worst goblin
move around 5 ms, and drafts below 1.5 seconds.

Recommended implementation: add this conservative direction prior to
_watch/_cover, reset its state on init, and guard history updates across
skipped observations. Update an inferred node-to-node heading only when the
observations are consecutive and the edge exists; a current transit supplies
its origin directly. Add regressions for direction changes, deliveries,
stale headings and skipped ticks. This is the strongest tested candidate,
but there are no official games for the prototype yet.

## Recovery should recognize useful movement

The only new loss is g013168/g013171, 33–34, on a walled map with one elf.
The corresponding old game won 38–27. Old and new elf logs have the same
graph, roadblocks, loadout, starts and every frame through tick 281. At that
tick recovery fires because carrying has not changed for 30 ticks, although
the elf has been moving. It changes 598→599 into 598→597 and commits to
destination 740. This is the first divergent decision.

A temporary recovery gate tracks stationary time and repeated arrival
cycles, retaining the existing time and endgame guards. On the 12 heuristic
replay map shapes, delivery changes from 59.78% to 60.36% against current
goblins, but from 78.83% to 78.56% against greedy goblins. This is mixed
evidence; it needs broader checks. The implementation should measure
distance progress toward a persistent destination and distinguish it from
stationary waiting, reversals and repeated cycles. Preserve the recovery
that resolved the 79 stranded gifts.

## Safer routes need planning beyond one step

The current normal movement rejects every longer-than-shortest step when a
route has positive value. Recovery also permits only shortest steps. On the
12 new smart-opponent elf halves, 287 decisions have a legal detour with
lower predicted catch risk and a better score under the bot's own formula.
For 84 moves, the alternative avoids the next tick's recorded catch against
the same goblin actions; those original moves lose 90 gifts. These counts
are opportunities, not extra deliveries.

For example, at g013168 tick 147, 29→30 loses a gift; legal 29→1 avoids that
tick's catch and adds two route ticks. At g013187 tick 377, recovery chooses
125→103, a 16-tick road, and loses gifts at ticks 383 and 393. Legal 125→126
takes one tick, adds two route ticks, and has zero predicted catches.

However, a simple bounded-detour patch regressed: on the 12 heuristic replay
map shapes, delivery against current goblins fell from 59.78% to 47.71%,
losing 177 more gifts and increasing mean duration from 424 to 529 ticks.
Against greedy goblins it was essentially flat overall, with worse walled
maps. The next route experiment should retain a destination and plan a short
sequence of moves with arrival times, catch risk and cycle prevention.
Relaxing the shortest-path guard alone is unsuitable.

## Draft ideas are lower priority after full-game tests

Evaluating every legal elf start instead of only the top 12 improves the
modeled nearest-safe opening tours from 625 to 669 deliveries across 36
halves. Better openings exist for 36 of 90 elves. The exhaustive tour
evaluation takes roughly 11–21 ms on sampled large replay maps once
distances are ready. These are modeled safe tours, not new final scores.

The full-game experiments did not realize that gain. Searching all starts
alone changed delivery from 78.83% to 78.42% against greedy goblins and
from 59.78% to 58.66% against ours. Following the selected safe opening tour
also regressed, to 75.90% and 57.66%. Thus opening-tour count alone is a
poor proxy for the rest of the night; a better objective should include the
remaining gifts and escape position.

Goblin starts on nodes whose every exit is slow deserve a separate test:
g013192 starts 7 of 15 goblins on such nodes. Relocating them to nearby
fast-exit nodes may improve response time but can weaken map coverage.
No score gain has been established for this idea.

Gift ordering already helps: against smart on grid-shaped maps, normal-entry
destinations deliver at 80.5%, while destinations with only slow entries
deliver at 23.2%. Sacrificing difficult gifts first protects easy deliveries.
All goblin halves use the full roadblock budget. New slow-tile placement is
speculative because it slows both sides and the goblins see it before starts.

## Artifacts and validation limits

Production bot code was not changed during this study. Temporary prototypes
and analysis are under /private/tmp/elfos2-review-2, with the detailed elf
path audit under /private/tmp/elfos2-review2. Candidate comparisons use the
local simulator and local greedy/current bots on identical map shapes. They
do not recreate the built-in smart bot's private strategy or exact collision
ordering. The official version comparison is reproducible with
tools/analyze_games.py and --team DROP-TABLE@3; --team is needed because
the second folder also includes older games.
