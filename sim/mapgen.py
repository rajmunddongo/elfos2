"""Seeded maps for the local Sleigh & Seek simulator.

The site's own generator is not available, so this draws maps the way the rules page
describes them: three kinds (open grid, grid with walls, spatial), 1 to 4 elves, 400 to
1500 nodes, and goblins, gifts, roadblocks, slow tiles and time to match.  The maps are
not the site's maps; they only have the same shape.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass

KINDS = ("grid", "walls", "spatial")
T_MAX_FACTOR = {"grid": 40, "walls": 50, "spatial": 60}


@dataclass
class MapSpec:
    seed: int
    kind: str
    n_nodes: int
    n_elves: int
    n_goblins: int
    n_gifts: int
    n_roadblocks: int
    n_slow_tiles: int
    slow_ticks: int
    t_max: int
    graph: dict            # node -> {neighbour: base weight}, both directions
    gift_dests: dict       # gift id -> node, all distinct
    default_elf_starts: list
    default_goblin_starts: list
    destroy_ticks: int = 3
    goblin_max_dwell: int = 3
    coords: dict | None = None


def is_connected(graph: dict) -> bool:
    if not graph:
        return True
    start = next(iter(graph))
    seen = {start}
    stack = [start]
    while stack:
        u = stack.pop()
        for v in graph[u]:
            if v not in seen:
                seen.add(v)
                stack.append(v)
    return len(seen) == len(graph)


def _largest_component(tiles: set) -> set:
    best: set = set()
    left = set(tiles)
    while left:
        start = left.pop()
        comp = {start}
        stack = [start]
        while stack:
            x, y = stack.pop()
            for nb in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if nb in left:
                    left.discard(nb)
                    comp.add(nb)
                    stack.append(nb)
        if len(comp) > len(best):
            best = comp
    return best


def _grid(rng: random.Random, n_target: int, walls: bool):
    wall_frac = rng.uniform(0.15, 0.35) if walls else 0.0
    tiles = n_target / (1.0 - wall_frac)
    w = max(2, round(math.sqrt(tiles)))
    h = max(2, round(tiles / w))
    wall: set = set()
    if walls:
        target = wall_frac * w * h
        for _ in range(100000):
            if len(wall) >= target:
                break
            size = rng.choice((1, 2, 3))
            x0, y0 = rng.randrange(w), rng.randrange(h)
            for dx in range(size):
                for dy in range(size):
                    if x0 + dx < w and y0 + dy < h:
                        wall.add((x0 + dx, y0 + dy))
    open_tiles = {(x, y) for y in range(h) for x in range(w) if (x, y) not in wall}
    comp = _largest_component(open_tiles)
    ids = {xy: i for i, xy in enumerate(sorted(comp, key=lambda p: (p[1], p[0])))}
    n = len(ids)
    snow_frac = rng.uniform(0.10, 0.35)
    slow_ticks = rng.choice((8, 12, 16))
    snow = set(rng.sample(range(n), round(snow_frac * n)))
    graph: dict = {i: {} for i in range(n)}
    for (x, y), i in ids.items():
        for nb in ((x + 1, y), (x, y + 1)):
            j = ids.get(nb)
            if j is not None:
                wgt = slow_ticks if (i in snow or j in snow) else 1
                graph[i][j] = wgt
                graph[j][i] = wgt
    coords = {i: (float(x), float(y)) for (x, y), i in ids.items()}
    return graph, coords, slow_ticks


def _spatial(rng: random.Random, n: int):
    pts = [(rng.random(), rng.random()) for _ in range(n)]
    k = rng.randint(3, 12)
    max_w = rng.choice((8, 12, 16))
    length: dict = {}
    for i in range(n):
        xi, yi = pts[i]
        near = sorted(((xi - x) ** 2 + (yi - y) ** 2, j) for j, (x, y) in enumerate(pts))[1:k + 1]
        for d2, j in near:
            length[(i, j) if i < j else (j, i)] = math.sqrt(d2)
    # join components through their closest pair of points
    parent = list(range(n))

    def find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for i, j in length:
        parent[find(i)] = find(j)
    while True:
        groups: dict = {}
        for v in range(n):
            groups.setdefault(find(v), []).append(v)
        if len(groups) == 1:
            break
        small = min(groups.values(), key=len)
        root = find(small[0])
        d2, i, j = min(((pts[i][0] - pts[j][0]) ** 2 + (pts[i][1] - pts[j][1]) ** 2, i, j)
                       for i in small for j in range(n) if find(j) != root)
        length[(i, j) if i < j else (j, i)] = math.sqrt(d2)
        parent[find(i)] = find(j)
    ordered = sorted(length.values())
    ref = ordered[min(len(ordered) - 1, int(0.95 * len(ordered)))] or 1.0
    graph: dict = {i: {} for i in range(n)}
    for (i, j), d in length.items():
        wgt = max(1, min(max_w, math.ceil(max_w * d / ref)))
        graph[i][j] = wgt
        graph[j][i] = wgt
    coords = {i: (pts[i][0] * 40.0, pts[i][1] * 40.0) for i in range(n)}
    return graph, coords, max_w


def generate_map(seed: int, kind: str | None = None, n_elves: int | None = None,
                 n_nodes: int | None = None) -> MapSpec:
    """The map for a seed.  `seed % 12` picks the kind and the number of elves unless given."""
    rng = random.Random(seed)
    combo = seed % 12
    if kind is None:
        kind = KINDS[combo // 4]
    if n_elves is None:
        n_elves = combo % 4 + 1
    drawn = round(math.exp(rng.uniform(math.log(400), math.log(1500))))
    n_target = drawn if n_nodes is None else n_nodes
    if kind == "spatial":
        graph, coords, slow_ticks = _spatial(rng, n_target)
    else:
        graph, coords, slow_ticks = _grid(rng, n_target, walls=(kind == "walls"))
    n = len(graph)

    base = min(8.0, 5.0 + math.log2(n / 100.0))
    kind_factor = 1.4 if kind == "spatial" else 0.9
    n_goblins = round(base * kind_factor * n_elves ** 0.75 * rng.uniform(0.75, 1.33))
    n_goblins = max(n_elves + 1, min(32, n_goblins))
    per_elf = 22.0 * (n / 100.0) ** 0.45 * rng.uniform(0.80, 1.25)
    n_gifts = max(1, min(n // 2, round(per_elf * n_elves)))
    n_roadblocks = round(0.02 * n)
    n_slow_tiles = round(rng.uniform(0.02, 0.08) * n)
    t_max = round(T_MAX_FACTOR[kind] * math.sqrt(n) * (1 + 0.25 * (n_elves - 1)))

    dest_nodes = rng.sample(range(n), n_gifts)
    gift_dests = dict(enumerate(dest_nodes))
    taken = set(dest_nodes)
    free = [v for v in range(n) if v not in taken]
    default_elf_starts = [rng.choice(free) for _ in range(n_elves)]
    default_goblin_starts = [rng.randrange(n) for _ in range(n_goblins)]
    return MapSpec(seed=seed, kind=kind, n_nodes=n, n_elves=n_elves, n_goblins=n_goblins,
                   n_gifts=n_gifts, n_roadblocks=n_roadblocks, n_slow_tiles=n_slow_tiles,
                   slow_ticks=slow_ticks, t_max=t_max, graph=graph, gift_dests=gift_dests,
                   default_elf_starts=default_elf_starts,
                   default_goblin_starts=default_goblin_starts, coords=coords)
