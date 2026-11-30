# Sleigh & Seek Bot Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A single-file Python bot that plays both sides of Sleigh & Seek well within the site's limits, plus a local simulator to test and tune it.

**Architecture:** `bot/bot.py` is the whole upload: a protocol loop around a `Bot` object whose decisions are table lookups on all-pairs distance tables built once in the draft. `sim/` re-implements the rules so halves can be played locally, in-process for speed or over the real protocol for timing.

**Tech Stack:** Python 3.10+, standard library only. Tests with `unittest` (run with `python -m unittest discover -s tests`).

**Spec:** `docs/superpowers/specs/2026-11-30-sleigh-and-seek-bot-design.md`

## Global Constraints

- Python 3.10 or newer, standard library only, in `bot/` and in `sim/`.
- `bot/bot.py` is one file and is the only file in the upload zip.
- Limits: 100 ms per move, 5 s for `init` to `ready` and for each draft step, 512 MB, 1 CPU, reply line under 1 MiB.
- Every `action` echoes its `obs`'s `tick` as an integer. Nothing but protocol replies on stdout; debug on stderr.
- Internal budgets: 3.5 s per draft step, 55 ms per move.
- `destroy_ticks` and `goblin_max_dwell` are read from `init`, never hard-coded.
- The bot reads only protocol messages. It never imports from `sim/`.

## Review Focus

1. **Optional fields missing** (`n_slow_tiles`, `slow_ticks`, `slow_tiles`, `roadblocks` absent): the bot still answers every message legally. Test in Task 6.
2. **Every unit mid-road** (empty `legal_targets`): the action lists `null` for each and echoes the tick. Test in Task 6.
3. **An elf carrying nothing** (decoy, or all its gifts gone): the elf policy returns a legal move, no exception. Test in Task 10.
4. **Unreachable nodes in a distance table** (isolated tiles): no overflow or crash in the tables or in start and roadblock selection. Tests in Tasks 7 and 8.
5. **Overrun or exception inside a decision:** the bot still answers with legal moves, and a backlog of stale `obs` lines is answered without thinking. Tests in Tasks 6 and 12.

---

## File Structure

| File | Responsibility |
|---|---|
| `bot/bot.py` | The upload. Protocol loop, graphs, distance tables, draft choices, elf and goblin tick policies, fallbacks. |
| `sim/mapgen.py` | `MapSpec` and seeded generators for the three map kinds. |
| `sim/engine.py` | `Half`: draft validation and defaults, tick stepping, catches, timers, deliveries, observations, result. |
| `sim/bots.py` | In-process baseline bots: `StarterBot`, `RandomBot`, `GreedyBot`. |
| `sim/play.py` | `play_half`, `play_game`, `ProcBot` (subprocess over the protocol), CLI. |
| `tools/bench.py` | Plays a set of seeds between two bots on several processes, prints a table. |
| `tools/make_zip.py` | Writes `dist/sleigh-and-seek-bot.zip` with `bot.py` at the root. |
| `tests/test_*.py` | One file per task below. |
| `docs/rules-notes.md` | The rules as implemented, with every reading that could differ from the site's engine. |
| `README.md` | What this is, how to test, how to upload. |

A bot, everywhere in `sim/`, is any object with `handle(msg: dict) -> dict | None`.

---

### Task 1: Map generator

**Files:** Create `sim/__init__.py`, `sim/mapgen.py`, `tests/test_mapgen.py`.

**Interfaces — Produces:**

```python
@dataclass
class MapSpec:
    seed: int; kind: str            # "grid" | "walls" | "spatial"
    n_nodes: int; n_elves: int; n_goblins: int; n_gifts: int
    n_roadblocks: int; n_slow_tiles: int; slow_ticks: int; t_max: int
    graph: dict[int, dict[int, int]]      # base road weights, both directions
    gift_dests: dict[int, int]            # gift id -> node, all distinct
    default_elf_starts: list[int]; default_goblin_starts: list[int]
    destroy_ticks: int = 3; goblin_max_dwell: int = 3
    coords: dict[int, tuple[float, float]] | None = None

def generate_map(seed: int, kind: str | None = None, n_elves: int | None = None,
                 n_nodes: int | None = None) -> MapSpec
```

