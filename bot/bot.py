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
import itertools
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
    if isinstance(x, float) and x.is_integer():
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
        self.part = None                      # rows unpacked so far, once the search is over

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
        return self._unpack(deadline)

    def _unpack(self, deadline):
        """Turn the planes into one array('H') row per node.  Also stops at the deadline."""
        from array import array
        n = self.n
        if self.part is None:
            self.part = []
            self.to_bytes = bytes.maketrans(b"01", b"\x00\x01")
        rows, to_bytes, planes, clock = self.part, self.to_bytes, self.planes, time.perf_counter
        while len(rows) < n:
            if not len(rows) & 7 and clock() >= deadline:
                return False
            v = len(rows)
            low = high = 0
            for j, plane in enumerate(planes):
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
            missing = self.full ^ self.reached[v]           # sources that never got here
            while missing:
                bit = missing & -missing
                row[bit.bit_length() - 1] = INF
                missing ^= bit
            rows.append(row)
        self.rows = rows
        self.ring = self.planes = self.reached = self.by_weight = self.active = self.part = None
        return True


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


# --------------------------------------------------------------------------- reading the goblins
LAMBDA = 0.6             # what one expected catch costs, in gifts
HALF_LIFE = 14.0         # a gift this many steps away is worth half a gift in hand
CHAIN_LEN = 5            # houses looked ahead along one route
SEEDS_NEAR = 4           # routes are tried from the nearest houses ...
SEEDS_SAFE = 4           # ... and from the nearest houses no goblin can reach in time
P_SAME = 0.9             # chance of a catch by a goblin that can arrive the tick we do
P_LATE = 0.5             # ... and by one that can arrive the tick after
EXIT_WEIGHT = 0.3        # how much the risk of the way out of a house counts
DETOUR_STEPS = 6.0       # steps of detour worth paying to avoid one expected catch
STALL_STEPS = 15.0       # after this many steps of dodging, any trade is taken
RECOVERY_STEPS = 30.0    # without a delivery/catch, commit to a house after this many steps
RECOVERY_WANDER_STEPS = 120.0  # hard bound on roaming without delivering or losing a gift
ROUTE_HOPS = 4          # maximum edges in a retained escape route
ROUTE_EXTRA = 2.0       # extra walking ticks, in map steps, per unchanged carrying list
ROUTE_MIN_GAIN = 0.25   # require this much improvement in risk plus travel cost
ROUTE_UNCERTAIN = False  # normal routing detours only around already committed road threats
ENDGAME_STEPS = 50.0     # this close to the end an undelivered gift is lost anyway
HARD_ENTRY_STEPS = 3.0   # a house whose shortest road in is longer than this many steps is "hard"
HARD_VALUE = 0.6         # what losing a gift for a hard house costs, next to 1.0 for any other
# A "step" is the map's own unit of time: the usual walk between neighbouring houses.

# Goblins that simply walk at the nearest elf ("chasers") are recognised by watching them.
CHASER_MIN_MOVES = 60    # moves that must fit the pattern before it is believed ...
CHASER_MIN_TICKS = 4     # ... seen over at least this many ticks
CHASER_LAMBDA = 2.0      # against chasers a catch costs more: waiting them out is free
CHASER_STALL_STEPS = 60.0


def goblin_threats(goblins, destroy_ticks):
    """Per goblin: (node it acts from, ticks until it can act, road it walks as (frm, to) or None).

    A goblin destroying a gift is busy for its timer.  One on a road acts from the road's
    end once it arrives; if it is free it also catches whoever walks that road toward it.
    """
    out = []
    for g in goblins:
        timer = g.get("destroy_timer") or 0
        road = g.get("transit")
        if road:
            left = road["weight"] - road["progress"]
            if timer > 0:
                out.append((road["to"], left + timer, None))
            else:
                out.append((road["to"], left, (road["frm"], road["to"])))
        else:
            out.append((g["node"], timer, None))
    return out


def catch_risk(D_row, gob, ticks, sure=False):
    """Expected catches at a node we stand on after `ticks` ticks.  D_row: distances from it.

    A goblin that needs a ticks to get there catches us for certain when a < ticks, very
    likely when a == ticks, perhaps when a == ticks + 1, and cannot when it needs longer.
    With `sure` every goblin that can make it counts as a catch: that is the case when we
    stand still, or commit to a long road and the goblins see where it ends.
    """
    risk = 0.0
    for node, busy in gob:
        x = busy + D_row[node] - ticks
        if x <= 1:
            risk += 1.0 if (x < 0 or sure) else (P_SAME if x == 0 else P_LATE)
    return risk


# --------------------------------------------------------------------------- goblin moves
COVER_NEAR = 100         # the nodes nearest an elf are all weighed ...
COVER_FAR = 140          # ... the rest of the map through this many samples
COVER_POWER = 0.5        # how fast a node's worth falls with its distance from the elf
KAPPA = 0.15             # pull toward the elf, per step of extra distance
SAME_NODE = 0.4          # two goblins taking the same step: worth this much less
BALANCE_STEPS = 2.0      # steps a goblin would rather walk than crowd an elf that has company
CORNER_TICKS = 3         # goblins this close to a standing elf work on cornering it
STAY_ODDS = 0.5          # how likely the elf is to stand still, next to 1.0 for each step
HEADING_FORWARD = 1.0    # direction bias disabled: it regressed against official spatial opponents
HEADING_TTL_STEPS = 2.0  # forget a direction after this many map steps without movement


def meet_plan(d, r, max_dwell):
    """Can a goblin d ticks from a node meet an elf that arrives there in r ticks?

    "go": walk there now.  "wait": it would get there too early to be allowed to stand
    until the elf comes.  None: it cannot be there in time.
    """
    if d > r + 1:
        return None
    if d < r - 1 - max_dwell:
        return "wait"
    return "go"


