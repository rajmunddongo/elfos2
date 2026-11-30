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
import json
import os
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

    def _loadout(self, view):
        return fallback_reply({"type": "loadout", "view": view})["loadout"]

    def _slow_tiles(self, view):
        return []

    def _goblin_setup(self, view):
        return list(view["default_starts"]), []

    def _elf_starts(self, view):
        return list(view["default_starts"])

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
