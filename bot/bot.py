#!/usr/bin/env python3
"""Sleigh & Seek bot, team DROP-TABLE.

One JSON message per line on stdin, one JSON reply per line on stdout, debug on stderr.
The same file plays both sides.  Python 3.10+, standard library only.

Layout of this file:
  1. constants and small helpers
  2. fallbacks: the starter kit's answers, used whenever a real decision fails
  3. Bot: one method per protocol message
  4. main: the stdin/stdout loop
"""
import heapq
import json
import os
import random
import sys
import time
import traceback

NAME = "DROP-TABLE"
DRAFT_BUDGET = 3.5       # seconds of thinking per draft step (the limit is 5)
TICK_BUDGET = 0.055      # seconds of thinking per move (the limit is 0.1)


def log(*args):
    print(*args, file=sys.stderr, flush=True)


def as_int(x):
    """An int, or a float holding a whole number; anything else is None."""
    if isinstance(x, bool):
        return None
    if isinstance(x, int):
        return x
    if isinstance(x, float) and x == int(x):
        return int(x)
    return None


def _or(value, default):
    return default if value is None else value


# --------------------------------------------------------------------------- graphs and distances
INF = 65535              # "unreachable" in every distance table (fits array('H'))


def build_adj(n, graph, slow, slow_ticks, blocked=frozenset()):
    """adj[u] = [(v, ticks), ...] sorted by v.

    `graph` is init's {node: {node: weight}} (keys may be strings).  A road touching a node
    in `slow` takes max(weight, slow_ticks).  Roads in `blocked` (as (low, high) pairs) are
    left out: that is the map the Elves walk on.
    """
    adj = [[] for _ in range(n)]
    for us, nbrs in graph.items():
        u = int(us)
        for vs, w in nbrs.items():
            v = int(vs)
            if ((u, v) if u < v else (v, u)) in blocked:
                continue
            if u in slow or v in slow:
                w = max(w, slow_ticks)
            adj[u].append((v, w))
    for row in adj:
        row.sort()
    return adj


def dial_row(adj, src):
    """Distances from one node (bucket search).  A plain list, INF where unreachable."""
    dist = [INF] * len(adj)
    dist[src] = 0
    buckets = {0: [src]}
    d = 0
    last = 0
    while d <= last:
        bucket = buckets.pop(d, None)
        if bucket:
            for u in bucket:
                if dist[u] != d:
                    continue
                for v, w in adj[u]:
                    nd = d + w
                    if nd < dist[v]:
                        dist[v] = nd
                        if nd in buckets:
                            buckets[nd].append(v)
                        else:
                            buckets[nd] = [v]
                            if nd > last:
                                last = nd
        d += 1
    return dist