`kind` and `n_elves` default to `seed % 12` picking one of the 12 combinations. Counts follow the rules table: nodes log-uniform 400-1500; goblins `(min(8, 5 + log2(n/100))) * (0.9 grid | 1.4 spatial) * elves**0.75 * U(0.75, 1.33)` clamped to `[elves + 1, 32]`; gifts `22 * (n/100)**0.45 * U(0.8, 1.25)` per elf, at most `n // 2`; roadblocks 2% of nodes; slow tiles `U(2%, 8%)` of nodes; `t_max = (40 | 50 | 60) * sqrt(n) * (1 + 0.25 * (elves - 1))`. Grids: 10-35% snow tiles, a road touching snow weighs `slow_ticks` in {8, 12, 16}, others 1. Walls: 15-35% of tiles removed in 1x1, 2x2 or 3x3 blocks, the largest connected part kept and renumbered. Spatial: random points, each joined to its `k` in 3..12 nearest, weights 1..`max_weight` in {8, 12, 16} by length, components joined; `slow_ticks = max_weight`.

- [ ] **Step 1: Write the failing tests** in `tests/test_mapgen.py`:

```python
def test_same_seed_same_map(self):
    self.assertEqual(generate_map(7), generate_map(7))
def test_every_kind_is_connected_and_symmetric(self):
    for seed in range(12):
        m = generate_map(seed, n_nodes=400)
        self.assertEqual(set(m.graph), set(range(m.n_nodes)))
        for u, nb in m.graph.items():
            for v, w in nb.items():
                self.assertEqual(m.graph[v][u], w); self.assertGreaterEqual(w, 1)
        self.assertTrue(is_connected(m.graph))
def test_counts_follow_the_rules(self):
    for seed in range(24):
        m = generate_map(seed)
        self.assertTrue(m.n_elves + 1 <= m.n_goblins <= 32)
        self.assertEqual(len(set(m.gift_dests.values())), m.n_gifts)
        self.assertLessEqual(m.n_gifts, m.n_nodes // 2)
        self.assertFalse(set(m.default_elf_starts) & set(m.gift_dests.values()))
        self.assertEqual((m.kind, m.n_elves), (("grid", "walls", "spatial")[seed % 12 // 4], seed % 12 % 4 + 1))
```

- [ ] **Step 2:** Run `python -m unittest tests.test_mapgen -v`. Expected: import error.
- [ ] **Step 3:** Implement `generate_map` and a module-level `is_connected(graph) -> bool`.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5:** Commit `feat(sim): seeded map generator for grid, walls and spatial maps`.

### Task 2: Engine draft

**Files:** Create `sim/engine.py`, `tests/test_engine_draft.py`.

**Interfaces — Consumes:** `MapSpec`. **Produces:**

```python
class Half:
    def __init__(self, spec: MapSpec): ...
    def static_for(self, side: str) -> dict           # init.static; gift_dests only for "elf"
    def loadout_view(self) -> dict;      def apply_loadout(self, reply: dict | None) -> bool
    def slow_tiles_view(self) -> dict;   def apply_slow_tiles(self, reply: dict | None) -> bool
    def goblin_setup_view(self) -> dict; def apply_goblin_setup(self, reply: dict | None) -> tuple[bool, bool]
    def elf_starts_view(self) -> dict;   def apply_elf_starts(self, reply: dict | None) -> bool
```

