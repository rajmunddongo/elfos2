# Sleigh & Seek bot: design

Date: 2026-11-30. Team DROP-TABLE. Hackathon mission 2.

## Intent

One bot for "Sleigh & Seek". In every game it plays both sides of the same map over a
JSON-lines protocol: once as the Elves, who deliver gifts, and once as the Goblins, who
catch Elves and destroy gifts. It is ranked first against the three built-in bots
(heuristic, reference, smart) on 12 practice maps. That ranking seeds a tournament against
the other teams' bots.

A game is won by delivering more gifts as Elf than the opponent does as Elf on the same
map, so both roles count equally.

## Goals

- As Elf, deliver as many gifts as possible. As Goblin, let as few through as possible.
- Never forfeit: no crash, every action echoes its tick, every reply is legal.
- Stay inside the limits on the largest maps (1500 nodes, 32 goblins): 100 ms per move,
  5 s for start-up and for each draft step, 512 MB, 1 CPU.
- Upload as it is: language `python`, entry file `bot.py`, zip with `bot.py` at the root.

## Non-goals

- No machine learning and no tuning against the three built-in bots (their code is not
  available).
- No packages beyond the standard library.
- No attempt to reproduce the site's exact maps.

## Anti-goals

- A bot that is strong on average but answers late or crashes on big maps.
- Behaviour that only works under the quirks of the local simulator.

## Constraints

- Python 3.10 or newer, standard library only (user decision). The site runs
  `python:3.14-slim`.
- A single `bot.py`, built on the official Python starter kit and keeping its I/O loop
  contract (one JSON line in, one JSON line out, debug on stderr).
- The player kit (the site's own engine) was not available. The local simulator is a
  re-implementation from the rules pages. Readings of the rules that could differ from
  the real engine are listed in `docs/rules-notes.md`; the bot relies only on what each
  `obs` reports, never on simulator internals.
- The private GitHub repo has to be created by the user (this session cannot create
  repos). Work is committed locally until it exists.

## Approaches considered

1. **Python heuristic bot on all-pairs distance tables (chosen).** All shortest-path
   distances are computed once in the draft with a bit-parallel breadth-first search, so
   every per-tick question ("can a goblin reach this house before my elf?") is a table
   lookup. Cheap enough for 100 ms in pure Python on the largest maps.
2. **C++ search bot.** Recommended for raw strength (about 50x the per-tick compute).
   Declined: the bot is to be fully Python.
3. **Python with numpy.** Would speed up the tables, but the approved package list is
   hidden and an upload that declares an unapproved package is refused.
4. **Look-ahead search or rollouts in Python.** Too slow at 100 ms on big maps. Left as a
   possible later addition for small maps.

## Design

### Shared core

- Parse `init` once. Keep two graphs: the goblin graph (all roads, slow tiles applied as
  `max(weight, slow_ticks)`) and the elf graph (the same minus roadblocks).
- `DG` and `DE`: all-pairs distances on those graphs, stored as one `array('H')` row per
  node. Built by a resumable bit-parallel BFS so a slow machine can finish it across
  several messages instead of missing a deadline.
- Timing model, in ticks from "now": an elf reaches node `v` after `L` ticks; goblin `g`
  can be on `v` after `A_g(v) = busy_g + DG[pos_g][v]` ticks. The elf passes `v` safely
  exactly when `A_g(v) >= L + 2` for every goblin (a unit counts as on the node it starts
  a tick on and the node it arrives at).
- Every decision runs under a time guard. On an exception or an overrun the bot falls
  back to a cheap legal move, and stale observations are answered without thinking so one
  slow tick cannot cascade.

### Elf

- **Loadout:** with several elves, split gifts into compact areas (farthest-point seeds,
  nearest-seed assignment, light balancing). Carry order puts the gifts that are most
  expensive to deliver (snowed-in or isolated houses) first, because a catch always takes
  the first gift.
- **Slow tiles:** none in the first version. They slow elves and goblins alike, and
  whether any placement helps is an open question for self-play.
- **Starts:** chosen after the goblins' starts are known. For every non-destination node,
  score the elf's gifts it could deliver before any goblin can interfere, then simulate a
  greedy tour from the best few and take the best.
- **Each tick:** for each elf on a node, build short delivery chains from the nearest
  destinations and from the nearest safe ones. Score a chain as deliveries (discounted by
  time) minus a penalty for every goblin that could intercept it, where a goblin that
  catches is then busy for `destroy_ticks`. Step toward the first house of the best
  chain. Never walk a road a free goblin is walking toward the elf.

### Goblin

- **Starts:** spread out by farthest-point selection on `DG`, so no node is far from every
  goblin.
- **Roadblocks:** greedy by "traffic times detour", keeping the elf graph connected,
  time-boxed, none if nothing scores.
- **Each tick:**
  1. Sure catches first: step onto an elf's node over a 1-tick road, or meet an elf that
     is committed to a road at the node where it will arrive.
  2. Otherwise each goblin takes the move that covers the most still-uncovered nodes the
     elf could otherwise reach first, weighted by how close they are to the elf, with a
     small pull straight toward the elf. Goblins are processed nearest-first so they
     spread around the elf instead of trailing it.
  3. Respect the dwell limit: never rely on standing still for more than
     `goblin_max_dwell` ticks.
- Elves that were caught while carrying nothing are treated as decoys and ignored.

### Local simulator

- `sim/engine.py`: the rules (draft, movement, catches on nodes and roads, destroy
  timers, dwell limit, deliveries, end of half).
- `sim/mapgen.py`: open grid, walled grid and spatial maps with counts drawn as the rules
  describe.
- `sim/play.py`: plays halves and games, bots in-process (fast, for tuning) or as
  subprocesses over the real protocol (for timing and fault checks).
- Baseline opponents: the starter bot, a random bot, and a greedy bot (nearest-gift elf,
  chase-the-nearest goblin).

### Testing

- `unittest` tests for the engine's rules, the distance tables (checked against Dijkstra)
  and each bot decision.
- Subprocess runs on maximum-size maps to measure the worst per-tick time.
- Self-play and baseline matches to choose constants.

## Left to the builder

- All constants (chain length, discount, catch penalty, coverage radius and weights),
  chosen by self-play.
- Whether any slow-tile placement beats placing none.
- Whether heading-based destination prediction is worth adding to the goblins.