class Apsp:
    """All-pairs distances by a breadth-first search from every node at once.

    Each node holds one big integer with one bit per source.  `ring[t % m][v]` has the bit
    of every source that first reached v at time t; a source reaches v at time t when it
    reached a neighbour u at time t - weight(u, v).  The distance t is recorded in binary:
    `planes[j][v]` collects the sources whose distance to v has bit j set.  At the end the
    planes are unpacked into one array('H') row per node.  `run` can stop and resume.
    """

    def __init__(self, n, adj):
        self.n = n
        self.rows = None
        self.m = max((w for row in adj for _, w in row), default=1) + 1
        self.by_weight = []                   # per node: [(weight, (neighbours...)), ...]
        for row in adj:
            groups = {}
            for u, w in row:
                groups.setdefault(w, []).append(u)
            self.by_weight.append([(w, tuple(us)) for w, us in sorted(groups.items())])
        self.full = (1 << n) - 1
        self.active = list(range(n))          # nodes some source has not reached yet
        self.reached = [1 << v for v in range(n)]
        self.ring = [None] * self.m           # None marks a time with nothing new
        self.ring[0] = list(self.reached)
        self.planes = []
        self.t = 0
        self.idle = 0
        self.left = n * n - n                 # pairs not reached yet

    def run(self, deadline):
        """Work until `deadline` (a time.perf_counter() value).  True once `rows` is ready."""
        if self.rows is not None:
            return True
        n, m, ring, reached, planes = self.n, self.m, self.ring, self.reached, self.planes
        by_weight = self.by_weight
        clock = time.perf_counter
        while self.left > 0 and self.idle < m:
            if clock() >= deadline:
                return False
            t = self.t + 1
            while t >> len(planes):
                planes.append([0] * n)
            mine = [planes[j] for j in range(len(planes)) if (t >> j) & 1]
            lag = [None] * m
            for w in range(1, m):
                lag[w] = ring[(t - w) % m]
            new = [0] * n
            found = 0
            if not t & 15:                    # now and then, forget the nodes that are complete
                full = self.full
                self.active = [v for v in self.active if reached[v] != full]
            for v in self.active:
                seen = reached[v]
                union = seen
                for w, us in by_weight[v]:
                    front = lag[w]
                    if front is not None:
                        for u in us:
                            union |= front[u]
                if union != seen:
                    fresh = union ^ seen
                    reached[v] = union
                    new[v] = fresh
                    for plane in mine:
                        plane[v] |= fresh
                    found += fresh.bit_count()
            self.t = t
            if found:
                ring[t % m] = new
                self.left -= found
                self.idle = 0
            else:
                ring[t % m] = None
                self.idle += 1
        self._finish()
        return True

    def _finish(self):
        from array import array
        n = self.n
        to_bytes = bytes.maketrans(b"01", b"\x00\x01")
        rows = []
        for v in range(n):
            low = high = 0
            for j, plane in enumerate(self.planes):
                mask = plane[v]
                if mask:
                    # one byte per source, 1 where this bit of the distance is set
                    digits = int.from_bytes(bin(mask)[2:].encode().translate(to_bytes)[::-1], "little")
                    if j < 8:
                        low |= digits << j
                    else:
                        high |= digits << (j - 8)
            raw = bytearray(2 * n)
            raw[0::2] = low.to_bytes(n, "little")
            raw[1::2] = high.to_bytes(n, "little")
            row = array("H")
            row.frombytes(bytes(raw))
            if sys.byteorder != "little":
                row.byteswap()
            rows.append(row)
        if self.left > 0:                     # some pairs are not connected at all
            for v in range(n):
                seen = self.reached[v]
                row = rows[v]
                for s in range(n):
                    if not (seen >> s) & 1:
                        row[s] = INF
        self.rows = rows
        self.ring = self.planes = self.reached = self.by_weight = self.active = None


class Rows:
    """rows[u][v]: the distance table of one map.

    Reads the finished all-pairs table when there is one.  Until then each row asked for is
    searched from its node and kept, so everything still works, only slower.
    """

    def __init__(self, adj, apsp=None):
        self.adj = adj
        self.apsp = apsp
        self.cache = {}

    def __getitem__(self, u):
        if self.apsp is not None and self.apsp.rows is not None:
            return self.apsp.rows[u]
        row = self.cache.get(u)
        if row is None:
            row = self.cache[u] = dial_row(self.adj, u)
        return row

    @property
    def complete(self):
        return self.apsp is not None and self.apsp.rows is not None

    def work(self, deadline):
        """Spend time until `deadline` on the full table.  True when it is finished."""
        if self.apsp is None:
            return False
        done = self.apsp.run(deadline)
        if done:
            self.cache = {}
        return done


# --------------------------------------------------------------------------- goblin draft
def choose_goblin_starts(n, DG, k, deadline, rng):
    """k start nodes spread so that no node is far from every goblin.

    Farthest-point selection, then a few rounds of moving each goblin to the middle of the
    area it is nearest to.  Tiles cut off from the map are ignored.
    """
    clock = time.perf_counter
    reach = []
    for base in range(min(n, 8)):                      # skip a base that sits on a cut-off tile
        row = DG[base]
        part = [v for v in range(n) if row[v] < INF]
        if len(part) > len(reach):
            reach = part
        if 2 * len(reach) > n:
            break
    row = DG[reach[0]]
    first = max(reach, key=lambda v: (row[v], -v))      # a far corner of the map
    centers = [first]
    near = list(DG[first])
    while len(centers) < min(k, len(reach)):
        nxt = max(reach, key=lambda v: (near[v], -v))
        if near[nxt] == 0:
            break
        centers.append(nxt)
        row = DG[nxt]
        for v in reach:
            if row[v] < near[v]:
                near[v] = row[v]
    for _ in range(8):
        if clock() >= deadline:
            break
        rows = [DG[c] for c in centers]
        areas = [[] for _ in centers]
        for v in reach:
            best_i = 0
            best_d = rows[0][v]
            for i in range(1, len(rows)):
                d = rows[i][v]
                if d < best_d:
                    best_d = d
                    best_i = i
            areas[best_i].append(v)
        moved = False
        for i, area in enumerate(areas):
            if not area:
                continue
            row = rows[i]
            best, best_key = centers[i], (max(row[v] for v in area), sum(row[v] for v in area))
            for c in (area if len(area) <= 48 else rng.sample(area, 48)):
                if clock() >= deadline:
                    break
                row = DG[c]
                key = (max(row[v] for v in area), sum(row[v] for v in area))
                if key < best_key:
                    best, best_key = c, key
            if best != centers[i]:
                centers[i] = best
                moved = True
        if not moved:
            break
    return [centers[i % len(centers)] for i in range(k)]


