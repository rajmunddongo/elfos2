"""Local stand-ins for the site's built-in bots, read off the official exports.

The site's `reference`, `heuristic` and `smart` policies are private.  Their moves
in the practice exports follow simple rules, checked against every recorded decision
(see docs/practice-benchmark.md):

  reference goblin   walk to the nearest elf that stands on a node         75,667 / 75,667
  heuristic goblin   the same, but an elf on a road counts at its end      53,324 / 53,324
  reference elf      walk to the nearest destination it carries              3,353 /  3,353

"Nearest" and the road taken both come from one search rooted at the unit: the heap
holds (distance, node), a node's parent is the first node that reached it at its final
distance, the target is the first candidate popped, and the move is the first road of
the tree path.  A unit never targets a node it already stands on.

The smart elf walks to a destination it carries on every move, the nearest one 93% of
the time; `RusherElf` with the smart elf's recorded draft approximates it.  The smart
goblin is not cloned: no simple rule fits it.

Each clone replays a recorded draft when given one and the default draft otherwise.
"""
from __future__ import annotations

import heapq


class _Clone:
    name = "clone"

    def __init__(self, draft: dict | None = None):
        self.draft = draft or {}
        self.static = None
        self.side = None
        self.adj = None
        self._trees: dict = {}

    # ------------------------------------------------------------------ protocol
    def handle(self, m):
        t = m.get("type")
        if t == "init":
            self.static = m["static"]
            self.side = self.static["side"]
            return {"type": "ready", "name": self.name}
        if t == "loadout":
            load = self.draft.get("loadout")
            if load is None:
                gids = sorted(int(g) for g in m["view"]["gift_ids"])
                n = m["view"]["n_elves"]
                load = [gids[i::n] for i in range(n)]
            return {"type": "loadout", "loadout": {str(i): list(g) for i, g in enumerate(load)}}
        if t == "slow_tiles":
            return {"type": "slow_tiles", "tiles": list(self.draft.get("tiles", []))}
        if t == "goblin_setup":
            return {"type": "goblin_setup",
                    "starts": list(self.draft.get("starts", m["view"]["default_starts"])),
                    "roadblocks": [list(r) for r in self.draft.get("roadblocks", [])]}
        if t == "elf_starts":
            return {"type": "elf_starts",
                    "starts": list(self.draft.get("starts", m["view"]["default_starts"]))}
        if t == "obs":
            obs = m["obs"]
            if self.adj is None:
                self._build(obs)
            return {"type": "action", "tick": obs["tick"], "moves": self.moves(obs)}
        return None

    # ------------------------------------------------------------------ graph
    def _build(self, obs) -> None:
        st = self.static
        slow = set(obs.get("slow_tiles") or [])
        ticks = st.get("slow_ticks", 0)
        blocked = set()
        if self.side == "elf":
            blocked = {(min(u, v), max(u, v)) for u, v in obs.get("roadblocks") or []}
        self.adj = [[] for _ in range(st["n_nodes"])]
        for us, nb in st["graph"].items():
            u = int(us)
            for vs, w in nb.items():
                v = int(vs)
                if (min(u, v), max(u, v)) in blocked:
                    continue
                if u in slow or v in slow:
                    w = max(w, ticks)
                self.adj[u].append((v, w))

    def _tree(self, src: int):
        """(distance, parent) lists of the search rooted at src; -1 where unreachable."""
        tree = self._trees.get(src)
        if tree is None:
            n = len(self.adj)
            dist = [-1] * n
            par = [-1] * n
            done = [False] * n
            dist[src] = 0
            heap = [(0, src)]
            while heap:
                d, u = heapq.heappop(heap)
                if done[u]:
                    continue
                done[u] = True
                for v, w in self.adj[u]:
                    nd = d + w
                    if dist[v] < 0 or nd < dist[v]:
                        dist[v] = nd
                        par[v] = u
                        heapq.heappush(heap, (nd, v))
            tree = self._trees[src] = (dist, par)
        return tree

    def _step(self, src: int, candidates):
        """First road toward the nearest candidate node away from src, or None."""
        dist, par = self._tree(src)
        best = None
        for v in candidates:
            if dist[v] > 0 and (best is None or (dist[v], v) < (dist[best], best)):
                best = v
        if best is None:
            return None
        while par[best] != src:
            best = par[best]
        return best

    def moves(self, obs):
        raise NotImplementedError


class ReferenceGoblin(_Clone):
    """Walks to the nearest elf standing on a node; elves on roads do not exist for it."""
    name = "reference-clone"

    def targets(self, obs, node):
        return [e["node"] for e in obs["elves"] if e["node"] is not None], None

    def moves(self, obs):
        out = []
        for u in obs["my"]:
            node = u["node"]
            if node is None or not u["legal_targets"]:
                out.append(None)
                continue
            cands, forced = self.targets(obs, node)
            out.append(forced if forced is not None else self._step(node, cands))
        return out


class HeuristicGoblin(ReferenceGoblin):
    """An elf on a road counts at the road's end; one walking in is met on its road."""
    name = "heuristic-clone"

    def targets(self, obs, node):
        cands = []
        for e in obs["elves"]:
            if e["node"] is not None:
                cands.append(e["node"])
                continue
            tr = e["transit"]
            if tr["to"] == node and tr.get("frm") is not None:
                return cands, tr["frm"]
            cands.append(tr["to"])
        return cands, None


class RusherElf(_Clone):
    """Every loaded elf walks to the nearest destination it carries; goblins are ignored."""
    name = "rusher-clone"

    def moves(self, obs):
        dests = {int(g): d for g, d in self.static["gift_dests"].items()}
        out = []
        for u in obs["my"]:
            gifts = obs["carrying"].get(str(u["idx"]), [])
            if u["node"] is None or not gifts or not u["legal_targets"]:
                out.append(None)
                continue
            out.append(self._step(u["node"], [dests[g] for g in gifts]))
        return out
