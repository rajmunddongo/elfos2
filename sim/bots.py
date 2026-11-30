"""Baseline bots for local matches.  Each is an object with handle(msg) -> reply."""
from __future__ import annotations

import heapq
import random


class StarterBot:
    """The official starter's decisions: default draft, first legal target every tick."""
    name = "starter"

    def __init__(self):
        self.static = None

    def handle(self, m):
        t = m.get("type")
        if t == "init":
            self.static = m["static"]
            return {"type": "ready", "name": self.name}
        if t == "loadout":
            gids = sorted(int(g) for g in m["view"]["gift_ids"])
            n = m["view"]["n_elves"]
            return {"type": "loadout", "loadout": {str(i): gids[i::n] for i in range(n)}}
        if t == "slow_tiles":
            return {"type": "slow_tiles", "tiles": []}
        if t == "goblin_setup":
            return {"type": "goblin_setup", "starts": m["view"]["default_starts"], "roadblocks": []}
        if t == "elf_starts":
            return {"type": "elf_starts", "starts": m["view"]["default_starts"]}
        if t == "obs":
            return {"type": "action", "tick": m["obs"]["tick"], "moves": self.moves(m["obs"])}
        return None

    def moves(self, obs):
        return [u["legal_targets"][0] if u["legal_targets"] else None for u in obs["my"]]


class RandomBot(StarterBot):
    name = "random"

    def __init__(self, seed: int = 0):
        super().__init__()
        self.rng = random.Random(seed)

    def moves(self, obs):
        return [self.rng.choice(u["legal_targets"])
                if u["legal_targets"] and self.rng.random() < 0.9 else None
                for u in obs["my"]]


class GreedyBot(StarterBot):
    """Elves walk to their nearest destination; goblins walk toward the nearest elf."""
    name = "greedy"

    def __init__(self):
        super().__init__()
        self.adj = None
        self.rows: dict = {}

    def _build(self, obs):
        st = self.static
        slow = set(obs.get("slow_tiles") or [])
        ticks = st.get("slow_ticks", 0)
        blocked = set()
        if st["side"] == "elf":
            blocked = {(min(u, v), max(u, v)) for u, v in obs.get("roadblocks") or []}
        n = st["n_nodes"]
        self.adj = [[] for _ in range(n)]
        for us, nb in st["graph"].items():
            u = int(us)
            for vs, w in nb.items():
                v = int(vs)
                if (min(u, v), max(u, v)) in blocked:
                    continue
                if u in slow or v in slow:
                    w = max(w, ticks)
                self.adj[u].append((v, w))

    def _row(self, src: int):
        row = self.rows.get(src)
        if row is None:
            row = [10 ** 9] * len(self.adj)
            row[src] = 0
            heap = [(0, src)]
            while heap:
                d, u = heapq.heappop(heap)
                if d > row[u]:
                    continue
                for v, w in self.adj[u]:
                    nd = d + w
                    if nd < row[v]:
                        row[v] = nd
                        heapq.heappush(heap, (nd, v))
            self.rows[src] = row
        return row

    def _step_toward(self, unit, row):
        node = unit["node"]
        if row[node] == 0:
            return None
        weight = dict(self.adj[node])
        best = min(unit["legal_targets"], key=lambda v: (weight.get(v, 10 ** 6) + row[v], v),
                   default=None)
        return best

    def moves(self, obs):
        if self.adj is None:
            self._build(obs)
        out = []
        if self.static["side"] == "elf":
            dests = {int(g): d for g, d in self.static["gift_dests"].items()}
            for u in obs["my"]:
                gifts = obs["carrying"].get(str(u["idx"]), [])
                if u["node"] is None or not gifts or not u["legal_targets"]:
                    out.append(None)
                    continue
                target = min((dests[g] for g in gifts), key=lambda d: (self._row(d)[u["node"]], d))
                out.append(self._step_toward(u, self._row(target)))
        else:
            targets = [e["node"] if e["node"] is not None else e["transit"]["to"]
                       for e in obs["elves"]]
            for u in obs["my"]:
                if u["node"] is None or not u["legal_targets"] or not targets:
                    out.append(None)
                    continue
                target = min(targets, key=lambda t: (self._row(t)[u["node"]], t))
                out.append(self._step_toward(u, self._row(target)))
        return out