def alt_distance(adj, u, v, blocked):
    """Ticks from u to v without the road u-v and without `blocked` roads; INF if none."""
    dist = {u: 0}
    heap = [(0, u)]
    while heap:
        d, x = heapq.heappop(heap)
        if x == v:
            return d
        if d > dist[x]:
            continue
        for y, w in adj[x]:
            if x == u and y == v:
                continue
            if blocked and ((x, y) if x < y else (y, x)) in blocked:
                continue
            nd = d + w
            if nd < dist.get(y, INF):
                dist[y] = nd
                heapq.heappush(heap, (nd, y))
    return INF


MIN_DETOUR = 4           # a roadblock must cost the Elves at least this many extra ticks
DETOUR_CAP = 60          # beyond this a longer detour is not worth more
TRAFFIC_PAIRS = 120      # sampled node pairs used to estimate how busy a road is


def choose_roadblocks(n, adj, DG, budget, deadline, rng):
    """Up to `budget` roads to close for the Elves, as (low, high) pairs.

    Score = share of sampled shortest paths that use the road, times the detour closing it
    forces.  Taken greedily; a road is skipped when closing it would cut the map in two.
    Needs the finished distance table: without it there are no roadblocks.
    """
    clock = time.perf_counter
    if budget <= 0 or not DG.complete or clock() >= deadline:
        return []
    row0 = DG[max(range(n), key=lambda v: len(adj[v]))]
    reach = [v for v in range(n) if row0[v] < INF]
    if len(reach) < 3:
        return []
    pairs = []
    for _ in range(TRAFFIC_PAIRS):
        a, b = rng.sample(reach, 2)
        pairs.append((a, b, DG[a][b]))
    cands = []
    for u in reach:
        ru = DG[u]
        for v, w in adj[u]:
            if v < u:
                continue
            rv = DG[v]
            # a quick upper bound on the detour: around through another neighbour of u or v
            bound = INF
            for x, wx in adj[v]:
                if x != u and ru[x] < w + rv[x] and ru[x] + wx < bound:
                    bound = ru[x] + wx
            for y, wy in adj[u]:
                if y != v and rv[y] < w + ru[y] and rv[y] + wy < bound:
                    bound = rv[y] + wy
            detour = min(bound - w, DETOUR_CAP)
            if detour < MIN_DETOUR:
                continue
            used = 0
            for a, b, d in pairs:
                if ru[a] + w + rv[b] == d or rv[a] + w + ru[b] == d:
                    used += 1
            cands.append(((used / TRAFFIC_PAIRS + 0.002) * detour, u, v, w))
        if clock() >= deadline:
            return []
    cands.sort(key=lambda c: (-c[0], c[1], c[2]))
    blocked = set()
    out = []
    for _, u, v, w in cands:
        if len(out) >= budget or clock() >= deadline:
            break
        alt = alt_distance(adj, u, v, blocked)          # in the map as closed so far
        if alt >= INF or alt - w < MIN_DETOUR:
            continue                                     # the only way left, or no real detour
        blocked.add((u, v))
        out.append((u, v))
    return out


# --------------------------------------------------------------------------- elf draft
BALANCE = 1.15           # no elf carries more than this share of an even split


