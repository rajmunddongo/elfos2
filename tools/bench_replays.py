#!/usr/bin/env python3
"""Compare bots locally on map shapes imported from official replay exports.

    python tools/bench_replays.py /path/to/games old_bot.py mine --role both
    python tools/bench_replays.py /path/to/games old_bot.py mine --proc --jobs 1 --json

The first candidate is the baseline. Opponents default to greedy and baseline.
Each candidate gets identical imported maps and a fresh draft. Results are local
simulations, not new official scores or replays of the built-in opponents' moves.
Replay graphs already contain their effective slow-tile weights.
"""
import argparse
import json
import multiprocessing
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sim.play import ProcBot, load_bot, play_half  # noqa: E402
from sim.replay import map_from_replay  # noqa: E402
from tools.analyze_games import map_fingerprint  # noqa: E402


def select_maps(path, team="DROP-TABLE", version=None, source_opponent=None,
                source_role=None, limit=None):
    """Select the newest team version and one effective graph per map topology.

    Without source filters, the first export in filename order supplies each map.
    Paired exports can have different slow tiles: using one source ensures every
    candidate sees exactly the same effective graph, gifts and local seed.
    """
    path = Path(path)
    paths = sorted(path.glob("*.json")) if path.is_dir() else [path]
    entries, labels = [], set()
    for file in paths:
        game = json.loads(file.read_text())
        sides = {side: game[side] for side in ("elf", "goblin")}
        matches = [label for label in sides.values()
                   if label == team or label.startswith(team + "@")]
        if not matches:
            continue
        labels.update(matches)
        kind = game["config"]["graph_kind"]
        if kind == "grid" and game["config"].get("grid_walls", 0):
            kind = "walls"
        entries.append({
            "source_path": str(file.resolve()), "source_id": game["id"],
            "map": map_fingerprint(game), "kind": kind,
            "recorded": {**sides, "delivered": game.get("delivered"),
                         "n_gifts": game["n_gifts"], "ticks": game.get("ticks"),
                         "forfeit": game.get("forfeit")},
        })
    if not labels:
        raise ValueError("no replay exports for team " + team)
    if version is not None:
        label = team + "@" + str(version)
    elif "@" in team:
        label = team
    else:
        numbered = [(int(label.rsplit("@", 1)[1]), label) for label in labels
                    if label.startswith(team + "@") and label.rsplit("@", 1)[1].isdigit()]
        label = max(numbered)[1] if numbered else team
    if label not in labels:
        raise ValueError("no replay exports for " + label)
    maps = {}
    for entry in entries:
        recorded = entry["recorded"]
        sides = [side for side in ("elf", "goblin") if recorded[side] == label]
        if source_role is not None:
            sides = [side for side in sides if side == source_role]
        if not sides:
            continue
        if source_opponent is not None and not any(
                recorded["goblin" if side == "elf" else "elf"] == source_opponent
                for side in sides):
            continue
        maps.setdefault(entry["map"], entry)
    selected = list(maps.values())
    if limit is not None:
        selected = selected[:limit]
    if not selected:
        raise ValueError("no maps match the selected version and source filters")
    return label, selected


def _timing(bot):
    if not isinstance(bot, ProcBot):
        return None
    return {"late_ticks": bot.late_ticks, "max_tick_ms": bot.max_tick_ms,
            "draft_ms": dict(bot.draft_ms)}


def one_half(job):
    source, candidate, opponent_label, opponent, role, proc = job
    game = json.loads(Path(source["source_path"]).read_text())
    spec = map_from_replay(game)
    elf_name, goblin_name = (candidate, opponent) if role == "elf" else (opponent, candidate)
    elf = goblin = None
    started = time.perf_counter()
    try:
        elf = load_bot(elf_name, proc)()
        goblin = load_bot(goblin_name, proc)()
        result = play_half(spec, elf, goblin)
        timing = {"elf": _timing(elf), "goblin": _timing(goblin)}
    finally:
        for bot in (elf, goblin):
            if bot is not None and hasattr(bot, "close"):
                bot.close()
    return {
        "candidate": candidate, "opponent": opponent_label, "role": role,
        "source": source, "kind": spec.kind, "n_nodes": spec.n_nodes,
        "n_elves": spec.n_elves, "n_goblins": spec.n_goblins,
        "t_max": spec.t_max,
        "elf_bot": elf_name, "goblin_bot": goblin_name,
        "result": result, "delivery_fraction": result["delivered"] / spec.n_gifts,
        # This includes gifts being destroyed when the night ends.
        "unresolved_gifts": spec.n_gifts - result["delivered"] - result["destroyed"],
        "timing": timing, "elapsed_seconds": time.perf_counter() - started,
    }


