#!/usr/bin/env python3
"""Play a bot on the 12 official practice maps against clones of the built-in bots.

    python tools/bench_practice.py                      # bot/bot.py, both roles
    python tools/bench_practice.py old.py mine --role elf --maps 474,851
    python tools/bench_practice.py mine:LAMBDA=0.8 --opponents reference --jobs 1

The maps, the built-in bots' draft choices and the official scores come from
data/practice_maps.json.gz (built from our exports of DROP-TABLE@7's practice games).

Opponents when we play the elves:   reference, heuristic   (exact goblin clones)
Opponents when we play the goblins: reference              (exact elf clone)
                                    smart~, heuristic~     (a rusher with that bot's
                                    recorded loadout, slow tiles and starts)
The smart goblin has no clone.  Built-in drafts are replayed as recorded, so they do
not react to a changed draft of ours; `official` is what version 7 scored on the site.
"""
import argparse
import gzip
import json
import multiprocessing
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from sim.clones import HeuristicGoblin, ReferenceGoblin, RusherElf  # noqa: E402
from sim.mapgen import MapSpec  # noqa: E402
from sim.play import load_bot, play_half  # noqa: E402

FIXTURE = os.path.join(ROOT, "data", "practice_maps.json.gz")
GOBLINS = {"reference": ("reference", ReferenceGoblin), "heuristic": ("heuristic", HeuristicGoblin)}
ELVES = {"reference": "reference", "smart~": "smart", "heuristic~": "heuristic"}


def load_maps(path=FIXTURE):
    with gzip.open(path, "rb") as f:
        return json.loads(f.read().decode())["maps"]


def spec_of(m) -> MapSpec:
    graph = {v: {} for v in range(m["n_nodes"])}
    for u, v, w in m["edges"]:
        graph[u][v] = w
        graph[v][u] = w
    ref = m["bots"]["reference"]
    return MapSpec(
        seed=m["n_nodes"], kind=m["kind"], n_nodes=m["n_nodes"], n_elves=m["n_elves"],
        n_goblins=m["n_goblins"], n_gifts=m["n_gifts"], n_roadblocks=m["n_roadblocks"],
        n_slow_tiles=m["n_slow_tiles"], slow_ticks=m["slow_ticks"], t_max=m["t_max"],
        graph=graph, gift_dests=dict(enumerate(m["gift_dests"])),
        default_elf_starts=list(ref["elf"]["starts"]),
        default_goblin_starts=list(ref["goblin"]["starts"]),
        destroy_ticks=m["destroy_ticks"], goblin_max_dwell=m["goblin_max_dwell"])


def opponent(m, role, name):
    """(bot instance, official score of version 7 in that half) for our `role`."""
    if role == "elf":
        key, cls = GOBLINS[name]
        rec = m["bots"][key]["goblin"]
        return cls({"starts": rec["starts"], "roadblocks": rec["roadblocks"]}), rec["official"]
    rec = m["bots"][ELVES[name]]["elf"]
    return RusherElf({"loadout": rec["loadout"], "tiles": rec["tiles"],
                      "starts": rec["starts"]}), rec["official"]


def one_half(job):
    m, candidate, role, name, max_ticks = job
    spec = spec_of(m)
    other, official = opponent(m, role, name)
    mine = load_bot(candidate)()
    started = time.perf_counter()
    try:
        elf, goblin = (mine, other) if role == "elf" else (other, mine)
        res = play_half(spec, elf, goblin, max_ticks)
    finally:
        if hasattr(mine, "close"):
            mine.close()
    draft_ok = all(all(v) if isinstance(v, (tuple, list)) else v for v in res["draft"].values())
    return {"n_nodes": m["n_nodes"], "kind": m["kind"], "n_elves": m["n_elves"],
            "n_goblins": m["n_goblins"], "n_gifts": m["n_gifts"], "candidate": candidate,
            "role": role, "opponent": name, "delivered": res["delivered"],
            "destroyed": res["destroyed"], "ticks": res["ticks"], "t_max": m["t_max"],
            "forfeit": res["forfeit"], "draft_ok": draft_ok, "official": official["delivered"],
            "seconds": time.perf_counter() - started}


