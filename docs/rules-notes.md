# Rules as implemented in `sim/engine.py`

The local simulator was originally written from the rules and protocol pages.
It has now been checked against the supplied official player kit's `game/engine.py`
and corrected to match its catch phases, locations, random ordering, default
loadout and deliveries. A differential audit of 37,305 version-5 replay
transitions found zero differences when both engines used the same catch order.
The official kit remains the authority for strength and deadline measurements;
`tools/bench_official.py` runs it without modifying the kit.

## Readings that follow the text directly

- Ticks start at 0. The half ends when `tick == t_max`, or as soon as no gift is still
  carried or being destroyed.
- A unit on a node either stays or starts a road. A road of weight `w` takes `w` ticks:
  after the tick it starts, `progress` is 1; it arrives on the tick `progress` reaches
  `w`. A 1-tick road is started and finished in the same tick.
- A road touching a slow tile weighs `max(weight, slow_ticks)` for everyone.
- Elves cannot take a roadblocked road. Goblins can.
- During a tick a unit counts as on the node it started the tick on and on the node it
  arrives at. A free goblin catches an elf when those sets overlap. So a goblin that
  arrives where an elf started the tick catches it even though the elf left, and an elf
  that arrives where a goblin started the tick is caught even though the goblin left.
- A free goblin also catches an elf walking the same road the other way on the tick they
  meet or pass. In progress terms: `progress_elf + progress_goblin` is `weight` or
  `weight + 1` after the tick's walking.
- Walking the same way on a road never catches.
- A catch takes `carrying[0]`. The elf keeps moving.
- A node catch leaves the goblin at the lowest-numbered shared node and cancels a departure from it.
  For example, in official replay `g006104`, an elf arrives at node 40 at tick 25 while
  a goblin chooses the 12-tick road 40→39. The goblin remains at 40 with timer 3, then
  timer 2 at tick 26. Swapping a 1-tick road leaves the goblin at its arrival node.
- All node catches are resolved before all road catches. A one-tick opposite
  swap belongs to the road phase, so another elf's node contact may consume
  the goblin first. Each goblin takes at most one gift across both phases.
- Catches are resolved before deliveries. A gift is delivered whenever its
  owning elf occupies its destination after catches, including when stationary.
  Gifts at an owning elf's default start are delivered during setup. Legal
  chosen starts cannot be any gift destination.
- A goblin whose `dwell` has reached `goblin_max_dwell` is moved to its lowest-numbered
  neighbour if it stays or names an illegal node. So it may stand still for
  `goblin_max_dwell` ticks in a row.

## Details confirmed by the official code

| Point | Official behavior |
|---|---|
| Destroy timer | Set to `destroy_ticks` on a catch. It counts down on subsequent ticks begun destroying on a node. A timer-one goblin is inert for the entire tick. |
| Catch on a road | The goblin walks to the road's end with its timer frozen, then destroys while stationary. |
| Dwell while destroying | Reset on a catch and when destruction finishes. |
| Catch order | Both catch phases use a shuffle from `Random(seed ^ 0x51ED2701)`, independent of loadout. |
| One goblin, several elves | The node phase checks elves by index before the road phase. An empty elf consumes no catch. |
| Default loadout | Gift IDs are shuffled using `Random((seed << 1) ^ 0x9E3779B1)`, distributed round-robin, then sorted within each elf. |
| Shared start and arrival | The goblin destroys at `min(shared)`. Thus 28→29 catches at 28, while 46→16 catches at 16. |
| Roadblocks | The official draft requires the whole elf graph to stay connected. The local simulator also accepts initially disconnected hand-built test graphs when no new component is created. |

The local `sim/mapgen.py` and `sim/play.py` remain independent implementations
of map generation and the subprocess harness. New-map strength comparisons
and site-deadline checks use the player kit's own generator and runner.
Practice exports omit the original seed; step comparisons must synchronize
catch order rather than claim to recreate its unknown original shuffle.

## Timing convention used by the bot

With "now" the current tick and all distances in ticks:

- An elf that needs `L` ticks to reach node `v` is on `v` during ticks `now + L - 1` and
  `now + L`.
- A goblin that can act after `busy` ticks from node `x` can be on `v` from tick
  `now + busy + dist(x, v) - 1`.
- So the elf passes `v` uncaught for certain exactly when `busy + dist(x, v) >= L + 2`
  for every goblin. Standing still for a tick needs every goblin at least 3 ticks away.
- A goblin one 1-tick road away from an elf standing on a node always catches it.
