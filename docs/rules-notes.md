# Rules as implemented in `sim/engine.py`

The local simulator is a re-implementation from the site's rules and protocol pages. The
site's own engine (the player kit) was not available when it was written. The 2026-11-30
review also checks the supplied official game replays. The bot itself depends only on
what each `obs` reports.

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
- A node catch leaves the goblin at the catching node and cancels a departure from it.
  For example, in official replay `g006104`, an elf arrives at node 40 at tick 25 while
  a goblin chooses the 12-tick road 40→39. The goblin remains at 40 with timer 3, then
  timer 2 at tick 26. Swapping a 1-tick road leaves the goblin at its arrival node.
- Catches are resolved before deliveries. A delivery happens only on the tick the elf
  arrives at the destination.
- A goblin whose `dwell` has reached `goblin_max_dwell` is moved to its lowest-numbered
  neighbour if it stays or names an illegal node. So it may stand still for
  `goblin_max_dwell` ticks in a row.

## Readings where the text leaves room

| Point | What the simulator does | If the site differs |
|---|---|---|
| Destroy timer | Set to `destroy_ticks` on the catch tick. It counts down on each later tick the goblin begins on a node. After a node catch at tick T the `obs` shows 3, 2, 1 at T+1..T+3 and the goblin acts again at T+4. | The bot reads `destroy_timer` each tick, so an off-by-one only shifts its estimates by a tick. |
| Catch on a road | The goblin keeps walking to the road's end with its timer frozen, then the timer runs. | Same as above. |
| Dwell while destroying | Reset to zero on a catch, then left unchanged while busy. Official replay `g006201` at ticks 685..694 shows a fresh three-tick allowance after destroying. | The bot reads `dwell` from `obs`. |
| Several goblins on one elf | Goblins catch in a fixed seeded shuffle, one gift each. | The site's exact seed and collision ordering are not available in replay exports. Same number of gifts lost; which goblin holds a gift can differ. |
| One goblin, several elves on its node | It catches the lowest-numbered elf that carries something. | Rare. |
| Empty-handed elf | The goblin takes nothing, is not busy, and may still catch another elf that tick. | Rare. |
| Default starts | Random nodes (elves never on a destination). | The site's "map's own start nodes" are unknown. Only matters against bots that keep the defaults. |
| Default loadout | Each gift goes to a random elf, lists in id order. | Matches the text. |
| Roadblocks "connect the whole map" | Rejected if the number of connected parts grows. | Same on connected maps. |
| Map shapes | Drawn as the rules table describes, but not the site's generator. Walled grids keep the largest open part and renumber it. Spatial road weights grow with length, the longest 5% at `max_weight`. | Tuning numbers may shift on the real maps. |

## Timing convention used by the bot

With "now" the current tick and all distances in ticks:

- An elf that needs `L` ticks to reach node `v` is on `v` during ticks `now + L - 1` and
  `now + L`.
- A goblin that can act after `busy` ticks from node `x` can be on `v` from tick
  `now + busy + dist(x, v) - 1`.
- So the elf passes `v` uncaught for certain exactly when `busy + dist(x, v) >= L + 2`
  for every goblin. Standing still for a tick needs every goblin at least 3 ticks away.
- A goblin one 1-tick road away from an elf standing on a node always catches it.
