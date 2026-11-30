"""Sleigh & Seek rules, re-implemented from the rules pages for local testing.

One `Half` is one side's turn on a map: the four draft steps, then ticks until the night
ends.  This is not the site's engine.  Every reading of the rules that could differ from
it is listed in docs/rules-notes.md.
"""
from __future__ import annotations

import random

from .mapgen import MapSpec


def as_int(x):
    """An int, or a float holding a whole number (3.0 counts as 3); anything else is None."""
    if isinstance(x, bool):
        return None
    if isinstance(x, int):
        return x
    if isinstance(x, float) and x == int(x):
        return int(x)
    return None


def count_components(n: int, graph: dict, blocked: set) -> int:
    seen = [False] * n
    count = 0
    for s in range(n):
        if seen[s]:
            continue
        count += 1
        seen[s] = True
        stack = [s]
        while stack:
            u = stack.pop()
            for v in graph[u]:
                if not seen[v] and ((u, v) if u < v else (v, u)) not in blocked:
                    seen[v] = True
                    stack.append(v)
    return count


class Half:
    def __init__(self, spec: MapSpec):
        self.spec = spec
        self.n = spec.n_nodes
        self.rng = random.Random(spec.seed * 1000003 + 17)
        self.dests = set(spec.gift_dests.values())
        self.carrying = self._default_loadout()
        self.slow_tiles: list = []
        self._slow: set = set()
        self.goblin_starts = list(spec.default_goblin_starts)
        self.roadblocks: list = []
        self._blocked: set = set()
        self.elf_starts = list(spec.default_elf_starts)
        self.tick = 0
        self.done = False
        self._units_ready = False

    # ------------------------------------------------------------------ static
    def static_for(self, side: str) -> dict:
        s = self.spec
        st = {
            "side": side,
            "t_max": s.t_max,
            "n_nodes": s.n_nodes,
            "destroy_ticks": s.destroy_ticks,
            "goblin_max_dwell": s.goblin_max_dwell,
            "n_roadblocks": s.n_roadblocks,
            "graph": {str(u): {str(v): w for v, w in sorted(nb.items())}
                      for u, nb in sorted(s.graph.items())},
            "my_units": list(range(s.n_elves if side == "elf" else s.n_goblins)),
            "elf_starts": None,
            "goblin_starts": None,
            "n_slow_tiles": s.n_slow_tiles,
            "slow_ticks": s.slow_ticks,
            "slow_tiles_when": "loadout",
        }
        if side == "elf":
            st["gift_dests"] = {str(g): d for g, d in sorted(s.gift_dests.items())}
        return st

    def weight(self, u: int, v: int) -> int:
        w = self.spec.graph[u][v]
        if u in self._slow or v in self._slow:
            return max(w, self.spec.slow_ticks)
        return w

    def _carrying_view(self) -> dict:
        return {str(e): list(g) for e, g in sorted(self.carrying.items())}

    # ------------------------------------------------------------------ draft
    def _default_loadout(self) -> dict:
        out = {e: [] for e in range(self.spec.n_elves)}
        for gid in sorted(self.spec.gift_dests):
            out[self.rng.randrange(self.spec.n_elves)].append(gid)
        return out

    def loadout_view(self) -> dict:
        return {"gift_ids": sorted(self.spec.gift_dests), "n_elves": self.spec.n_elves}

    def apply_loadout(self, reply) -> bool:
        try:
            lo = reply["loadout"]
            parsed = {e: [] for e in range(self.spec.n_elves)}
            seen: set = set()
            for key, gifts in lo.items():
                e = int(key)
                if str(e) != str(key) or e not in parsed or not isinstance(gifts, list):
                    return False
                for g in gifts:
                    gid = as_int(g)
                    if gid is None or gid not in self.spec.gift_dests or gid in seen:
                        return False
                    seen.add(gid)
                    parsed[e].append(gid)
            if len(seen) != self.spec.n_gifts:
                return False
        except (TypeError, KeyError, ValueError, AttributeError):
            return False
        self.carrying = parsed
        return True

    def slow_tiles_view(self) -> dict:
        s = self.spec
        return {"n_slow_tiles": s.n_slow_tiles, "slow_ticks": s.slow_ticks, "n_elves": s.n_elves,
                "n_goblins": s.n_goblins, "carrying": self._carrying_view()}

    def _nodes(self, raw, count=None, distinct=False):
        """A list of valid nodes, or None."""
        if not isinstance(raw, list) or (count is not None and len(raw) != count):
            return None
        out = []
        for x in raw:
            v = as_int(x)
            if v is None or not 0 <= v < self.n:
                return None
            out.append(v)
        if distinct and len(set(out)) != len(out):
            return None
        return out

    def apply_slow_tiles(self, reply) -> bool:
        tiles = None
        if isinstance(reply, dict):
            tiles = self._nodes(reply.get("tiles"), distinct=True)
        if tiles is None or len(tiles) > self.spec.n_slow_tiles:
            return False
        self.slow_tiles = tiles
        self._slow = set(tiles)
        return True

    def goblin_setup_view(self) -> dict:
        s = self.spec
        return {"n_goblins": s.n_goblins, "n_roadblocks": s.n_roadblocks, "n_elves": s.n_elves,
                "n_gifts": s.n_gifts, "default_starts": list(s.default_goblin_starts),
                "slow_tiles": list(self.slow_tiles)}

    def _roadblocks(self, raw):
        if raw is None:
            return []
        if not isinstance(raw, list) or len(raw) > self.spec.n_roadblocks:
            return None
        roads = []
        for r in raw:
            pair = self._nodes(r, count=2)
            if pair is None or pair[1] not in self.spec.graph[pair[0]]:
                return None
            roads.append((min(pair), max(pair)))
        if len(set(roads)) != len(roads):
            return None
        if count_components(self.n, self.spec.graph, set(roads)) != \
                count_components(self.n, self.spec.graph, set()):
            return None
        return roads

    def apply_goblin_setup(self, reply) -> tuple:
        reply = reply if isinstance(reply, dict) else {}
        starts = self._nodes(reply.get("starts"), count=self.spec.n_goblins)
        roads = self._roadblocks(reply.get("roadblocks")) if reply else None
        if starts is not None:
            self.goblin_starts = starts
        if roads is not None:
            self.roadblocks = [list(r) for r in roads]
            self._blocked = set(roads)
        return starts is not None, roads is not None

    def elf_starts_view(self) -> dict:
        return {"goblin_starts": list(self.goblin_starts),
                "roadblocks": [list(r) for r in self.roadblocks],
                "carrying": self._carrying_view(), "n_elves": self.spec.n_elves,
                "default_starts": list(self.spec.default_elf_starts),
                "slow_tiles": list(self.slow_tiles)}

    def apply_elf_starts(self, reply) -> bool:
        starts = None
        if isinstance(reply, dict):
            starts = self._nodes(reply.get("starts"), count=self.spec.n_elves)
        if starts is None or any(v in self.dests for v in starts):
            return False
        self.elf_starts = starts
        return True
