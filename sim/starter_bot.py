#!/usr/bin/env python3
"""Sleigh & Seek — Python starter bot.

Language-agnostic contract (see protocol/SPEC.md): read ONE JSON message per line from stdin,
write ONE JSON reply per line to stdout, flush each time. Print debug ONLY to stderr — anything
on stdout that isn't a protocol reply corrupts the stream.

This template plays a simple legal move; replace `choose_moves` with your strategy.
"""
import json
import sys


def log(*a):
    print(*a, file=sys.stderr, flush=True)      # debug goes to stderr, never stdout


def choose_moves(static, obs):
    """Return one move per unit (a target node id, or null/None to stay), in unit order.

    `obs["my"][i]["legal_targets"]` already lists the nodes unit i may move to this tick
    (empty while mid-edge). Elf bots also get `obs["carrying"]` + `static["gift_dests"]`;
    Goblin bots get every unit's position but NOT gift destinations.
    """
    moves = []
    for unit in obs["my"]:
        targets = unit["legal_targets"]
        moves.append(targets[0] if targets else None)   # naive: step to the first open node
    return moves


def main():
    static = None
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        m = json.loads(line)
        t = m["type"]
        if t == "init":
            static = m["static"]
            reply = {"type": "ready", "name": "python-starter"}
        # --- the draft pre-game: loadout -> slow_tiles -> goblin_setup -> elf_starts (see SPEC.md) ---
        elif t == "loadout":
            # Elf: {elf_idx: [gid, ...]}; list order = carry order (index 0 is lost first on a catch).
            gids = sorted(int(g) for g in m["view"]["gift_ids"])
            n = m["view"]["n_elves"]
            reply = {"type": "loadout", "loadout": {str(i): gids[i::n] for i in range(n)}}
        elif t == "goblin_setup":
            # Goblin: a start node per goblin + roadblocks (the graph must stay connected).
            reply = {"type": "goblin_setup", "starts": m["view"]["default_starts"], "roadblocks": []}
        elif t == "elf_starts":
            # Elf: a start node per elf; view has goblin_starts, roadblocks, your carrying lists.
            reply = {"type": "elf_starts", "starts": m["view"]["default_starts"]}
        elif t == "slow_tiles":
            # Elf, draft step 2 (every map has slow tiles): nodes whose roads become slow; this places none.
            reply = {"type": "slow_tiles", "tiles": []}
        elif t == "obs":
            # echo the tick: if you ever answer late, that reply is then never taken for the next tick
            reply = {"type": "action", "tick": m["obs"]["tick"], "moves": choose_moves(static, m["obs"])}
        elif t == "game_over":
            break
        else:
            continue
        sys.stdout.write(json.dumps(reply) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
