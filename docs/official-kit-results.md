# Improvements using the official player kit

Reviewed on 2026-11-30 using `sleigh-and-seek-player-kit` and the newest
exports in `sleigh-and-seek-games-4`. Baseline is `2e4d7fd`, uploaded as
DROP-TABLE@5. The candidate adds bounded endgame tour planning.

## Latest official practice results

The folder contains 72 version-5 halves and 28 older version-4 halves.
Version 5 wins all 36 paired games: 12/12 against each built-in opponent.
There are no draws, forfeits or gifts left carried at the end. These games
still comprise only 12 distinct practice maps.

| Measure | Version 4 | Version 5 |
|---|---:|---:|
| Games won | 35/36 | 36/36 |
| Our elf delivery | 76.88% | 76.88% |
| Opposing elf delivery | 45.48% | 44.60% |
| Mean margin | +31.40% | +32.28% |

Elf delivered scores exactly match version 4; goblin scores exactly match
version 3. The direction rollback now has official evidence: 21 opposing
deliveries prevented and +0.879 percentage points of mean margin. The new
tour candidate has no official practice games yet.

## Official runner and simulator corrections

`tools/bench_official.py` imports the supplied kit without changing its files.
It uses the kit's generator, engine, draft, protocol runner and deadlines.
It records resolved seeds, bot and engine source hashes, equal-map score
averages, faults, forfeits, remaining gifts, timings and optional viewer logs.

Subprocess mode enforces the site's 100 ms move and 5 s startup/draft limits.
`--in-process --jobs 2` is faster strength screening with JSON message
conversion but no enforced timeout; its timing is not a site-deadline test.
`sim/greedy_bot.py` supplies the existing local chasing/nearest-gift opponent
over the same protocol. The kit includes random, but does not include the
site's private heuristic, reference or smart policies.

The official source also resolves the simulator's former ambiguities:

- Node catches pin the goblin at the minimum shared node.
- All node catches precede all road catches; opposite one-tick swaps belong
  to the road phase.
- Catch order uses its own exact seeded shuffle, independent of loadout.
- Default loadouts are seeded balanced partitions with sorted carrying lists.
- Setup and stationary deliveries and destruction-expiry dwell resets match
  the official code.

Differential validation covers 37,305 version-5 replay transitions with zero
differences between the two engines, including score, gift status, carrying,
positions, transit, held gifts, timers, dwell and completion. Both engines
use the same chosen catch order because these exports omit the original seed.
The local map generator and protocol harness remain independent implementations;
strength and deadline conclusions below use the actual player kit.

## Accepted change: finish a feasible small tour

Fresh walls seed 2001728953 exposed an unfinished gift despite continuous
movement. The baseline delivered 70/71 and ran out of time at tick 1767.
At tick 1430, the three remaining gifts had a complete tour taking 283 ticks,
within the 337 ticks left. The selected order took too long; after another
delivery, the last gift became mathematically unreachable. Earlier recovery
would not solve this ordering problem.

The candidate intervenes for 2–6 distinct remaining destinations when the
chosen first target followed by nearest destinations would miss the deadline,
a different complete tour fits, and remaining time is at most 1.5 times the
shortest complete tour. It checks at most 720 permutations against the
existing move deadline. Each feasible tour is valued with the existing
catch, carry-order and escape model; ordinary movement checks choose the
first step. A supplied tour evaluates every destination instead of stopping
at the usual five-house horizon.

The planner deliberately favors completing a timely tour over waiting, even
when its pessimistic future-catch model gives all feasible tours negative
value. It retains the first target rather than caching the full tour, so
later observations can change the decision. Feasibility at one observation
does not guarantee all gifts will survive or that the full order will be
followed. These limits motivated the narrow activation guard and separate
checks against reactive opponents.

## Measured candidate effect

The baseline was first run through the official CLI on 12 newly drawn maps,
one per kind and elf count. The final candidate was run on those exact seeds
through the official subprocess runner, on both sides against random.

