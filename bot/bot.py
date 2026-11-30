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
