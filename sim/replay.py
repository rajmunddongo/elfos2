"""Read official replay exports for local map and observation checks.

Replay graphs already contain the effective road weights after slow tiles. The
exports omit the tile list and map seed, so they cannot recreate the original
draft or exact seeded collision order. They can reproduce the visible positions
and gifts, and supply real map shapes for controlled local comparisons.
"""
from __future__ import annotations

import hashlib
import json

from .mapgen import MapSpec


def map_from_replay(game: dict) -> MapSpec:
    """Build a map using the replay's effective graph and actual gift locations."""
    config = game["config"]
    first = game["frames"][0]
    graph = {int(u): {int(v): w for v, w in neighbors.items()}
             for u, neighbors in game["graph"].items()}
    gifts = {g["gid"]: g["dest"] for g in game["gifts"]}
    # The export's game id is not its map seed. Hash the public map and gifts
    # instead, so paired halves with different ids use the same local seed.
    identity = json.dumps([config, game.get("pos"), sorted(
        (u, sorted(neighbors)) for u, neighbors in graph.items()), sorted(gifts.items())],
        sort_keys=True, separators=(",", ":"))
    seed = int.from_bytes(hashlib.sha256(identity.encode()).digest()[:8], "big")
    kind = config["graph_kind"]
    if kind == "grid" and config.get("grid_walls", 0):
        kind = "walls"
    return MapSpec(
        seed=seed, kind=kind, n_nodes=game["n_nodes"], n_elves=game["n_elves"],
        n_goblins=game["n_goblins"], n_gifts=game["n_gifts"],
        n_roadblocks=config["n_roadblocks"], n_slow_tiles=config.get("n_slow_tiles", 0),
        slow_ticks=config.get("slow_ticks", 1), t_max=config["t_max"], graph=graph,
        gift_dests=gifts, default_elf_starts=[e["node"] for e in first["elves"]],
        default_goblin_starts=[g["node"] for g in first["goblins"]],
        destroy_ticks=config["destroy_ticks"], goblin_max_dwell=config["goblin_max_dwell"],
        coords={i: tuple(xy) for i, xy in enumerate(game.get("pos", []))},
    )


def observations_from_replay(game: dict, side: str):
    """Yield protocol observations, restoring transit origins and Goblin dwell.

    Frame moves describe the action at the previous tick. The replay omits
    transit.frm and dwell; track these from departures and prior frames.
    """
    if side not in ("elf", "goblin"):
        raise ValueError("side must be elf or goblin")
    spec = map_from_replay(game)
    destinations = {g["gid"]: g for g in game["gifts"]}
    blocks = {tuple(sorted(edge)) for edge in game["roadblocks"]}
    prior = {"elves": None, "goblins": None}
    dwell = [0] * spec.n_goblins
    for frame in game["frames"]:
        units = {}
        for key in ("elves", "goblins"):
            rows = []
            for i, unit in enumerate(frame[key]):
                transit = unit["transit"]
                old = prior[key][i] if prior[key] is not None else None
                if transit is not None:
                    transit = dict(transit)
                    if "frm" not in transit:
                        if old is None:
                            raise ValueError("first replay frame must start on nodes")
                        transit["frm"] = (old["transit"]["frm"] if old["transit"]
                                          else old["node"])
                row = {"idx": i, "node": unit["node"], "transit": transit}
                if key == "goblins":
                    if old is not None:
                        if (old["node"] is None or row["node"] != old["node"]
                                or unit["destroy_timer"] > old["destroy_timer"]):
                            dwell[i] = 0
                        elif old["destroy_timer"] == 0:
                            move = frame.get("moves", {}).get("goblin", [None] * spec.n_goblins)[i]
                            dwell[i] = (0 if move in spec.graph[old["node"]] else dwell[i] + 1)
                    row.update(destroy_timer=unit["destroy_timer"], dwell=dwell[i])
                elif side == "elf":
                    row["carry_count"] = len(unit["carrying"])
                rows.append(row)
            units[key] = rows
            prior[key] = rows
        mine = units["elves" if side == "elf" else "goblins"]
        my = []
        for unit in mine:
            node = unit["node"]
            legal = sorted(v for v in spec.graph[node]
                           if side == "goblin" or tuple(sorted((node, v))) not in blocks) \
                if node is not None else []
            my.append({"idx": unit["idx"], "node": node,
                       "transit": unit["transit"], "legal_targets": legal})
        gifts = []
        for gid, static in sorted(destinations.items()):
            gift = {"gid": gid, "status": frame["gift_status"][str(gid)]}
            if side == "elf":
                gift.update(dest=static["dest"], owner=static["owner"])
            gifts.append(gift)
        obs = {"tick": frame["tick"], "score": frame["score"],
               "roadblocks": game["roadblocks"], "elves": units["elves"],
               "goblins": units["goblins"], "gifts": gifts, "my": my, "slow_tiles": []}
        if side == "elf":
            obs["carrying"] = {str(i): list(e["carrying"]) for i, e in enumerate(frame["elves"])}
        yield obs