def plan_loadout(n_elves, gift_dests, D):
    """{elf: [gift ids]}: who carries what, and in which order.

    Several elves get compact areas of about the same size.  Within an elf the gifts that
    cost most to deliver (snowed-in or lonely houses) come first, because a catch always
    takes the first gift: the Goblins then destroy what was least likely to arrive anyway.
    """
    plan = {e: [] for e in range(n_elves)}
    gids = sorted(gift_dests)
    if not gids:
        return plan
    row = {g: D[gift_dests[g]] for g in gids}

    def dist(a, b):
        return row[a][gift_dests[b]]

    k = min(n_elves, len(gids))
    if k <= 1:
        groups = [list(gids)]
    else:
        first = max(gids, key=lambda g: (dist(gids[0], g), -g))
        seeds = [first]
        near = {g: dist(first, g) for g in gids}
        while len(seeds) < k:
            nxt = max(gids, key=lambda g: (near[g], -g))
            seeds.append(nxt)
            for g in gids:
                d = dist(nxt, g)
                if d < near[g]:
                    near[g] = d
        cap = -(-len(gids) * BALANCE // k)                 # ceiling
        groups = []
        for _ in range(4):
            groups = [[] for _ in seeds]
            for g in gids:
                groups[min(range(k), key=lambda i: (dist(seeds[i], g), i))].append(g)
            for _ in range(len(gids)):                      # even the sizes out
                big = max(range(k), key=lambda i: len(groups[i]))
                if len(groups[big]) <= cap:
                    break
                g, j = min(((g, j) for g in groups[big] for j in range(k)
                            if j != big and len(groups[j]) < cap),
                           key=lambda gj: (dist(seeds[gj[1]], gj[0]) - dist(seeds[big], gj[0]), gj))
                groups[big].remove(g)
                groups[j].append(g)
            middles = [min(grp, key=lambda g: (sum(dist(g, h) for h in grp), g)) if grp else seeds[i]
                       for i, grp in enumerate(groups)]
            if middles == seeds:
                break
            seeds = middles
    for e, group in enumerate(groups):
        if len(group) > 1:
            hard = {}
            for g in group:
                two = sorted(dist(g, h) for h in group if h != g)[:2]
                hard[g] = sum(two) / len(two)
            group = sorted(group, key=lambda g: (-hard[g], g))
        plan[e] = list(group)
    return plan


def choose_elf_starts(n, carrying, gift_dests, DE, DG, goblin_starts, forbidden, deadline):
    """One start node per elf, chosen after the Goblins' starts are known.

    A gift at d is certain to arrive if the elf gets there two ticks before any goblin can.
    Each node is scored by the gifts it could deliver that way; the best few are checked
    with a nearest-first tour and the one that delivers most wins.
    """
    clock = time.perf_counter
    reach = [INF] * n                                       # ticks until a goblin can be there
    for g in sorted(set(int(x) for x in goblin_starts)):
        row = DG[g]
        for v in range(n):
            if row[v] < reach[v]:
                reach[v] = row[v]
    free = [v for v in range(n) if v not in forbidden]
    allowed = [v for v in free if 3 <= reach[v] < INF] or [v for v in free if reach[v] >= 1] or free
    fallback = max(allowed, key=lambda v: (reach[v] if reach[v] < INF else -1, -v))
    starts = []
    for e in sorted(carrying):
        dests = [gift_dests[g] for g in carrying[e] if g in gift_dests]
        if not dests or clock() >= deadline:
            starts.append(fallback)
            continue
        safe = [0.0] * n
        close = [0.0] * n
        rows = {}
        for d in dests:
            if clock() >= deadline:
                break
            row = rows[d] = DE[d]
            limit = reach[d] - 2
            for v in allowed:
                x = row[v]
                if x < INF:
                    gain = 1.0 / (2 + x)
                    close[v] += gain
                    if x <= limit:
                        safe[v] += gain
        best = max(allowed, key=lambda v: (safe[v], close[v], -v))
        best_value = None
        for s in heapq.nlargest(12, allowed, key=lambda v: (safe[v], close[v], -v)):
            if clock() >= deadline:
                break
            t, pos, count = 0, s, 0
            left = set(rows)
            while left:
                nxt, step = None, INF
                for d in left:
                    x = rows[d][pos]
                    if x < step and t + x + 2 <= reach[d]:
                        nxt, step = d, x
                if nxt is None:
                    break
                t += step
                pos = nxt
                count += 1
                left.discard(nxt)
            value = (count, -t, close[s])
            if best_value is None or value > best_value:
                best, best_value = s, value
        starts.append(best)
    return starts


# --------------------------------------------------------------------------- fallbacks
def fallback_moves(obs):
    """The starter kit's move: the first legal target, or stay."""
    moves = []
    for unit in obs.get("my") or []:
        targets = unit.get("legal_targets") if isinstance(unit, dict) else None
        moves.append(targets[0] if targets else None)
    return moves


def fallback_reply(msg, last_tick=-1):
    """A legal answer built from the message alone.  None for messages that need no answer."""
    kind = msg.get("type")
    view = msg.get("view") if isinstance(msg.get("view"), dict) else {}
    if kind == "init":
        return {"type": "ready", "name": NAME}
    if kind == "loadout":
        gids = sorted(g for g in (as_int(x) for x in view.get("gift_ids") or []) if g is not None)
        n = max(1, as_int(view.get("n_elves")) or 1)
        return {"type": "loadout", "loadout": {str(i): gids[i::n] for i in range(n)}}
    if kind == "slow_tiles":
        return {"type": "slow_tiles", "tiles": []}
    if kind == "goblin_setup":
        return {"type": "goblin_setup", "starts": list(view.get("default_starts") or []),
                "roadblocks": []}
    if kind == "elf_starts":
        return {"type": "elf_starts", "starts": list(view.get("default_starts") or [])}
    if kind == "obs":
        obs = msg.get("obs") if isinstance(msg.get("obs"), dict) else {}
        tick = as_int(obs.get("tick"))
        if tick is None:
            tick = last_tick + 1
        return {"type": "action", "tick": tick, "moves": fallback_moves(obs)}
    return None


# --------------------------------------------------------------------------- the bot
class Bot:
    def __init__(self):
        self.static = {}
        self.side = None
        self.last_tick = -1
        self.started = 0.0

    # ---- protocol
    def handle(self, msg):
        """The reply to one protocol message, or None when it needs none."""
        if not isinstance(msg, dict):
            return None
        kind = msg.get("type")
        self.started = time.perf_counter()
        try:
            if kind == "init":
                self._on_init(msg["static"])
                return {"type": "ready", "name": NAME}
            if kind == "loadout":
                return {"type": "loadout", "loadout": self._loadout(msg["view"])}
            if kind == "slow_tiles":
                return {"type": "slow_tiles", "tiles": self._slow_tiles(msg["view"])}
            if kind == "goblin_setup":
                starts, roadblocks = self._goblin_setup(msg["view"])
                return {"type": "goblin_setup", "starts": starts, "roadblocks": roadblocks}
            if kind == "elf_starts":
                return {"type": "elf_starts", "starts": self._elf_starts(msg["view"])}
            if kind == "obs":
                return self._act(msg["obs"])
        except Exception:                                   # never forfeit on our own bug
            log("decision failed on %r:\n%s" % (kind, traceback.format_exc(limit=6)))
        return self.quick_reply(msg)

    def quick_reply(self, msg):
        """The fallback answer, also used for observations that are already stale."""
        try:
            reply = fallback_reply(msg, self.last_tick)
        except Exception:
            reply = {"type": "action", "tick": self.last_tick + 1, "moves": []} \
                if msg.get("type") == "obs" else None
        if reply is not None and reply["type"] == "action":
            self.last_tick = reply["tick"]
        return reply

    def _act(self, obs):
        tick = as_int(obs["tick"])
        if tick is None:
            raise ValueError("obs without an integer tick")
        my = obs["my"]
        if self.side == "elf":
            moves = self._elf_moves(obs)
        elif self.side == "goblin":
            moves = self._goblin_moves(obs)
        else:
            moves = fallback_moves(obs)
        if len(moves) != len(my):
            raise ValueError("one move per unit expected")
        clean = [m if m is not None and m in unit["legal_targets"] else None
                 for unit, m in zip(my, moves)]
        self.last_tick = tick
        return {"type": "action", "tick": tick, "moves": clean}

    # ---- start-up and draft
    def _on_init(self, static):
        self.static = static
        self.side = static.get("side")
        self.n = int(static["n_nodes"])
        self.graph = static["graph"]
        self.slow_ticks = as_int(static.get("slow_ticks")) or 0
        self.destroy_ticks = _or(as_int(static.get("destroy_ticks")), 3)
        self.max_dwell = _or(as_int(static.get("goblin_max_dwell")), 3)
        self.t_max = _or(as_int(static.get("t_max")), 10 ** 9)
        self.gift_dests = {int(g): int(d) for g, d in (static.get("gift_dests") or {}).items()}
        self.rng = random.Random(20261130)
        self.slow = None          # slow tiles, once known
        self.blocked = None       # roadblocks, once known
        self.adjG = self.adjE = None
        self.DG = self.DE = None  # distance tables: goblins' map, elves' map

    def _set_slow(self, tiles):
        """The slow tiles are known: build the map everyone walks on."""
        slow = frozenset(int(t) for t in tiles or [])
        if self.DG is not None and slow == self.slow:
            return
        self.slow = slow
        self.adjG = build_adj(self.n, self.graph, slow, self.slow_ticks)
        self.DG = Rows(self.adjG, Apsp(self.n, self.adjG))
        self.blocked = None
        self.adjE = self.DE = None

    def _set_blocked(self, roads):
        """The roadblocks are known: build the map the Elves walk on."""
        blocked = frozenset((min(int(u), int(v)), max(int(u), int(v))) for u, v in roads or [])
        if self.DE is not None and blocked == self.blocked:
            return
        self.blocked = blocked
        if blocked:
            self.adjE = build_adj(self.n, self.graph, self.slow, self.slow_ticks, blocked)
            self.DE = Rows(self.adjE, Apsp(self.n, self.adjE))
        else:
            self.adjE, self.DE = self.adjG, self.DG       # the same map: one table serves both

    def _loadout(self, view):
        gids = [int(g) for g in view["gift_ids"]]
        self._set_slow([])                                  # we place no slow tiles: the real map
        self.DG.work(self.started + DRAFT_BUDGET - 1.0)
        plan = plan_loadout(int(view["n_elves"]), {g: self.gift_dests[g] for g in gids}, self.DG)
        return {str(e): gifts for e, gifts in plan.items()}

    def _slow_tiles(self, view):
        if self.DG is None:
            self._set_slow([])
        self.DG.work(self.started + DRAFT_BUDGET)           # the step's time goes to the table
        return []

    def _goblin_setup(self, view):
        clock = time.perf_counter
        deadline = self.started + DRAFT_BUDGET
        self._set_slow(view.get("slow_tiles"))
        self.DG.work(self.started + 0.6 * DRAFT_BUDGET)
        k = as_int(view.get("n_goblins")) or len(view["default_starts"])
        starts = choose_goblin_starts(self.n, self.DG, k, min(deadline, clock() + 0.4), self.rng)
        budget = as_int(view.get("n_roadblocks")) or 0
        blocks = choose_roadblocks(self.n, self.adjG, self.DG, budget,
                                   min(deadline, clock() + 0.6), self.rng)
        self._set_blocked(blocks)
        self.DE.work(deadline)                            # what is left goes to the Elves' table
        return starts, [list(b) for b in blocks]

    def _elf_starts(self, view):
        deadline = self.started + DRAFT_BUDGET
        self._set_slow(view.get("slow_tiles"))              # as the engine has them
        self._set_blocked(view.get("roadblocks"))
        self.DG.work(self.started + 0.45 * DRAFT_BUDGET)
        self.DE.work(self.started + 0.85 * DRAFT_BUDGET)
        carrying = {int(e): [int(g) for g in gifts] for e, gifts in view["carrying"].items()}
        for e in range(as_int(view.get("n_elves")) or 0):
            carrying.setdefault(e, [])
        starts = choose_elf_starts(self.n, carrying, self.gift_dests, self.DE, self.DG,
                                   view.get("goblin_starts") or [], set(self.gift_dests.values()),
                                   deadline)
        if len(starts) != len(view["default_starts"]):
            raise ValueError("one start per elf expected")
        return starts

    # ---- every tick
    def _elf_moves(self, obs):
        return fallback_moves(obs)

    def _goblin_moves(self, obs):
        return fallback_moves(obs)


# --------------------------------------------------------------------------- main loop
def main():
    bot = Bot()
    fd = sys.stdin.fileno()
    out = sys.stdout
    try:
        import select
    except ImportError:                                      # pragma: no cover
        select = None
    can_poll = select is not None
    buf = b""
    pending = []
    while True:
        if not pending:
            chunk = os.read(fd, 1 << 16)
            if not chunk:
                break
            buf += chunk
            parts = buf.split(b"\n")
            buf = parts.pop()
            pending.extend(parts)
            continue
        raw = pending.pop(0).strip()
        if not raw:
            continue
        try:
            msg = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(msg, dict):
            continue
        kind = msg.get("type")
        if kind == "obs" and can_poll:
            # pull in whatever is already waiting, so a backlog of observations is visible
            try:
                while select.select([fd], [], [], 0)[0]:
                    chunk = os.read(fd, 1 << 16)
                    if not chunk:
                        break
                    buf += chunk
                    parts = buf.split(b"\n")
                    buf = parts.pop()
                    pending.extend(parts)
            except (OSError, ValueError):
                can_poll = False                             # e.g. Windows pipes: just skip this
        stale = kind == "obs" and any(b'"obs"' in line for line in pending)
        reply = bot.quick_reply(msg) if stale else bot.handle(msg)
        if reply is not None:
            out.write(json.dumps(reply, separators=(",", ":")) + "\n")
            out.flush()
        if kind == "game_over":
            break


if __name__ == "__main__":
    main()