def run(candidates, roles, opponents=None, maps=None, jobs=2, max_ticks=None, path=FIXTURE):
    data = load_maps(path)
    if maps:
        data = [m for m in data if m["n_nodes"] in maps]
    work = []
    for m in data:
        for role in roles:
            for name in (GOBLINS if role == "elf" else ELVES):
                if opponents and name not in opponents:
                    continue
                for candidate in candidates:
                    work.append((m, candidate, role, name, max_ticks))
    if jobs == 1 or len(work) < 2:
        return [one_half(j) for j in work]
    with multiprocessing.Pool(jobs) as pool:
        return pool.map(one_half, work, chunksize=1)


def summarize(rows, candidates):
    """One line per (role, opponent, candidate): mean delivered share, maps averaged equally."""
    out = []
    keys = sorted({(r["role"], r["opponent"]) for r in rows})
    for role, name in keys:
        for candidate in candidates:
            sel = [r for r in rows if (r["role"], r["opponent"], r["candidate"]) == (role, name, candidate)]
            if not sel:
                continue
            out.append({"role": role, "opponent": name, "candidate": candidate, "maps": len(sel),
                        "share": sum(r["delivered"] / r["n_gifts"] for r in sel) / len(sel),
                        "official": sum(r["official"] / r["n_gifts"] for r in sel) / len(sel),
                        "delivered": sum(r["delivered"] for r in sel),
                        "gifts": sum(r["n_gifts"] for r in sel),
                        "left": sum(r["n_gifts"] - r["delivered"] - r["destroyed"] for r in sel),
                        "forfeits": sum(r["forfeit"] is not None for r in sel),
                        "bad_drafts": sum(not r["draft_ok"] for r in sel)})
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("candidates", nargs="*", default=["mine"])
    ap.add_argument("--role", choices=("elf", "goblin", "both"), default="both")
    ap.add_argument("--opponents", nargs="+")
    ap.add_argument("--maps", help="comma-separated node counts, e.g. 474,851")
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--max-ticks", type=int)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    roles = ["elf", "goblin"] if args.role == "both" else [args.role]
    maps = {int(x) for x in args.maps.split(",")} if args.maps else None
    rows = run(args.candidates, roles, args.opponents, maps, args.jobs, args.max_ticks)
    if args.json:
        print(json.dumps({"rows": rows, "summary": summarize(rows, args.candidates)}, indent=1))
        return rows
    rows.sort(key=lambda r: (r["role"], r["opponent"], r["n_nodes"], args.candidates.index(r["candidate"])))
    for r in rows:
        note = "" if r["forfeit"] is None else " FORFEIT " + r["forfeit"]
        if not r["draft_ok"]:
            note += " BAD-DRAFT"
        print("%-6s vs %-10s %4d %-7s E%d G%-2d  %-14s delivered %3d/%-3d destroyed %3d ticks %4d/%-4d"
              "  official %3d  (%.0fs)%s" % (
                  r["role"], r["opponent"], r["n_nodes"], r["kind"], r["n_elves"], r["n_goblins"],
                  r["candidate"], r["delivered"], r["n_gifts"], r["destroyed"], r["ticks"],
                  r["t_max"], r["official"], r["seconds"], note), flush=True)
    print()
    for s in summarize(rows, args.candidates):
        print("%-6s vs %-10s %-14s elves deliver %5.1f%% over %2d maps (official v7 %5.1f%%)  "
              "%d/%d gifts, %d left, %d forfeits, %d bad drafts" % (
                  s["role"], s["opponent"], s["candidate"], 100 * s["share"], s["maps"],
                  100 * s["official"], s["delivered"], s["gifts"], s["left"], s["forfeits"],
                  s["bad_drafts"]))
    return rows


if __name__ == "__main__":
    main()
