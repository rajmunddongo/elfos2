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
    if isinstance(x, float) and x.is_integer():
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
        # The site's catch order is independent of loadout and all draft choices.
        self.rng = random.Random(spec.seed ^ 0x51ED2701)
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
        rng = random.Random((self.spec.seed << 1) ^ 0x9E3779B1)
        order = sorted(self.spec.gift_dests)
        rng.shuffle(order)
        return {e: sorted(order[e::self.spec.n_elves]) for e in range(self.spec.n_elves)}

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

    # ------------------------------------------------------------------ ticks
    def _ensure_units(self) -> None:
        if self._units_ready:
            return
        self._units_ready = True
        s = self.spec
        self.elves = [{"node": v, "transit": None} for v in self.elf_starts]
        self.goblins = [{"node": v, "transit": None, "destroy_timer": 0, "dwell": 0, "gift": None}
                        for v in self.goblin_starts]
        self.status = {g: "carried" for g in s.gift_dests}
        self.owner = {g: e for e, gifts in self.carrying.items() for g in gifts}
        self.score = 0
        self._nbrs = {u: sorted(nb) for u, nb in s.graph.items()}
        self._open = {u: [v for v in nb if ((u, v) if u < v else (v, u)) not in self._blocked]
                      for u, nb in self._nbrs.items()}
        self._catch_order = list(range(s.n_goblins))
        self.rng.shuffle(self._catch_order)
        self._deliver_on_nodes()
        # The authoritative setup leaves done=False; even an all-delivered
        # initial loadout gets its end check after the first tick.

    def _deliver_on_nodes(self) -> None:
        """The site delivers owned gifts on occupied nodes, including at setup."""
        for i, e in enumerate(self.elves):
            if e["node"] is not None:
                for gid in list(self.carrying[i]):
                    if self.spec.gift_dests[gid] == e["node"]:
                        self.carrying[i].remove(gid)
                        self.status[gid] = "delivered"
                        self.score += 1

    def _check_done(self) -> None:
        if self.tick >= self.spec.t_max or \
                not any(st in ("carried", "destroying") for st in self.status.values()):
            self.done = True

    def obs_for(self, side: str) -> dict:
        self._ensure_units()
        is_elf = side == "elf"
        elves = []
        for i, e in enumerate(self.elves):
            row = {"idx": i, "node": e["node"],
                   "transit": dict(e["transit"]) if e["transit"] else None}
            if is_elf:
                row["carry_count"] = len(self.carrying[i])
            elves.append(row)
        goblins = [{"idx": j, "node": g["node"],
                    "transit": dict(g["transit"]) if g["transit"] else None,
                    "destroy_timer": g["destroy_timer"], "dwell": g["dwell"]}
                   for j, g in enumerate(self.goblins)]
        gifts = []
        for gid in sorted(self.status):
            row = {"gid": gid, "status": self.status[gid]}
            if is_elf:
                row["dest"] = self.spec.gift_dests[gid]
                row["owner"] = self.owner[gid]
            gifts.append(row)
        units = self.elves if is_elf else self.goblins
        legal = self._open if is_elf else self._nbrs
        my = [{"idx": i, "node": u["node"],
               "transit": dict(u["transit"]) if u["transit"] else None,
               "legal_targets": list(legal[u["node"]]) if u["node"] is not None else []}
              for i, u in enumerate(units)]
        obs = {"tick": self.tick, "score": self.score,
               "roadblocks": [list(r) for r in self.roadblocks],
               "elves": elves, "goblins": goblins, "gifts": gifts, "my": my,
               "slow_tiles": list(self.slow_tiles)}
        if is_elf:
            obs["carrying"] = self._carrying_view()
        return obs

    @staticmethod
    def parse_moves(action, n_units: int):
        """One entry per unit, each a whole number or None; otherwise None (everyone stays)."""
        if not isinstance(action, dict):
            return None
        moves = action.get("moves")
        if not isinstance(moves, list) or len(moves) != n_units:
            return None
        out = []
        for m in moves:
            if m is None:
                out.append(None)
                continue
            v = as_int(m)
            if v is None:
                return None
            out.append(v)
        return out

    def _depart(self, unit: dict, to: int) -> None:
        frm = unit["node"]
        unit["transit"] = {"frm": frm, "to": to, "progress": 0, "weight": self.weight(frm, to)}
        unit["node"] = None

    def step(self, elf_action, goblin_action) -> None:
        self._ensure_units()
        if self.done:
            return
        s = self.spec
        em = self.parse_moves(elf_action, s.n_elves)
        gm = self.parse_moves(goblin_action, s.n_goblins)
        e_start = [e["node"] for e in self.elves]
        g_start = [g["node"] for g in self.goblins]
        g_busy = [g["destroy_timer"] > 0 for g in self.goblins]

        # 1. units standing on a node move or stay
        for i, e in enumerate(self.elves):
            if e["node"] is not None and em is not None and em[i] in self._open[e["node"]]:
                self._depart(e, em[i])
        for j, g in enumerate(self.goblins):
            if g["node"] is None or g_busy[j]:
                continue
            to = gm[j] if gm is not None else None
            if to not in self._nbrs[g["node"]]:
                to = None
                if g["dwell"] >= s.goblin_max_dwell and self._nbrs[g["node"]]:
                    to = self._nbrs[g["node"]][0]      # moved on: lowest-numbered neighbour
            if to is None:
                g["dwell"] += 1
            else:
                self._depart(g, to)
                g["dwell"] = 0

        # 2. everyone on a road walks one tick
        e_road = [None] * s.n_elves
        g_road = [None] * s.n_goblins
        for units, roads in ((self.elves, e_road), (self.goblins, g_road)):
            for k, u in enumerate(units):
                t = u["transit"]
                if t is None:
                    continue
                t["progress"] += 1
                roads[k] = (t["frm"], t["to"], t["weight"], t["progress"])
                if t["progress"] >= t["weight"]:
                    u["node"] = t["to"]
                    u["transit"] = None

        # 3. All node catches precede all road catches, each in seeded order.
        e_nodes = [{e_start[i], self.elves[i]["node"]} - {None} for i in range(s.n_elves)]
        caught = set()
        for j in self._catch_order:
            g = self.goblins[j]
            if g_busy[j]:
                continue
            g_nodes = {g_start[j], g["node"]} - {None}
            for i in range(s.n_elves):
                common = g_nodes & e_nodes[i]
                if not common:
                    continue
                # Opposite one-tick swaps occupy both endpoints but are road
                # catches; the goblin may first catch another elf on a node.
                if (g_start[j] is not None and self.elves[i]["node"] == g_start[j]
                        and e_start[i] is not None and g["node"] == e_start[i]
                        and g_start[j] != g["node"]):
                    continue
                if self.carrying[i]:
                    gid = self.carrying[i].pop(0)
                    self.status[gid] = "destroying"
                    g["gift"] = gid
                    g["destroy_timer"] = s.destroy_ticks
                    g["dwell"] = 0
                    g["node"] = min(common)
                    g["transit"] = None
                    caught.add(j)
                    break

        for j in self._catch_order:
            if g_busy[j] or j in caught or g_road[j] is None:
                continue
            g = self.goblins[j]
            gf, gt, _, pg = g_road[j]
            for i, road in enumerate(e_road):
                if road is None or not self.carrying[i]:
                    continue
                ef, et, w, pe = road
                if ef == gt and et == gf and pe + pg in (w, w + 1):
                    gid = self.carrying[i].pop(0)
                    self.status[gid] = "destroying"
                    g["gift"] = gid
                    g["destroy_timer"] = s.destroy_ticks
                    g["dwell"] = 0
                    break

        # 4. deliveries on occupied nodes, after all catches
        self._deliver_on_nodes()

        # 5. destroy timers run on ticks the goblin began busy and on a node
        for j, g in enumerate(self.goblins):
            if g_busy[j] and g_start[j] is not None:
                g["destroy_timer"] -= 1
                if g["destroy_timer"] == 0:
                    self.status[g["gift"]] = "destroyed"
                    g["gift"] = None
                    g["dwell"] = 0

        self.tick += 1
        self._check_done()

    def result(self, forfeit=None) -> dict:
        self._ensure_units()
        destroyed = sum(1 for st in self.status.values() if st == "destroyed")
        score = self.score
        if forfeit == "goblin":
            score = self.spec.n_gifts - destroyed
        return {"score": score, "delivered": self.score, "destroyed": destroyed,
                "ticks": self.tick, "n_gifts": self.spec.n_gifts, "forfeit": forfeit}