# --------------------------------------------------------------------------- fallbacks
def fallback_moves(obs):
    """The starter kit's move: the first legal target, or stay."""
    moves = []
    for unit in obs.get("my") or []:
        targets = unit.get("legal_targets") if isinstance(unit, dict) else None
        moves.append(as_int(targets[0]) if isinstance(targets, list) and targets else None)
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
        self.stall = {}           # elf index -> ticks in a row it only dodged
        self.elf_progress = {}    # elf -> [carry signature, last progress tick, committed house]
        self.elf_motion = {}      # observed arrivals, standing time and target progress
        self.elf_routes = {}      # short detours retained until their rejoin node
        self.elf_detours = {}     # extra ticks spent since the carrying list changed
        self.scale = None         # ticks per step on this map, measured on the first move
        self.gamma = 0.97
        self.catch_cost = LAMBDA  # what one expected catch costs, against these goblins
        self.stall_steps = STALL_STEPS
        # what the elves learn by watching the goblins
        self.chaser = None        # "road" / "node": they walk at the nearest elf (see _chaser_watch)
        self.chaser_exact = False # ... and take exactly the roads the built-in bots take
        self.chaser_dead = set()  # patterns ruled out for this half
        self.chaser_fit = {"road": 0, "node": 0}
        self.chaser_off = {"road": 0, "node": 0}    # fitting moves by another shortest road
        self.chaser_ticks = 0
        self.cw_prev = None       # last tick's (tick, elves, goblins)
        self.hop_memo = {}
        # what the goblins learn by watching
        self.prev_elves = None    # last tick's elves, by index
        self.prev_score = 0
        self.watch_tick = -1
        self.elf_headings = {}
        self.heading_spatial = len({w for row in self.graph.values() for w in row.values()}) > 3
        self.expect = []          # (goblin, elf): catches ordered last tick
        self.fruitless = {}       # elf -> catches in a row that took nothing
        self.empty = set()        # elves that carry nothing
        self.not_dest = {}        # elf -> nodes it visited without delivering
        self.delivered_at = set() # nodes where a gift was delivered
        self.gscale = None
        self.taken = {}
        self.decided = []

    def _ensure_maps(self, obs):
        """Maps from what the obs reports, in case a draft step was missed or overruled."""
        tiles = obs.get("slow_tiles")
        if tiles is not None or self.DG is None:
            self._set_slow(tiles if tiles is not None else (self.slow or ()))
        roads = obs.get("roadblocks")
        if roads is not None or self.DE is None:
            self._set_blocked(roads if roads is not None else (self.blocked or ()))
        # spare time early in the half goes to distance tables that are not finished yet
        if not self.DG.complete:
            self.DG.work(self.started + 0.5 * TICK_BUDGET)
        elif not self.DE.complete:
            self.DE.work(self.started + 0.5 * TICK_BUDGET)

    def _set_slow(self, tiles):
        """The slow tiles are known: build the map everyone walks on."""
        slow = frozenset(int(t) for t in tiles or [])
        if self.DG is not None and slow == self.slow:
            return
        self.slow = slow
        self.adjG = build_adj(self.n, self.graph, slow, self.slow_ticks)
        self.ticks = [dict(row) for row in self.adjG]      # ticks[u][v]: length of road u-v
        self.DG = Rows(self.adjG, Apsp(self.n, self.adjG))
        self.blocked = None
        self.adjE = self.DE = None
        self._clear_route_state()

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
        self._clear_route_state()

    def _clear_route_state(self):
        """Routes and progress distances belong to the map they were planned on."""
        self.elf_progress.clear()
        self.elf_motion.clear()
        self.elf_routes.clear()
        self.elf_detours.clear()
        self.elf_headings.clear()
        self.scale = self.gscale = None

    def _loadout(self, view):
        gids = [int(g) for g in view["gift_ids"]]
        self._set_slow([])                                  # we place no slow tiles: the real map
        self.DG.work(self.started + 1.5)                    # leave room to plan without the table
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

    # ---- every tick: elves
    def _elf_moves(self, obs):
        self._ensure_maps(obs)
        threats = goblin_threats(obs["goblins"], self.destroy_ticks)
        carrying = obs.get("carrying") or {}
        tick = obs["tick"]
        full = self.DG.complete and self.DE.complete
        if full:
            self._chaser_watch(obs)
        moves = []
        for unit in obs["my"]:
            node, legal = unit["node"], unit["legal_targets"]
            gifts = carrying.get(str(unit["idx"])) or []
            idx = unit["idx"]
            signature = tuple(gifts)
            progress = self.elf_progress.get(idx)
            if progress is None or progress[0] != signature:
                progress = self.elf_progress[idx] = [signature, tick, None]
                self.elf_routes.pop(idx, None)
                self.elf_detours[idx] = 0
                self.elf_motion[idx] = {
                    "tick": None, "node": None, "standing": tick, "history": [],
                    "goal": None, "best": INF, "advanced": tick, "initial_distance": None,
                }
            self._elf_observe_motion(idx, unit, tick)
            if node is None or not legal or not gifts:
                moves.append(None)
                continue
            dests = [self.gift_dests[int(g)] for g in gifts]        # in carry order
            if full and time.perf_counter() - self.started < TICK_BUDGET:
                moves.append(self._elf_step(unit["idx"], node, legal, dests, threats, tick))
            else:
                committed = progress[2]
                route = self.elf_routes.get(idx)
                if route and route["target"] in dests:
                    cached = self._elf_cached_route(idx, node, legal, dests,
                                                    [(n, busy) for n, busy, _ in threats], threats, tick)
                    if cached is not None:
                        moves.append(cached)
                        continue
                    committed = route["target"]
                moves.append(self._elf_simple(node, legal,
                                              [committed] if committed in dests else dests))
        return moves

    def _tree_hop(self, x, t):
        """The first road from x toward t that the built-in bots take.

        They search from x with a heap of (distance, node); a node's parent is the first
        node that reached it at its final distance.  So t's parent is the valid predecessor
        with the least (distance, number), and so on back to x.
        """
        key = x * self.n + t
        hop = self.hop_memo.get(key)
        if hop is None:
            row, adj = self.DG[x], self.adjG
            u = t
            while True:
                du = row[u]
                best, parent = INF, -1
                for p, w in adj[u]:                          # sorted by node: ties go to the lowest
                    dp = row[p]
                    if dp < best and dp + w == du:
                        best, parent = dp, p
                if parent == x or parent < 0:
                    break
                u = parent
            if len(self.hop_memo) > 400000:
                self.hop_memo.clear()
            hop = self.hop_memo[key] = u
        return hop

    def _chaser_watch(self, obs):
        """Do the goblins simply walk at the nearest elf?  Sets self.chaser.

        Two patterns are checked on every move a free goblin makes from a node.  "road"
        counts an elf on a road at the road's end, and meets one walking in on its road;
        "node" sees only elves standing on nodes.  Either way the goblin heads for the
        nearest such place it is not standing on, by a shortest route; with none it stands
        until the dwell rule moves it on.  One move off a pattern rules it out for the half.
        A pattern is believed once enough moves have fitted it.
        """
        prev, tick = self.cw_prev, obs["tick"]
        elves, goblins = obs["elves"], obs["goblins"]
        self.cw_prev = (tick, elves, goblins)
        dead = self.chaser_dead
        if prev is None or prev[0] + 1 != tick or len(dead) == 2:
            return
        DG, ticks_of, adj = self.DG, self.ticks, self.adjG
        was_elves, was_goblins = prev[1], prev[2]
        on_nodes = [e["node"] for e in was_elves if e["node"] is not None]
        anchors = [e["node"] if e["node"] is not None else e["transit"]["to"] for e in was_elves]
        walking_in = {}
        for e in was_elves:
            if e["node"] is None and e["transit"].get("frm") is not None:
                walking_in.setdefault(e["transit"]["to"], e["transit"]["frm"])
        for model in ("road", "node"):
            if model in dead:
                continue
            cands = anchors if model == "road" else on_nodes
            fit = off = 0
            for g0, g1 in zip(was_goblins, goblins):
                x = g0["node"]
                if x is None or (g0.get("destroy_timer") or 0) > 0 \
                        or (g1.get("destroy_timer") or 0) > 0:
                    continue                                 # on a road, busy, or it just caught
                if g1["node"] is not None:
                    y = g1["node"] if g1["node"] != x else None
                else:
                    y = g1["transit"]["to"]
                row = DG[x]
                best = INF
                for c in cands:
                    d = row[c]
                    if 0 < d < best:
                        best = d
                forced = walking_in.get(x) if model == "road" else None
                if forced is not None and y == forced:
                    fit += 1
                    continue
                if best >= INF:                              # nothing to walk at
                    want = None
                    if (g0.get("dwell") or 0) >= self.max_dwell and adj[x]:
                        want = adj[x][0][0]                  # moved on to its lowest neighbour
                    if y != want:
                        dead.add(model)
                        break
                    fit += 1
                    continue
                w = ticks_of[x].get(y) if y is not None else None
                if w is None:
                    dead.add(model)
                    break
                to_y = DG[y]
                if not any(row[c] == best and w + to_y[c] == best for c in cands):
                    dead.add(model)
                    break
                fit += 1
                if forced is not None or y != self._tree_hop(x, min(c for c in cands if row[c] == best)):
                    off += 1
            else:
                self.chaser_fit[model] += fit
                self.chaser_off[model] += off
        self.chaser_ticks += 1
        self.chaser = None
        for model in ("road", "node"):                       # "road" first: it is the more wary belief
            if model not in dead and self.chaser_fit[model] >= CHASER_MIN_MOVES \
                    and self.chaser_ticks >= CHASER_MIN_TICKS:
                self.chaser = model
                break
        self.chaser_exact = self.chaser is not None and self.chaser_off[self.chaser] == 0
        # Waiting pays against chasers that lose sight of an elf on a road, and when other
        # elves share the pack.  A lone elf cannot shed a pack that follows it onto roads.
        wary = self.chaser == "node" or (self.chaser == "road" and len(elves) >= 2)
        self.catch_cost = CHASER_LAMBDA if wary else LAMBDA
        self.stall_steps = CHASER_STALL_STEPS if wary else STALL_STEPS

    def _elf_observe_motion(self, idx, unit, tick):
        """Track observed standing, arrivals and progress, including time on roads.

        An unchanged carrying list is not itself a stall. A long useful journey may
        make progress for many ticks before a gift arrives. Keep a bounded arrival
        history for detecting cycles, and a best distance to the current route goal.
        """
        motion = self.elf_motion[idx]
        previous_tick = motion["tick"]
        if previous_tick is not None and tick <= previous_tick:
            return
        node, road = unit["node"], unit.get("transit")
        if previous_tick is not None and tick > previous_tick + 1:
            motion["history"].clear()  # unknown intervening moves do not establish a cycle
        if node is None:
            motion["standing"] = None
        elif node != motion["node"] or motion["standing"] is None:
            motion["standing"] = tick
            history = motion["history"]
            history.append(node)
            if len(history) > 32:
                del history[0]
        motion["node"] = node
        motion["tick"] = tick
        target = motion["goal"]
        if target is not None:
            row = self.DE[target]
            distance = row[node] if node is not None else \
                (road["weight"] - road["progress"] + row[road["to"]] if road else INF)
            if distance < motion["best"]:
                motion["best"] = distance
                motion["advanced"] = tick

    def _elf_note_target(self, idx, target, pos, tick):
        """Observe a route goal without resetting a continuing journey's clock."""
        motion = self.elf_motion[idx]
        if motion["goal"] != target:
            distance = self.DE[target][pos]
            motion["goal"] = target
            motion["best"] = distance
            motion["advanced"] = tick
            if motion["initial_distance"] is None:
                motion["initial_distance"] = distance

    def _elf_stagnant(self, idx, nearest, tick):
        """Recovery is for waiting, cycles or a journey that stopped advancing."""
        motion, scale = self.elf_motion[idx], self.scale
        idle = max(0, tick - self.elf_progress[idx][1])
        threshold = max(RECOVERY_STEPS * scale, 3 * nearest)
        standing = motion["standing"]
        if standing is not None and tick - standing >= threshold:
            return True
        history = motion["history"]
        if idle >= threshold and any(len(history) >= 2 * p and history[-p:] == history[-2*p:-p]
                                     for p in range(2, 9)):
            return True
        if motion["goal"] is not None and tick - motion["advanced"] >= 2 * threshold:
            return True
        initial = motion["initial_distance"]
        initial = nearest if initial is None else initial
        return idle >= max(RECOVERY_WANDER_STEPS * scale, 6 * initial)

    def _elf_simple(self, pos, legal, dests):
        """Before the tables are ready: one step toward the nearest house."""
        row = self.DE[pos]
        target = min(dests, key=lambda d: (row[d], d))
        to_target = self.DE[target]
        ticks = self.ticks[pos]
        return min(legal, key=lambda v: (ticks[v] + to_target[v], v))

    def _time_scale(self):
        """Ticks in one "step": a short walk between neighbouring houses on this map."""
        dests = sorted(set(self.gift_dests.values()))
        if len(dests) < 2:
            return 1.0
        near = []
        for d in dests[:120]:
            row = self.DE[d]
            near.append(min(row[o] for o in dests if o != d))
        near.sort()
        return float(max(1, min(near[len(near) // 4], 64)))

    def _exit_risk(self, node, gob, ticks):
        """The least risk of leaving `node` (or waiting there) once we stand on it."""
        DG = self.DG
        best = catch_risk(DG[node], gob, ticks + 1, True)
        for v, w in self.adjE[node]:
            if best <= 0.0:
                break
            risk = catch_risk(DG[v], gob, ticks + w, w > 1)
            if risk < best:
                best = risk
        return best

    def _elf_step(self, idx, pos, legal, dests, threats, tick):
        DE, DG, destroy = self.DE, self.DG, self.destroy_ticks
        if self.scale is None:
            self.scale = self._time_scale()
            self.gamma = 0.5 ** (1.0 / (HALF_LIFE * self.scale))
        scale = self.scale
        # Goblins that can stand on our node this very tick catch us whatever we do: count
        # them as busy from now on, and the gifts they take as gone.
        here = DG[pos]
        gob = []
        sure = 0
        for node, busy, road in threats:
            distance = here[node]
            if (distance == 0 and (busy == 0 or (road is not None and busy <= 1))) \
                    or (distance > 0 and busy + distance <= 1):
                gob.append((pos, destroy + 1))
                sure += 1
            else:
                gob.append((node, busy))
        dests = dests[sure:]
        if not dests:
            return None
        # Recover from actual stagnation, not merely a long journey without a delivery.
        # Once recovery starts, retain its destination until the carrying list changes.
        stall = self.stall.get(idx, 0)
        progress = self.elf_progress[idx]
        nearest = min(DE[d][pos] for d in dests)
        if progress[2] in dests or self._elf_stagnant(idx, nearest, tick) \
                or self.t_max - tick <= nearest + 2 * scale:
            if progress[2] not in dests:
                progress[2] = min(dests, key=lambda d: (DE[d][pos], d))
            self._elf_note_target(idx, progress[2], pos, tick)
            return self._elf_commit(pos, legal, progress[2], gob, threats, idx=idx, tick=tick)
        # a catch costs less when we have dodged for long, or when the night is almost over
        cost = self.catch_cost * max(0.25, 1.0 - stall / (self.stall_steps * scale)) \
            * min(1.0, max(0.0, (self.t_max - tick) / (ENDGAME_STEPS * scale)))

        # what the next catches would take: gifts go in carry order, and one for a hard
        # house (snowed in, or at the end of a long road) is a small loss
        hard = HARD_ENTRY_STEPS * scale
        worth = [0.0]
        for d in dests:
            entry = min((w for _, w in self.adjE[d]), default=INF)
            worth.append(worth[-1] + (HARD_VALUE if entry > hard else 1.0))
        self.loss = worth                                   # loss[k]: value of the first k gifts
        self.place = {d: i for i, d in enumerate(dests)}    # place in the carry order
        cached = self._elf_cached_route(idx, pos, legal, dests, gob, threats, tick)
        if cached is not None:
            return cached

        dist_here = {d: DE[d][pos] for d in dests}
        order = sorted(dests, key=lambda d: (dist_here[d], d))
        seeds = order[:SEEDS_NEAR]
        for d in order[SEEDS_NEAR:SEEDS_NEAR + 20]:
            if len(seeds) >= SEEDS_NEAR + SEEDS_SAFE:
                break
            if catch_risk(DG[d], gob, dist_here[d]) == 0.0:
                seeds.append(d)
        ticks = self.ticks[pos]
        # roads a free goblin is walking toward us: stepping onto one is a certain catch
        head_on = {road[0] for _, _, road in threats if road is not None and road[1] == pos}
        best_value, target = -1e9, order[0]
        for first in seeds:
            met = 0.0
            if head_on:
                to_first = DE[first]
                roads = [v for v in legal if ticks[v] + to_first[v] == dist_here[first]]
                if roads and all(v in head_on for v in roads):
                    met = 1.0                               # every shortest road meets a goblin
            value = self._chain(pos, first, dests, gob, tick, cost, met, threats)
            if value > best_value:
                best_value, target = value, first

        timed = self._elf_timed_tour(pos, dests, gob, threats, tick, cost, target)
        if timed is not None:
            # Waiting cannot rescue a tour already running out of time. Catch
            # valuation selects the trade; ordinary movement still checks risk.
            best_value, target = max(1e-9, timed[0]), timed[1]

        # The step.  If the plan is worth its risks: along a shortest road to its first
        # house, by the least watched one.  Otherwise: whatever keeps us out of reach.
        to_target = DE[target]
        self._elf_note_target(idx, target, pos, tick)
        base = to_target[pos]
        go = best_value > 0.0
        self.stall[idx] = 0 if go else stall + 1
        detour = DETOUR_STEPS * scale                       # ticks one catch is worth
        best_move, best_score = None, -1e9
        if not go:
            best_score = -catch_risk(here, gob, 1, True) - EXIT_WEIGHT * self._exit_risk(pos, gob, 1) \
                - 1.0 / detour
        for v in legal:
            w = ticks[v]
            lost = (w + to_target[v]) - base               # 0 on a shortest road
            if go and lost > 0:
                continue
            risk = catch_risk(DG[v], gob, w, w > 1) + (1.0 if v in head_on else 0.0)
            score = -risk - EXIT_WEIGHT * self._exit_risk(v, gob, w) - lost / detour
            if score > best_score:
                best_score, best_move = score, v
        if go and best_move is None:                         # no shortest road is open: any way closer
            best_move = min(legal, key=lambda v: (ticks[v] + to_target[v], v))
        if go and best_move is not None:
            best_move = self._elf_route_move(idx, pos, legal, target, gob, threats, tick, best_move)
        return best_move

    def _elf_commit(self, pos, legal, target, gob, threats, idx=None, tick=0):
        """Keep one house and make progress, with bounded safe escape prefixes.

        An escape prefix rejoins closer to the house; other steps follow shortest roads.
        If already at an undelivered house, leave and return: delivery requires arrival.
        """
        row, ticks = self.DE[target], self.ticks[pos]
        best = min(ticks[v] + row[v] for v in legal)
        choices = [v for v in legal if ticks[v] + row[v] == best]
        head_on = {road[0] for _, _, road in threats if road is not None and road[1] == pos}
        first = min(choices, key=lambda v: (
            catch_risk(self.DG[v], gob, ticks[v], ticks[v] > 1) + (v in head_on),
            self._exit_risk(v, gob, ticks[v]), v))
        if idx is not None:
            cached = self._elf_cached_route(idx, pos, legal, [target], gob, threats, tick)
            if cached is not None:
                return cached
            return self._elf_route_move(idx, pos, legal, target, gob, threats, tick, first, recovery=True)
        return first

    def _elf_cached_route(self, idx, pos, legal, dests, gob, threats, tick):
        """Continue a short planned route; invalid observations discard the plan."""
        route = self.elf_routes.get(idx)
        if route is None:
            return None
        nodes = route["nodes"]
        if route["target"] not in dests or tick > route["expires"] or pos not in nodes:
            self.elf_routes.pop(idx, None)
            return None
        del nodes[:nodes.index(pos)]
        if len(nodes) < 2 or nodes[1] not in legal:
            self.elf_routes.pop(idx, None)
            return None
        nxt = nodes[1]
        risk, _ = self._elf_walk_risk(pos, nxt, 0, gob, threats)
        # A changed enemy position can invalidate the saved escape. Preserve a
        # safe plan, but do not walk into a newly certain catch merely to keep it.
        if risk >= 1.0 and any(self._elf_walk_risk(pos, v, 0, gob, threats)[0] + 0.5 < risk
                               for v in legal):
            self.elf_routes.pop(idx, None)
            return None
        self._elf_note_target(idx, route["target"], pos, tick)
        return nxt

    def _elf_walk_risk(self, frm, to, elapsed, gob, threats):
        """Roll one edge forward, including departure, arrival and road catches.

        Busy times are relative to the current observation. A caught goblin is
        busy at its catching node, or finishes its road before destroying.
        """
        w = self.ticks[frm][to]
        arrival = elapsed + w
        state, risk = list(gob), 0.0
        start_row, end_row = self.DG[frm], self.DG[to]
        for i, (node, busy) in enumerate(gob):
            original_node, left, road = threats[i]
            free_road = road is not None and (node, busy) == (original_node, left)
            if road == (to, frm) and elapsed < left and free_road:
                risk += 1.0
                state[i] = (frm, left + self.destroy_ticks)
            elif ((start_row[node] == 0 and busy <= elapsed + int(free_road)) or
                  (start_row[node] > 0 and busy + start_row[node] <= elapsed + 1)):
                risk += 1.0
                state[i] = (frm, elapsed + 1 + self.destroy_ticks)
            else:
                distance = end_row[node]
                late = busy + distance - arrival
                if (distance == 0 and busy < arrival + int(free_road)) or (distance > 0 and late <= 0):
                    risk += 1.0 if distance == 0 or w > 1 or late < 0 else P_SAME
                    state[i] = (to, arrival + self.destroy_ticks)
        return risk, state

    def _elf_route_move(self, idx, pos, legal, target, gob, threats, tick, first, recovery=False):
        """Try a bounded, cycle-free escape that rejoins closer to the same house.

        The whole prefix must beat the direct step's risk and travel cost. Extra
        walking is charged once and bounded until the carrying list changes.
        """
        if not recovery and not ROUTE_UNCERTAIN and not any(
                road == (first, pos) for _, _, road in threats):
            return first  # Preserve healthy routes under merely possible future catches.
        scale = self.scale or 1.0
        allowance = ROUTE_EXTRA * scale - self.elf_detours.get(idx, 0.0)
        deadline = self.started + TICK_BUDGET
        if allowance <= 0 or time.perf_counter() >= deadline:
            return first
        row = self.DE[target]
        base = row[pos]
        if base <= 0 or base >= INF:
            return first
        direct_risk, direct_state = self._elf_walk_risk(pos, first, 0, gob, threats)
        if direct_risk < 0.5:
            return first
        price = DETOUR_STEPS * scale
        direct = direct_risk + EXIT_WEIGHT * self._exit_risk(first, direct_state, self.ticks[pos][first])
        best_cost, best = direct - ROUTE_MIN_GAIN, None
        # A fixed expansion cap and deadline keep dense spatial maps within the
        # tick budget. Positive weights and a simple prefix prevent route cycles.
        heap = [(0.0, 0, 0, (pos,), gob, 0.0)]
        serial = 0
        expanded = 0
        while heap and expanded < 96 and time.perf_counter() < deadline:
            _, elapsed, _, path, state, prior_risk = heapq.heappop(heap)
            expanded += 1
            node = path[-1]
            for v, w in self.adjE[node]:
                if time.perf_counter() >= deadline:
                    break
                if v in path or (node == pos and v not in legal):
                    continue
                when = elapsed + w
                extra = when + row[v] - base
                if extra > allowance or tick + when + row[v] > self.t_max:
                    continue
                step_risk, after = self._elf_walk_risk(node, v, elapsed, state, threats)
                accumulated = prior_risk + step_risk
                new_path = path + (v,)
                cost = accumulated + extra / price
                if row[v] < base and new_path[1] != first and extra > 0:
                    cost += EXIT_WEIGHT * self._exit_risk(v, after, when)
                    if cost < best_cost:
                        best_cost, best = cost, (new_path, extra, when)
                elif len(new_path) <= ROUTE_HOPS and cost < direct:
                    serial += 1
                    heapq.heappush(heap, (cost, when, serial, new_path, after, accumulated))
        if best is None:
            return first
        nodes, extra, elapsed = best
        self.elf_detours[idx] = self.elf_detours.get(idx, 0.0) + extra
        self.elf_routes[idx] = {"target": target, "nodes": list(nodes),
                                "expires": tick + elapsed + max(2, int(2 * scale))}
        return nodes[1]

    def _elf_timed_tour(self, pos, dests, gob, threats, tick, cost, planned_target):
        """Repair an imminent deadline miss with a risk-valued small full tour.

        Leave normal routing alone when its nearest continuation fits. Search
        at most 720 permutations, and stop at the existing move deadline.
        """
        if not 2 <= len(dests) <= 6 or len(set(dests)) != len(dests):
            return None
        deadline = self.started + TICK_BUDGET
        left = self.t_max - tick
        distances = {d: self.DE[d] for d in dests}
        current, remaining, greedy_time = pos, set(dests), 0
        while remaining:
            nxt = planned_target if len(remaining) == len(dests) else min(
                remaining, key=lambda d: (distances[d][current], d))
            greedy_time += distances[nxt][current]
            remaining.remove(nxt)
            current = nxt
        if greedy_time <= left:
            return None
        tours = []
        shortest = INF
        for i, tour in enumerate(itertools.permutations(dests)):
            if i % 16 == 0 and time.perf_counter() >= deadline:
                return None
            total, cur = 0, pos
            for d in tour:
                total += distances[d][cur]
                cur = d
            shortest = min(shortest, total)
            if total <= left:
                tours.append((total, tour))
        if not tours or left > 1.5 * shortest:
            return None
        tours.sort()
        best = None
        head_on = {r[0] for _, _, r in threats if r and r[1] == pos}
        for total, tour in tours:
            if time.perf_counter() >= deadline:
                break
            target = tour[0]
            roads = [v for v, w in self.adjE[pos]
                     if w + distances[target][v] == distances[target][pos]]
            met = 1.0 if roads and all(v in head_on for v in roads) else 0.0
            value = self._chain(pos, target, dests, gob, tick, cost, met, threats, tour=tour)
            if best is None or (value, -total, -target) > best[0]:
                best = ((value, -total, -target), value, target)
        return (best[1], best[2]) if best is not None else None

    def _chain(self, pos, first, dests, gob, tick, cost, met=0.0, threats=None, tour=None):
        """Value of delivering along a route that starts with `first`.

        Ordinary routes choose nearby safe houses; a supplied timed tour fixes
        the destination order and evaluates every house in that tour.

        A delivery after t ticks counts gamma ** t.  Every goblin that could be at a house
        when we get there costs `cost` times its chance of a catch, and a goblin that
        catches is then busy there for destroy_ticks.  A route may stop after any house;
        stopping costs the risk of getting away from there.  Returns the best such value.
        """
        DE, DG, destroy, t_left = self.DE, self.DG, self.destroy_ticks, self.t_max - tick
        gamma = self.gamma
        state = list(gob)
        left = set(dests)
        ticks, cur, target = 0, pos, first
        gained, risk = 0.0, met                             # met: catches on the way out
        best = -1e9
        loss, place, done = self.loss, self.place, []
        for hop in range(len(tour) if tour is not None else CHAIN_LEN):
            step = DE[target][cur]
            ticks += step
            if step >= INF or ticks > t_left:
                break
            from_target = DG[target]
            for i, (node, busy) in enumerate(state):
                free_road = threats is not None and threats[i][2] is not None \
                    and (node, busy) == threats[i][:2]
                if from_target[node] == 0 and busy >= ticks + int(free_road):
                    continue                         # still destroying on the arrival tick
                x = busy + from_target[node] - ticks
                if x <= 1:
                    if x < 0 or (free_road and from_target[node] == 0):
                        risk += 1.0
                        state[i] = (target, ticks + destroy)
                    elif x == 0:
                        risk += P_SAME
                        state[i] = (target, ticks + destroy)
                    else:
                        risk += P_LATE
            if risk >= len(left):                           # nothing would be left to deliver
                break
            # catches take gifts from the front of the carry order: is this one still ours?
            ahead = place[target] - sum(1 for q in done if q < place[target])
            if risk <= ahead + 0.5:
                gained += gamma ** ticks
            done.append(place[target])
            left.discard(target)
            caught = risk + (EXIT_WEIGHT * self._exit_risk(target, state, ticks) if left else 0.0)
            whole = min(int(caught), len(loss) - 2)
            value = gained - cost * (loss[whole] + (caught - whole) * (loss[whole + 1] - loss[whole]))
            if value > best:
                best = value
            if not left:
                break
            cur = target
            if tour is not None:
                target = tour[hop + 1]
                continue
            # next house: the nearest, unless one of the three nearest is out of every goblin's reach
            near = heapq.nsmallest(3, left, key=lambda d: (DE[d][cur], d))
            target = near[0]
            for d in near:
                if catch_risk(DG[d], state, ticks + DE[d][cur]) == 0.0:
                    target = d
                    break
        return best

    # ---- every tick: goblins
    def _watch(self, obs):
        """Learn from one tick: who carries nothing, which nodes are not destinations."""
        elves = {e["idx"]: e for e in obs["elves"]}
        score = obs.get("score") or 0
        consecutive = obs["tick"] == getattr(self, "watch_tick", -1) + 1
        if self.prev_elves is None:
            starts = {e["node"] for e in elves.values() if e["node"] is not None}
            for i, e in elves.items():
                # Every starting node is forbidden for every gift, regardless of owner.
                self.not_dest[i] = set(starts) if obs["tick"] == 0 else set()
        else:
            timers = {g["idx"]: (g.get("destroy_timer") or 0) for g in obs["goblins"]}
            # A timer may already have expired after skipped observations. That gives
            # no evidence that the attempted catch was empty-handed.
            for gidx, eidx in self.expect if consecutive else ():
                if timers.get(gidx, 0) > 0:
                    self.fruitless[eidx] = 0
                else:                                       # it stepped onto the elf and took nothing
                    self.fruitless[eidx] = self.fruitless.get(eidx, 0) + 1
                    if self.fruitless[eidx] >= 2:
                        self.empty.add(eidx)
            arrived = [i for i, e in elves.items()
                       if e["node"] is not None and i in self.prev_elves
                       and self.prev_elves[i]["node"] != e["node"]]
            if score <= self.prev_score:
                for i in arrived:
                    self.not_dest.setdefault(i, set()).add(elves[i]["node"])
            elif consecutive and len(arrived) == 1:
                i = arrived[0]
                self.delivered_at.add(elves[i]["node"])
                self.empty.discard(i)                       # it just delivered: it carries gifts
                self.fruitless[i] = 0
        if len(self.empty) >= len(elves) and \
                any(g.get("status") == "carried" for g in obs.get("gifts") or []):
            self.empty.clear()                              # somebody still carries: we were wrong
            self.fruitless.clear()
        self._watch_headings(elves, obs["tick"], score, consecutive)
        self.prev_elves = elves
        self.prev_score = score
        self.watch_tick = obs["tick"]
        self.expect = []

    def _watch_headings(self, elves, tick, score, consecutive):
        """Keep the latest public direction, dropping ambiguous or stale history.

        A visible road is usable even after missed observations. A node-to-node
        move is inferred only across one observed tick and an existing road.
        """
        headings = self.elf_headings
        if not self.heading_spatial:
            headings.clear()
            return
        if self.gscale is None:
            self.gscale = self._goblin_scale()
        ttl = HEADING_TTL_STEPS * self.gscale
        if not consecutive:
            headings.clear()
        for i in list(headings):
            if i not in elves or tick - headings[i][3] > ttl:
                del headings[i]
        for i, elf in elves.items():
            old = self.prev_elves.get(i) if self.prev_elves else None
            road = elf.get("transit")
            arrived = old is not None and elf["node"] is not None \
                and elf["node"] != old["node"]
            if score > self.prev_score and arrived:
                headings.pop(i, None)                      # delivery attribution may be ambiguous
                continue
            if road is not None:
                fresh = (road["frm"], road["to"], road["weight"], tick)
            elif consecutive and arrived:
                prior_road = old.get("transit")
                if prior_road is not None and prior_road["to"] == elf["node"]:
                    fresh = (prior_road["frm"], prior_road["to"], prior_road["weight"], tick)
                elif old["node"] is not None and elf["node"] in self.ticks[old["node"]]:
                    fresh = (old["node"], elf["node"], self.ticks[old["node"]][elf["node"]], tick)
                else:
                    headings.pop(i, None)
                    continue
            else:
                continue
            previous = headings.get(i)
            if previous is not None and previous[0] == fresh[1] and previous[1] == fresh[0]:
                headings.pop(i, None)                      # a reversal may be a feint
            else:
                headings[i] = fresh

    def _heading_weights(self, idx, nodes, worth, tick):
        """Favor shortest continuations of a recent road, preserving total coverage."""
        heading = self.elf_headings.get(idx)
        if not self.heading_spatial or heading is None or HEADING_FORWARD == 1.0:
            return worth
        if tick - heading[3] > HEADING_TTL_STEPS * self.gscale:
            self.elf_headings.pop(idx, None)
            return worth
        frm, to, weight, _ = heading
        before, after = self.DE[frm], self.DE[to]
        biased = [value * (HEADING_FORWARD if before[node] == weight + after[node] else 1.0)
                  for node, value in zip(nodes, worth)]
        total = sum(biased)
        ratio = sum(worth) / total if total else 1.0
        return [value * ratio for value in biased]

    def _hop(self, x, legal, row):
        """The neighbour on a shortest way to the node whose distance row is `row`."""
        ticks = self.ticks[x]
        return min(legal, key=lambda v: (ticks[v] + row[v], v))

    def _goblin_moves(self, obs):
        self._ensure_maps(obs)
        self._watch(obs)
        my = obs["my"]
        moves = [None] * len(my)
        elves = [e for e in obs["elves"] if e["idx"] not in self.empty] or list(obs["elves"])
        if not elves:
            return moves
        DG, ticks_of, limit = self.DG, self.ticks, self.max_dwell - 1
        # each elf: (index, node it acts from, ticks until it acts, node it left or None)
        targets = []
        for e in elves:
            road = e.get("transit")
            if road:
                targets.append((e["idx"], road["to"], road["weight"] - road["progress"], road["frm"]))
            else:
                targets.append((e["idx"], e["node"], 0, None))
        state = {g["idx"]: g for g in obs["goblins"]}
        self.taken = {}                                     # node -> goblins stepping onto it
        self.decided = []                                   # (node, ticks until it acts there)
        rest = []
        for i, unit in enumerate(my):
            g = state.get(unit["idx"]) or {}
            x, legal = unit["node"], unit["legal_targets"]
            if x is None or not legal or (g.get("destroy_timer") or 0) > 0:
                continue
            dwell = g.get("dwell") or 0
            # 1. an elf standing on our node or one 1-tick road away: a certain catch
            caught = False
            for eidx, y, r, _ in targets:
                if r == 0 and (x == y or (ticks_of[x].get(y) == 1 and y in legal)):
                    moves[i] = None if x == y else y
                    self.expect.append((unit["idx"], eidx))
                    self.decided.append((y, 1 + self.destroy_ticks))
                    caught = True
                    break
            if caught:
                continue
            # 2. An elf committed to a road cannot turn back. At its destination we
            # can catch it by waiting, or by walking the road toward it if the dwell
            # limit would move us on first.
            meet = None
            for eidx, y, r, frm in targets:
                if r > 0:
                    d = DG[y][x]
                    can_meet = d <= r + 1 and ((x == y and frm in legal) or
                               meet_plan(d, r, self.max_dwell) == "go")
                    if can_meet and (meet is None or d < meet[0]):
                        meet = (d, y, frm, r)
            if meet is not None:
                d, y, frm, r = meet
                if x != y:
                    moves[i] = self._hop(x, legal, DG[y])
                    self.decided.append((y, d))
                elif dwell < self.max_dwell and r <= self.max_dwell - dwell + 1:
                    moves[i] = None                         # wait for it
                    self.decided.append((y, r + self.destroy_ticks))
                else:                                       # may not stand here: meet it on its road
                    moves[i] = frm if frm in legal else self._hop(x, legal, DG[y])
                    self.decided.append((moves[i], ticks_of[x][moves[i]] + self.destroy_ticks))
                continue
            rest.append((i, x, legal, dwell))
        if rest:
            rest = self._corner(rest, targets, moves)
        if rest:
            if self.DG.complete and self.DE.complete:
                self._cover(rest, targets, obs, moves)
            else:                                           # tables not ready: just close in
                for i, x, legal, _ in rest:
                    y = min(targets, key=lambda t: (DG[t[1]][x] + t[2], t[0]))[1]
                    moves[i] = self._hop(x, legal, DG[y])
        return moves

    def _corner(self, rest, targets, moves):
        """Goblins next to a standing elf take away its next steps.  Returns the goblins left.

        The elf will stay or step over a 1-tick road.  A goblin that ends this tick on that
        node, or one 1-tick road from it, catches the elf there this tick or the next.  So
        each goblin near the elf is given the step that takes away the most of the elf's
        options nobody has taken yet.
        """
        DG, ticks_of, limit = self.DG, self.ticks, self.max_dwell - 1
        used = set()
        for _, p, r, _ in targets:
            if r != 0:
                continue
            row = DG[p]
            near = [f for f in rest if f[0] not in used and row[f[1]] <= CORNER_TICKS]
            if not near:
                continue
            open_to_elf = self.adjE[p] if self.adjE is not None else self.adjG[p]
            options = {p: STAY_ODDS}
            for q, w in open_to_elf:
                if w == 1:
                    options[q] = 1.0
            while near and options:
                best = None
                for f in near:
                    i, x, legal, dwell = f
                    steps = list(legal) + ([None] if dwell < limit else [])
                    for v in steps:
                        if v is not None and ticks_of[x][v] != 1:
                            continue                        # a long road gets there too late
                        spot = x if v is None else v
                        gain = options.get(x, 0.0) + (options.get(spot, 0.0) if spot != x else 0.0)
                        around = ticks_of[spot]
                        for q, odds in options.items():
                            if q != x and q != spot and around.get(q) == 1:
                                gain += odds
                        key = (gain, -row[spot], -i, -spot)
                        if gain > 0.0 and (best is None or key > best[0]):
                            best = (key, f, v, spot)
                if best is None:
                    break
                _, f, v, spot = best
                moves[f[0]] = v
                used.add(f[0])
                near.remove(f)
                self.taken[spot] = self.taken.get(spot, 0) + 1
                self.decided.append((spot, 1))
                around = ticks_of[spot]
                for q in [q for q in options if q == f[1] or q == spot or around.get(q) == 1]:
                    del options[q]
        return [f for f in rest if f[0] not in used]

    def _goblin_scale(self):
        """Ticks in one step on this map: the usual shortest road out of a node."""
        short = sorted(min(w for _, w in row) for row in self.adjG if row)
        return float(max(1, short[len(short) // 2])) if short else 1.0

    def _cover(self, rest, targets, obs, moves):
        """Moves for the goblins that have no catch to make this tick.

        Around each elf, a node counts as covered when some goblin can be on it no later
        than one tick after the elf could.  Each goblin in turn, nearest first, takes the
        step that adds the most cover, with a small pull toward the elf.  That spreads the
        goblins around the elf instead of lining them up behind it.
        """
        DG, DE, ticks_of, n = self.DG, self.DE, self.ticks, self.n
        if self.gscale is None:
            self.gscale = self._goblin_scale()
        scale = self.gscale
        limit = self.max_dwell - 1
        reach = int(6 * scale) + 2                          # later than this covers nothing
        soft = [1.0] + [1.0 / (1.0 + d / scale) ** 2 for d in range(1, reach + 1)]
        # which elf each goblin works on: the nearest, less so if that elf already has company
        load = {t[0]: 0 for t in targets}
        groups = {t[0]: [] for t in targets}
        for f in sorted(rest, key=lambda f: min(DG[t[1]][f[1]] + t[2] for t in targets)):
            x = f[1]
            t = min(targets, key=lambda t: (DG[t[1]][x] + t[2] + BALANCE_STEPS * scale * load[t[0]], t[0]))
            load[t[0]] += 1
            groups[t[0]].append(f)
        busy = [(node, wait) for node, wait, _ in goblin_threats(
            [g for g in obs["goblins"] if g.get("transit") or (g.get("destroy_timer") or 0) > 0],
            self.destroy_ticks)] + self.decided
        taken = self.taken
        clock = time.perf_counter
        for eidx, y, r, _ in targets:
            group = groups[eidx]
            if not group:
                continue
            from_elf = DE[y]
            to_elf = DG[y]
            if clock() - self.started >= TICK_BUDGET:       # out of time: just close in
                for i, x, legal, _ in group:
                    moves[i] = self._hop(x, legal, to_elf)
                continue
            skip = self.not_dest.get(eidx, ())
            # every node that may still be a destination, nearest to the elf first; beyond
            # the nearest COVER_NEAR only every k-th one, each standing for k nodes
            ranked = sorted((v for v in range(n) if from_elf[v] < INF and v != y and v not in skip
                             and v not in self.delivered_at), key=from_elf.__getitem__)
            if not ranked:
                for i, x, legal, _ in group:
                    moves[i] = self._hop(x, legal, to_elf)
                continue
            far = ranked[COVER_NEAR:]
            stride = max(1, -(-len(far) // COVER_FAR))
            nodes = ranked[:COVER_NEAR] + far[stride // 2::stride]
            weight = [1.0] * min(COVER_NEAR, len(ranked)) + [float(stride)] * len(far[stride // 2::stride])
            due = [r + from_elf[v] + 1 for v in nodes]      # be there by then
            worth = [wt / (2.0 + (r + from_elf[v]) / scale) ** COVER_POWER for v, wt in zip(nodes, weight)]
            worth = self._heading_weights(eidx, nodes, worth, obs["tick"])
            cover = [0.0] * len(nodes)
            for node, wait in busy:
                row = DG[node]
                for j, v in enumerate(nodes):
                    late = wait + row[v] - due[j]
                    c = 1.0 if late <= 0 else (soft[late] if late <= reach else 0.0)
                    if c > cover[j]:
                        cover[j] = c
            group.sort(key=lambda f: (to_elf[f[1]], f[0]))
            for i, x, legal, dwell in group:
                if clock() - self.started >= TICK_BUDGET:
                    moves[i] = self._hop(x, legal, to_elf)
                    continue
                base = to_elf[x]
                options = [(v, ticks_of[x][v], DG[v]) for v in legal]
                if dwell < limit:
                    options.append((None, 1, DG[x]))       # standing still costs a tick
                best_gain, best = -1e18, options[0]
                for opt in options:
                    v, w, row = opt
                    gain = 0.0
                    for node, when, have, value in zip(nodes, due, cover, worth):
                        late = w + row[node] - when
                        if late <= 0:
                            if have < 1.0:
                                gain += value * (1.0 - have)
                        elif late <= reach:
                            c = soft[late]
                            if c > have:
                                gain += value * (c - have)
                    extra = w + (to_elf[v] if v is not None else base) - base
                    gain -= KAPPA * extra / scale + SAME_NODE * taken.get(v if v is not None else x, 0)
                    if gain > best_gain:
                        best_gain, best = gain, opt
                v, w, row = best
                moves[i] = v
                spot = v if v is not None else x
                taken[spot] = taken.get(spot, 0) + 1
                for j, node in enumerate(nodes):
                    late = w + row[node] - due[j]
                    c = 1.0 if late <= 0 else (soft[late] if late <= reach else 0.0)
                    if c > cover[j]:
                        cover[j] = c


# --------------------------------------------------------------------------- main loop
def main():
    import gc
    gc.disable()                 # nothing here builds reference cycles; no collector pauses mid-move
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
