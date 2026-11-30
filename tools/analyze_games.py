#!/usr/bin/env python3
"""Summarize downloaded Sleigh & Seek replays without running or modifying a bot.

    python tools/analyze_games.py /path/to/sleigh-and-seek-games
    python tools/analyze_games.py /path/to/games --json

Replay frames are recorded game state, not bot-protocol observations. Their moves
and positions reveal behavior; they do not record response latency or the reason
for a stay. Percentages average each map equally, as the practice rules require.
"""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path


def map_fingerprint(game):
    """Pair halves despite different IDs, loadouts, and Elf-placed slow tiles.

    Replay road weights already include each half's chosen slow tiles. Hash the
    topology and positions instead of those weights so the two drafts still pair.
    """
    payload = {
        "config": game.get("config", {}),
        "graph": {u: sorted(neighbors) for u, neighbors in game["graph"].items()},
        "pos": game.get("pos"),
        "gifts": sorted((g["gid"], g["dest"]) for g in game["gifts"]),
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()[:16]


def _longest_cycle(arrivals):
    """Find repeated cycles of 2-8 arrivals while the carrying list stays fixed."""
    best = None
    for period in range(2, 9):
        matched = 0
        for i in range(period, len(arrivals)):
            old, now = arrivals[i - period], arrivals[i]
            # Checking every adjacent carry list also breaks runs on deliveries/catches.
            if old[1:] == now[1:] and arrivals[i - 1][2] == now[2]:
                matched += 1
            else:
                matched = 0
            count = matched + period
            if matched >= period:
                start = i - count + 1
                candidate = {
                    "start": arrivals[start][0], "end": now[0],
                    "ticks": now[0] - arrivals[start][0], "arrivals": count,
                    "nodes": [a[1] for a in arrivals[start:start + period]],
                }
                if best is None or candidate["ticks"] > best["ticks"]:
                    best = candidate
    return best


def elf_behavior(frames, idx):
    """Measure active stays, unchanged-loadout spans, and repeated arrival cycles."""
    stay_start = progress_start = None
    longest_stay = longest_no_progress = None
    arrivals = []
    previous_arrival = None
    previous = None
    for frame in frames:
        elf = frame["elves"][idx]
        tick, node, carry = frame["tick"], elf["node"], tuple(elf["carrying"])
        if carry and node is not None:
            arrival = (node, carry)
            if arrival != previous_arrival:
                arrivals.append((tick, node, carry))
                previous_arrival = arrival
        else:
            # Transit does not end an arrival sequence; an empty elf does.
            if not carry:
                previous_arrival = None
        if not carry:
            stay_start = progress_start = None
        if previous is not None:
            prev_tick, prev_node, prev_carry = previous
            if carry and prev_carry and node is not None and node == prev_node:
                if stay_start is None:
                    stay_start = prev_tick
                span = {"start": stay_start, "end": tick, "ticks": tick - stay_start,
                        "node": node, "gifts": len(carry)}
                if longest_stay is None or span["ticks"] > longest_stay["ticks"]:
                    longest_stay = span
            else:
                stay_start = None
            if carry and carry == prev_carry:
                if progress_start is None:
                    progress_start = prev_tick
                span = {"start": progress_start, "end": tick,
                        "ticks": tick - progress_start, "gifts": len(carry)}
                if longest_no_progress is None or span["ticks"] > longest_no_progress["ticks"]:
                    longest_no_progress = span
            else:
                progress_start = None
        previous = (tick, node, carry)
    return {
        "idx": idx, "remaining": len(frames[-1]["elves"][idx]["carrying"]),
        "longest_stay": longest_stay, "longest_no_progress": longest_no_progress,
        "longest_cycle": _longest_cycle(arrivals),
    }


def goblin_behavior(frames):
    """Count free node co-location, including ineffective meetings with empty elves."""
    free = crowded = empty_contacts = 0
    for frame in frames:
        units = [g for g in frame["goblins"] if g["node"] is not None
                 and not g.get("destroy_timer") and g.get("destroying_gift") is None]
        nodes = Counter(g["node"] for g in units)
        free += len(units)
        crowded += sum(count - 1 for count in nodes.values())
        empty_nodes = {e["node"] for e in frame["elves"]
                       if e["node"] is not None and not e["carrying"]}
        empty_contacts += sum(g["node"] in empty_nodes for g in units)
    return {"free_node_unit_frames": free, "duplicate_node_unit_frames": crowded,
            "empty_elf_contact_unit_frames": empty_contacts}


def analyze_game(game, team="DROP-TABLE"):
    elf_label, goblin_label = game["elf"], game["goblin"]
    owns_elf = elf_label == team or elf_label.startswith(team + "@")
    owns_goblin = goblin_label == team or goblin_label.startswith(team + "@")
    if owns_elf == owns_goblin:
        return None
    side = "elf" if owns_elf else "goblin"
    frames = game["frames"]
    cfg = game.get("config", {})
    kind = cfg.get("graph_kind", "unknown")
    if kind == "grid" and cfg.get("grid_walls", 0) > 0:
        kind = "walls"
    final = frames[-1]
    status = Counter(final["gift_status"].values())
    catches = sum(sum(previous["gift_status"].get(g) == "carried"
                      and state in ("destroying", "destroyed")
                      for g, state in frame["gift_status"].items())
                  for previous, frame in zip(frames, frames[1:]))
    return {
        "id": game["id"], "side": side,
        "team": elf_label if owns_elf else goblin_label,
        "opponent": goblin_label if owns_elf else elf_label,
        "map": map_fingerprint(game), "kind": kind,
        "n_nodes": game["n_nodes"], "n_elves": game["n_elves"],
        "n_gifts": game["n_gifts"], "delivered": game["delivered"],
        "delivery_fraction": game["delivered"] / game["n_gifts"],
        "destroyed": game["destroyed"], "catches": catches,
        "remaining": status["carried"], "destroying": status["destroying"],
        "ticks": game["ticks"], "t_max": cfg.get("t_max"),
        "forfeit": game.get("forfeit"), "forfeit_reason": game.get("forfeit_reason"),
        "elves": [elf_behavior(frames, i) for i in range(game["n_elves"])],
        "goblins": goblin_behavior(frames),
    }


def summarize(records):
    groups = defaultdict(list)
    for record in records:
        groups[(record["team"], record["opponent"], record["map"])].append(record)
    pairs, unpaired = [], []
    for (team, opponent, fingerprint), halves in sorted(groups.items()):
        elves = [h for h in halves if h["side"] == "elf"]
        goblins = [h for h in halves if h["side"] == "goblin"]
        if len(elves) != 1 or len(goblins) != 1:
            unpaired.extend(h["id"] for h in halves)
            continue
        elf, goblin = elves[0], goblins[0]
        a, b = elf["delivered"], goblin["delivered"]
        pairs.append({"team": team, "opponent": opponent, "map": fingerprint,
                      "elf_id": elf["id"], "goblin_id": goblin["id"],
                      "result": "win" if a > b else "loss" if a < b else "draw",
                      "margin": (a - b) / elf["n_gifts"]})
    opponents = []
    for opponent in sorted({r["opponent"] for r in records}):
        games = [p for p in pairs if p["opponent"] == opponent]
        roles = {}
        for side in ("elf", "goblin"):
            halves = [r for r in records if r["opponent"] == opponent and r["side"] == side]
            roles[side] = {
                "halves": len(halves),
                "delivery_fraction": sum(h["delivery_fraction"] for h in halves) / len(halves)
                if halves else None,
            }
        wins = sum(p["result"] == "win" for p in games)
        draws = sum(p["result"] == "draw" for p in games)
        opponents.append({"opponent": opponent, "games": len(games), "wins": wins,
                          "draws": draws, "losses": len(games) - wins - draws,
                          "points": (wins + 0.5 * draws) / len(games) if games else None,
                          "margin": sum(p["margin"] for p in games) / len(games) if games else None,
                          "roles": roles})
    by_kind = []
    for kind in sorted({r["kind"] for r in records}):
        roles = {}
        for side in ("elf", "goblin"):
            halves = [r for r in records if r["kind"] == kind and r["side"] == side]
            roles[side] = {"halves": len(halves), "delivery_fraction":
                           sum(h["delivery_fraction"] for h in halves) / len(halves)
                           if halves else None}
        by_kind.append({"kind": kind, "roles": roles})
    return {"halves": len(records), "paired_games": len(pairs), "opponents": opponents,
            "by_kind": by_kind,
            "unpaired": unpaired, "forfeits": [r for r in records if r["forfeit"]],
            "games": pairs, "records": records,
            "timing": "Replay frames contain no response latency; stays alone do not prove timeouts."}


def print_report(report, limit):
    print(f"{report['halves']} halves, {report['paired_games']} paired games, "
          f"{len(report['forfeits'])} forfeits, {len(report['unpaired'])} unpaired halves")
    print("opponent     games  W/D/L      points  margin    our elf  opposing elf")
    for row in report["opponents"]:
        points = f"{row['points']:.3f}" if row["points"] is not None else "n/a"
        margin = f"{row['margin']:+.3f}" if row["margin"] is not None else "n/a"
        fractions = [row["roles"][s]["delivery_fraction"] for s in ("elf", "goblin")]
        roles = [f"{100 * value:.1f}%" if value is not None else "n/a" for value in fractions]
        print(f"{row['opponent']:<12} {row['games']:>5}  "
              f"{row['wins']}/{row['draws']}/{row['losses']:<6} {points:>6}  {margin:>6}  "
              f"{roles[0]:>8}  {roles[1]:>12}")
    print("map kind     our elf  opposing elf")
    for row in report["by_kind"]:
        fractions = [row["roles"][s]["delivery_fraction"] for s in ("elf", "goblin")]
        roles = [f"{100 * value:.1f}%" if value is not None else "n/a" for value in fractions]
        print(f"{row['kind']:<12} {roles[0]:>7}  {roles[1]:>12}")
    unfinished = [r for r in report["records"] if r["side"] == "elf" and r["remaining"]]
    print(f"Unfinished elf halves: {len(unfinished)}; carried gifts at the end: "
          f"{sum(r['remaining'] for r in unfinished)}")
    for row in sorted(unfinished, key=lambda r: -r["remaining"]):
        print(f"  {row['id']} vs {row['opponent']}: {row['remaining']} remaining, "
              f"{row['ticks']}/{row['t_max']} ticks ({row['kind']}, {row['n_elves']} elves)")
    for metric, label in (("longest_stay", "Longest active stays"),
                          ("longest_cycle", "Longest repeated arrival cycles")):
        cases = [(r, elf, elf[metric]) for r in report["records"] if r["side"] == "elf"
                 for elf in r["elves"] if elf[metric]]
        print(label + ":")
        for row, elf, span in sorted(cases, key=lambda x: -x[2]["ticks"])[:limit]:
            nodes = span.get("nodes", [span.get("node")])
            print(f"  {row['id']} elf {elf['idx']}: ticks {span['start']}-{span['end']} "
                  f"({span['ticks']} ticks), nodes {nodes}")
    print(report["timing"])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("path", type=Path, help="replay JSON file or directory")
    parser.add_argument("--team", default="DROP-TABLE")
    parser.add_argument("--json", action="store_true", help="print full machine-readable analysis")
    parser.add_argument("--limit", type=int, default=5, help="number of behavior examples")
    args = parser.parse_args(argv)
    paths = sorted(args.path.glob("*.json")) if args.path.is_dir() else [args.path]
    if not paths:
        parser.error("no replay JSON files found")
    records = []
    for path in paths:
        with path.open(encoding="utf-8") as stream:
            record = analyze_game(json.load(stream), args.team)
        if record is not None:
            records.append(record)
    if not records:
        parser.error(f"no halves involving team {args.team!r}")
    report = summarize(records)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print_report(report, max(0, args.limit))


if __name__ == "__main__":
    main()