| Measure | Baseline | Candidate |
|---|---:|---:|
| Our elf delivery, equal-map mean | 97.3194% | 97.4368% |
| Opposing random elf delivery | 1.3232% | 1.3232% |
| Games won | 12/12 | 12/12 |
| Gifts left carried at the end | 1 | 0 |
| Walls seed 2001728953 | 70/71 at timeout | 71/71 at tick 1717 |

Only that one delivered score changes across the 24 halves. The gain is
**one delivery, or +0.1174 percentage points of average elf delivery**. It
is a specific timeout correction, not evidence of a broad strength increase.

The final frozen candidate also plays 24 fresh official maps, seeds 60–83,
against random, local greedy goblins and committed-version-5 goblins. Each
candidate gets the same scenario and a fresh draft. All 72 candidate
delivered scores match the baseline, with no additional unfinished gifts,
faults or forfeits. Both have 11 unfinished gifts across those comparisons;
the narrow full-tour planner cannot resolve every night-limit case.

| Held-out elf opponent | Baseline delivery | Candidate delivery |
|---|---:|---:|
| random | 97.11% | 97.11% |
| local greedy | 79.70% | 79.70% |
| version-5 goblins | 56.36% | 56.36% |

## Experiments excluded from production

Expanding the target shortlist from 4 to 12 improved the initial 12-map
sample by 0.77 pp against greedy and 1.74 pp against baseline goblins. On
the next 24 maps, it regressed by 0.61 pp and 0.53 pp respectively.

The official source confirms that a stationary timer-one goblin is inert
for the whole tick. Correcting that boundary broadly in future-risk
heuristics regressed delivery by 3.97 pp against baseline goblins. A narrower
immediate-step correction also regressed by 0.51 pp against greedy, 1.97 pp
against baseline and 0.42 pp against random on another 24-map set. Neither
patch was adopted; improving a risk estimate alone does not establish a
better route policy. Existing exact road rollouts retain the timer distinction.

A longer route horizon and broader tour activation were also excluded.
The broader tour guard repaired the timeout but lost a delivery elsewhere;
the final guard removes that observed regression.

## Verification and artifacts

All 229 tests pass, including six timed-tour regressions, simulator parity
cases, official adapter/runner integration, source hashes and packaging.
Python 3.10 syntax passes. The final 24 official subprocess halves have no
faults, late moves or forfeits. Their worst candidate move is about 5.3 ms
and worst draft about 0.79 seconds on maps up to 1,437 nodes. Additional
official self-play covers grid, walls and spatial maps with no faults, a
worst move of 7.3 ms and worst draft of 1.19 seconds; the test suite also
checks 1,500-node maps. Site limits remain 100 ms and 5 seconds.

`dist/sleigh-and-seek-bot.zip` contains only the corrected `bot.py`, matching
the source. Full official verification replays are in
`logs/official-verification`, and self-play replays in `logs/official-selfplay`;
the supplied `viewer.html` can read them. No browser or upload is required
to reproduce these checks.

## Reproduce

```sh
git show 2e4d7fd:bot/bot.py > /tmp/sleigh-baseline.py
python3 -B tools/bench_official.py /tmp/sleigh-baseline.py bot/bot.py --kit /Users/I771824/Downloads/sleigh-and-seek-player-kit --seeds 60-83 --opponents random sim/greedy_bot.py baseline --role elf --in-process --jobs 2 --output logs/official-heldout.json
python3 -B tools/bench_official.py bot/bot.py --kit /Users/I771824/Downloads/sleigh-and-seek-player-kit --seeds 2081203776,2001728953,576002186,563057691,1300773772,1289632409,839018934,1464326779,670382216,1742469549,16507438,1197667295 --opponents random --role both --output logs/official-protocol.json --log logs/official-verification
python3 -B -m unittest discover -s tests
python3 tools/make_zip.py
```

Full temporary comparisons and audit scripts are in
`/private/tmp/elfos2-official`: `final-protocol.json`,
`verification-heldout.json`, `self-protocol.json`, `screen-results.json`,
`heldout-candidates.json`, `final-candidates.json` and
`simulator-parity-audit.py`. Reports identify their starting source hashes;
keep bot files frozen throughout a run.