def summarize(rows, candidates, opponents, roles):
    """Average each map equally and report improvement with the role's sign."""
    summaries = []
    for role in roles:
        for opponent in opponents:
            for kind in (None, "grid", "walls", "spatial"):
                baseline = [r for r in rows if r["candidate"] == candidates[0]
                            and r["role"] == role and r["opponent"] == opponent
                            and (kind is None or r["kind"] == kind)]
                if not baseline:
                    continue
                base_fraction = sum(r["delivery_fraction"] for r in baseline) / len(baseline)
                for candidate in candidates:
                    selected = [r for r in rows if r["candidate"] == candidate
                                and r["role"] == role and r["opponent"] == opponent
                                and (kind is None or r["kind"] == kind)]
                    fraction = sum(r["delivery_fraction"] for r in selected) / len(selected)
                    sign = 1 if role == "elf" else -1
                    summaries.append({
                        "candidate": candidate, "role": role, "opponent": opponent,
                        "kind": kind or "all", "maps": len(selected),
                        "delivery_fraction": fraction,
                        "improvement_pp": sign * 100 * (fraction - base_fraction),
                        "forfeits": sum(r["result"]["forfeit"] is not None for r in selected),
                        "invalid_draft_halves": sum(not all(
                            all(value) if isinstance(value, (tuple, list)) else value
                            for value in r["result"].get("draft", {}).values()) for r in selected),
                        "unresolved_gifts": sum(r.get("unresolved_gifts", 0) for r in selected),
                        "night_limit_halves": sum(r["result"].get("ticks") == r.get("t_max", -1)
                                                  for r in selected),
                        "late_ticks": sum(t["late_ticks"] for r in selected
                                          for t in r["timing"].values() if t is not None),
                        "max_tick_ms": max((t["max_tick_ms"] for r in selected
                                            for t in r["timing"].values() if t is not None),
                                           default=None),
                        "max_draft_ms": max((ms for r in selected for t in r["timing"].values()
                                             if t is not None for ms in t["draft_ms"].values()),
                                            default=None),
                    })
    return summaries


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("path", type=Path, help="replay export directory or JSON file")
    parser.add_argument("candidates", nargs="+", help="baseline first, followed by candidate bots")
    parser.add_argument("--opponents", nargs="+", default=["greedy", "baseline"],
                        help="local opponents; baseline means the first candidate")
    parser.add_argument("--role", choices=("elf", "goblin", "both"), default="both")
    parser.add_argument("--team", default="DROP-TABLE")
    parser.add_argument("--version", type=int, help="default: highest numbered team version")
    parser.add_argument("--source-opponent", help="select map exports against this recorded opponent")
    parser.add_argument("--source-role", choices=("elf", "goblin"),
                        help="select exports in which the recorded team plays this role")
    parser.add_argument("--limit", type=int, help="use the first N unique maps")
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--proc", action="store_true",
                        help="run Python file bots as subprocesses; built-ins stay in-process")
    parser.add_argument("--json", action="store_true", help="print full machine-readable report")
    args = parser.parse_args(argv)
    if args.jobs < 1 or (args.limit is not None and args.limit < 1):
        parser.error("--jobs and --limit must be positive")
    if len(set(args.candidates)) != len(args.candidates) or len(set(args.opponents)) != len(args.opponents):
        parser.error("candidate and opponent names must be distinct")
    bot_names = args.candidates + [name for name in args.opponents if name != "baseline"]
    if args.proc and any(":" in name for name in bot_names):
        parser.error("constant overrides are only supported in-process; omit --proc")
    try:
        version, maps = select_maps(args.path, args.team, args.version,
                                    args.source_opponent, args.source_role, args.limit)
    except (OSError, ValueError, KeyError) as error:
        parser.error(str(error))
    roles = ["elf", "goblin"] if args.role == "both" else [args.role]
    jobs = [(source, candidate, opponent, args.candidates[0] if opponent == "baseline" else opponent,
             role, args.proc) for source in maps for role in roles
            for opponent in args.opponents for candidate in args.candidates]
    if args.jobs == 1:
        rows = [one_half(job) for job in jobs]
    else:
        with multiprocessing.Pool(args.jobs) as pool:
            rows = pool.map(one_half, jobs, chunksize=1)
    summaries = summarize(rows, args.candidates, args.opponents, roles)
    report = {"mode": "local_simulation_on_replay_maps", "source_team": version,
              "maps": maps, "baseline": args.candidates[0],
              "summary": summaries, "rows": rows,
              "limitations": "Fresh local drafts and local opponents; these are not new official scores. "
                             "Exports omit the original seed and slow-tile list."}
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(f"Local simulation on {len(maps)} imported maps from {version}; {len(rows)} halves.")
        print("Official recorded scores are source metadata, not benchmark results.")
        print("role   opponent   kind     candidate  elf delivery  improvement  forfeits  late")
        for row in summaries:
            print(f"{row['role']:<6} {row['opponent']:<10} {row['kind']:<8} {row['candidate']}  "
                  f"{100 * row['delivery_fraction']:.2f}%  {row['improvement_pp']:+.2f} pp  "
                  f"{row['forfeits']}  {row['late_ticks']}")
    return report


if __name__ == "__main__":
    main()