Each `apply_*` returns whether the reply was accepted; a rejected one installs the default (seeded random loadout with each elf's gifts in id order, no tiles, `default_*_starts`, no roadblocks). `apply_goblin_setup` checks starts and roadblocks separately. Whole numbers written as floats (`3.0`) are accepted.

- [ ] **Step 1: Write the failing tests:** a legal reply is installed for each step; each of these is rejected and replaced by its default: a gift listed twice or missing, an unknown elf key, more than `n_slow_tiles` tiles, a repeated tile, a start count that is wrong, an elf start on a gift destination, a roadblock that is not a road, more than `n_roadblocks`, roadblocks that disconnect the map. `static_for("goblin")` has no `gift_dests`; `goblin_setup_view()` lists `slow_tiles`; `elf_starts_view()` lists `goblin_starts`, `roadblocks`, `carrying`.
- [ ] **Step 2:** Run `python -m unittest tests.test_engine_draft -v`. Expected: FAIL.
- [ ] **Step 3:** Implement the draft half of `Half`.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit `feat(sim): draft steps with validation and defaults`.

### Task 3: Engine ticks, catches and deliveries

**Files:** Modify `sim/engine.py`. Create `tests/test_engine_rules.py`, `docs/rules-notes.md`.

**Interfaces — Produces:**

```python
    def obs_for(self, side: str) -> dict        # the protocol's obs object
    def step(self, elf_action: dict | None, goblin_action: dict | None) -> None
    done: bool
    def result(self, forfeit: str | None = None) -> dict   # score, delivered, destroyed, ticks, n_gifts, forfeit
```

Tick order inside `step`: note every unit's start node; apply moves for units on nodes (goblins: busy ones ignore moves; a stay at `dwell >= goblin_max_dwell` becomes a move to the lowest-numbered neighbour); advance units on roads by one, arriving when `progress == weight`; catches; deliveries for elves that arrived; destroy timers; `tick += 1`. Ticks start at 0. A free goblin catches an elf when their node sets for the tick (start node, arrival node) intersect, or when they walk the same road in opposite directions and `progress_elf + progress_goblin` is `weight` or `weight + 1`. A catch takes the first carried gift; the goblin's timer is set to `destroy_ticks` and starts counting the tick after it is on a node. Goblins catch in index order; one catch per goblin per tick.

- [ ] **Step 1: Write the failing tests** on tiny hand-built maps (a path, a square, one long road), one per rule: a move takes `weight` ticks and cannot be changed mid-road; elves' `legal_targets` leave out roadblocks; the dwell limit forces a move after 3 stays; a goblin arriving where an elf stands catches it even as the elf leaves; swapping the ends of a 1-tick road catches; walking a 3-tick road in opposite directions catches, in the same direction does not; a caught elf loses `carrying[0]` only; a caught elf arriving at a destination still delivers its other gift for that node; a busy goblin catches no one and is free again `destroy_ticks` ticks later; after a road catch the goblin walks to the road's end before its timer runs; two goblins on one elf take two gifts; an empty-handed elf costs the goblin nothing; the half ends at `t_max` or when no gift is carried or being destroyed; `obs_for("goblin")` has no `dest`, `owner`, `carrying`, `carry_count`.
- [ ] **Step 2:** Run `python -m unittest tests.test_engine_rules -v`. Expected: FAIL.
- [ ] **Step 3:** Implement. Write `docs/rules-notes.md` with each reading above.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit `feat(sim): tick stepping, catches, timers, deliveries`.

### Task 4: Runner and baseline bots

**Files:** Create `sim/bots.py`, `sim/play.py`, `tests/test_play.py`. Copy the official starter to `sim/starter_bot.py` unchanged.

**Interfaces — Produces:**

```python
class StarterBot / RandomBot(seed=0) / GreedyBot:   handle(msg) -> dict | None
class ProcBot:                                      # subprocess over the protocol
    def __init__(self, argv: list[str], tick_timeout=0.1, handshake_timeout=5.0)
    def handle(self, msg) -> dict | None            # None on timeout or malformed line
    def close(self) -> None
    max_tick_ms: float; late_ticks: int
def play_half(spec: MapSpec, elf_bot, goblin_bot, max_ticks: int | None = None) -> dict
def play_game(spec: MapSpec, make_a, make_b) -> dict   # {"a": gifts A delivered as elf, "b": ..., "n_gifts": ...}
```

`play_half` passes every message through `json.dumps`/`json.loads`, skips an action whose `tick` is not the current one, and forfeits a side whose action lacks an integer `tick`. `GreedyBot`: elves walk to their nearest destination; goblins walk toward the nearest elf.

- [ ] **Step 1: Write the failing tests:** `play_half` with two `StarterBot`s on `generate_map(0, n_nodes=400)` returns `delivered + destroyed <= n_gifts` and `ticks <= t_max`; `GreedyBot` as elf against `StarterBot` goblins delivers more than `StarterBot` as elf does; `ProcBot([sys.executable, "sim/starter_bot.py"])` plays a full half with `late_ticks == 0`.
- [ ] **Step 2:** Run `python -m unittest tests.test_play -v`. Expected: FAIL.
- [ ] **Step 3:** Implement, plus the CLI `python -m sim.play <elf> <goblin> [--seeds 1,2] [--kind K] [--elves N] [--nodes N] [--proc]`, where a bot name is `starter`, `random`, `greedy`, `mine` or a path to a `.py` file.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit `feat(sim): match runner, subprocess bots, baselines`.

### Task 5: Bot skeleton and protocol safety

**Files:** Create `bot/bot.py`, `tests/test_bot_protocol.py`.

**Interfaces — Produces:**

```python
class Bot:
    def handle(self, msg: dict) -> dict | None     # reply for init, loadout, slow_tiles, goblin_setup, elf_starts, obs; None otherwise
def main() -> None                                 # reads fd 0, writes fd 1
```

In this task every decision is the starter's (round-robin loadout, no tiles, default starts, no roadblocks, first legal target). `handle` wraps each decision in `try/except` and falls back to those. `main` reads raw bytes from fd 0 and, when several complete `obs` lines are waiting, answers all but the last with the fallback move.

- [ ] **Step 1: Write the failing tests:**

```python
def test_every_reply_is_legal_without_optional_fields(self):    # Review Focus 1
    # static without n_slow_tiles/slow_ticks; obs without slow_tiles/roadblocks
def test_all_units_mid_road(self):                              # Review Focus 2
    self.assertEqual(reply, {"type": "action", "tick": 5, "moves": [None, None]})
def test_decision_exception_falls_back(self):                   # Review Focus 5
    # patch the tick policy to raise; reply still echoes the tick with legal moves
def test_backlog_answers_every_tick(self):                      # Review Focus 5
    # feed three obs lines at once through main(); three actions come back, ticks in order
def test_plays_a_full_half_over_the_protocol(self):
    # ProcBot on bot/bot.py for both sides, late_ticks == 0, no forfeit
```

- [ ] **Step 2:** Run `python -m unittest tests.test_bot_protocol -v`. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit `feat(bot): protocol loop with fallbacks and backlog handling`.

### Task 6: Distance tables

**Files:** Modify `bot/bot.py`. Create `tests/test_bot_dist.py`.

**Interfaces — Produces:**

```python
INF = 65535
def build_adj(n: int, graph: dict, slow: frozenset[int] | set[int], slow_ticks: int,
              blocked: frozenset[tuple[int, int]] = frozenset()) -> list[list[tuple[int, int]]]
def dial_row(adj, src: int) -> list[int]           # single-source reference, INF when unreachable
class Apsp:
    def __init__(self, n: int, adj): ...
    def run(self, deadline: float) -> bool         # works until time.perf_counter() >= deadline; True when finished
    rows: list | None                              # rows[u][v] once finished; array('H') per node
```

`Apsp` is a bit-parallel BFS: one big-int mask per node with a 16-bit field per source, a ring of the last `max_weight + 1` frontiers, `new_t[v] = OR(frontier[t - w][u] for (u, w) in adj[v]) & ~reached[v]`, and `acc[v] += t * new_t[v]`; `acc[v].to_bytes(2 * n, "little")` is the row.

- [ ] **Step 1: Write the failing tests:** `build_adj` applies `max(w, slow_ticks)` to roads touching a slow tile and drops blocked roads in both directions; on 20 random weighted graphs (weights 1-16, 30-120 nodes, some with an isolated node, Review Focus 4) `Apsp(...).rows[u][v] == dial_row(adj, u)[v]` for all pairs; `run` called with deadlines 1 ms apart finishes with the same rows.
- [ ] **Step 2:** Run `python -m unittest tests.test_bot_dist -v`. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run. Expected: PASS. Then time it on `generate_map(seed)` at 1500 nodes for each kind; record the times in the commit message. Budget: under 1.5 s each.
- [ ] **Step 5:** Commit `feat(bot): resumable bit-parallel all-pairs distances`.

### Task 7: Goblin draft

**Files:** Modify `bot/bot.py`. Create `tests/test_bot_goblin_draft.py`.

**Interfaces — Produces:**

```python
def choose_goblin_starts(n: int, DG, k: int) -> list[int]
def choose_roadblocks(n: int, adjG, DG, budget: int, deadline: float, rng) -> list[tuple[int, int]]
```

Starts: farthest-point selection on `DG` starting from the node with the smallest eccentricity, unreachable nodes ignored. Roadblocks: candidates are roads whose bounded detour (search without the road, depth 8) is at least 4; score = sampled share of node pairs whose shortest path uses the road, times the detour; take greedily, re-checking the detour and connectivity in the already-blocked graph.

- [ ] **Step 1: Write the failing tests:** `k` starts, all valid nodes; on a 20x20 grid with `k = 4` no node is farther than 14 from its nearest start; roadblocks are at most `budget` distinct existing roads and the elf graph stays connected on 12 generated maps; on a map with an isolated tile nothing raises (Review Focus 4); `Half.apply_goblin_setup` accepts the bot's reply on 12 maps.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement and wire into `Bot.handle` for `goblin_setup`.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit `feat(bot): goblin starts and roadblocks`.

### Task 8: Elf draft

**Files:** Modify `bot/bot.py`. Create `tests/test_bot_elf_draft.py`.

**Interfaces — Produces:**

```python
def plan_loadout(n_elves: int, gift_dests: dict[int, int], rows_for) -> dict[int, list[int]]
    # rows_for(node) -> distance row on the draft graph
def choose_elf_starts(n: int, carrying: dict[int, list[int]], gift_dests, DE, DG,
                      goblin_starts: list[int], forbidden: set[int]) -> list[int]
```

Loadout: seeds by farthest-point over destinations, nearest-seed assignment, then move boundary gifts from the largest group while it exceeds the mean by more than 15%. Order each list by hardness, hardest first, where hardness is the mean distance to the gift's two nearest other destinations of the same elf. Starts: score every allowed node `s` by `sum(1 / (2 + DE[s][d]))` over that elf's destinations `d` with `DE[s][d] + 2 <= min_g DG[g][d]`; simulate a nearest-first tour with those deadlines from the best 12; keep the best.

- [ ] **Step 1: Write the failing tests:** every gift appears exactly once; with 1 elf all gifts are its own; on a grid, a snowed-in destination is listed before an open one; with 2 elves and destinations in two far-apart clumps each elf gets one clump; starts avoid destinations and goblin starts; with goblins all in one corner the start is in the far half; `Half` accepts the loadout and starts on 12 maps.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement and wire `loadout`, `slow_tiles` (empty list) and `elf_starts`.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit `feat(bot): elf loadout and starts`.

### Task 9: Elf tick policy

**Files:** Modify `bot/bot.py`. Create `tests/test_bot_elf.py`.

**Interfaces — Produces:** `Bot._elf_moves(obs: dict) -> list[int | None]`, built on

```python
def goblin_threats(obs_goblins, destroy_ticks) -> list[tuple[int, int, tuple[int, int] | None]]
    # per goblin: (node it acts from, ticks until it can act, road it walks as (frm, to) or None)
```

Per elf on a node: `L(d) = DE[pos][d]`; a goblin can intercept at `d` when `busy + DG[node][d] <= L + 1`. Seeds: the 6 nearest destinations and the 6 nearest that no goblin can intercept. Each seed grows a nearest-first chain of up to 6 destinations; value is the best prefix of `sum(GAMMA ** L_i) - LAMBDA * catches`, where an intercepting goblin is moved to that node and made busy for `destroy_ticks + 1` more ticks. Goblins that can catch at the elf's own node this tick are treated as already busy. Next hop: a shortest-path neighbour toward the chain's first destination, excluding roads a free goblin is walking toward the elf, preferring the largest margin.

- [ ] **Step 1: Write the failing tests** on hand-built maps: takes the uncontested destination over a nearer contested one; does not step onto a node a free goblin reaches in the same tick when a safe alternative delivers as much; does not enter a road a goblin is walking toward it; does not start a long road whose far end two goblins reach first while a safe destination exists; an elf with an empty carrying list returns a legal move (Review Focus 3); every returned move is in `legal_targets` or `None` over a full half on 6 maps.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit `feat(bot): threat-aware elf movement`.

### Task 10: Goblin tick policy

**Files:** Modify `bot/bot.py`. Create `tests/test_bot_goblin.py`.

**Interfaces — Produces:** `Bot._goblin_moves(obs: dict) -> list[int | None]`.

Order of rules per free goblin: (1) an elf standing on a node one 1-tick road away: move onto it; (2) an elf committed to arrive at `y` in `r` ticks, with `d = DG[pos][y]` and `r - 4 <= d <= r + 1`: walk toward `y`, or wait when already there; (3) otherwise the coverage move from the spec, over the candidate nodes within `R` elf-ticks of the assigned elf (at most 160 of them), with goblins processed nearest-first and a pull of `KAPPA` per tick of extra distance to the elf. A goblin whose `dwell` has reached `goblin_max_dwell - 1` always moves. Elves seen caught twice with no gift taken are skipped until they deliver.

- [ ] **Step 1: Write the failing tests:** adjacent over a 1-tick road means move onto the elf; adjacent over a 3-tick road does not count as a sure catch; a goblin 4 ticks from the node an elf reaches in 5 walks toward it; two goblins on the same side of an elf do not both take the same neighbour when another covers more; a goblin at `dwell == goblin_max_dwell - 1` does not answer `None`; busy and mid-road goblins get `None`; every returned move is in `legal_targets` or `None` over a full half on 6 maps.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit `feat(bot): catching and coverage movement for goblins`.

### Task 11: Timing on the largest maps

**Files:** Create `tools/bench.py`, `tests/test_timing.py`.

- [ ] **Step 1: Write the failing test:** for one 1500-node map of each kind with 4 elves, `ProcBot` on `bot/bot.py` for both sides plays 150 ticks with `late_ticks == 0`, `max_tick_ms < 60` and every draft step under 4 s (Review Focus 5).
- [ ] **Step 2:** Run `python -m unittest tests.test_timing -v`. Expected: FAIL or PASS; if it fails, lower the per-tick work (candidate node cap, chain count) until it passes with the 55 ms guard never firing on this machine.
- [ ] **Step 3:** Implement `tools/bench.py`: `python tools/bench.py A B --seeds 0-23 --jobs 2` prints per-seed and total gifts for each side as elf, wins, and margin.
- [ ] **Step 4:** Run the test. Expected: PASS.
- [ ] **Step 5:** Commit `test: worst-case timing over the protocol; bench tool`.

### Task 12: Tuning

**Files:** Modify constants in `bot/bot.py`. Create `docs/results.md`.

- [ ] **Step 1:** Run `python tools/bench.py mine greedy --seeds 0-23` and `mine starter`, `mine random`. Record the table in `docs/results.md`.
- [ ] **Step 2:** For each of `LAMBDA`, `GAMMA`, chain length, `R`, `KAPPA`: bench two alternative values against the current bot on seeds 0-23 (elf variant against the current goblins, goblin variant against the current elves). Keep a change only when it wins on total margin and loses on no map kind.
- [ ] **Step 3:** Try the two open questions from the spec (a slow-tile placement, heading-weighted coverage) the same way. Keep only what wins.
- [ ] **Step 4:** Re-run all tests and the timing test. Expected: PASS.
- [ ] **Step 5:** Commit `tune: constants from self-play` with the final table in `docs/results.md`.

### Task 13: Package and document

**Files:** Create `tools/make_zip.py`, `README.md`.

- [ ] **Step 1: Write the failing test** `tests/test_zip.py`: after `make_zip.main()`, `dist/sleigh-and-seek-bot.zip` contains exactly `bot.py`, and running that extracted file under `ProcBot` plays a half without forfeit.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement `tools/make_zip.py`; write `README.md` (what it is, how to run tests and matches, how to upload: language `python`, entry file `bot.py`).
- [ ] **Step 4:** Run the full suite `python -m unittest discover -s tests`. Expected: PASS.
- [ ] **Step 5:** Commit `chore: upload zip and README`.
