#!/usr/bin/env python3
"""Build data/practice_maps.json.gz from a folder of official practice exports.

    python3 -I tools/extract_practice.py /path/to/exports data/practice_maps.json.gz DROP-TABLE@7

Needs all six halves of every map for the named team version: it as elf and as goblin
against reference, heuristic and smart.  Our elf must have placed no slow tiles, so its
halves give the plain road weights; a built-in elf's tiles are read off the difference.
The exports are data: run this with -I so nothing in their folder is imported.
"""
import sys, json, gzip, glob, collections
SRC, OUT, TEAM = sys.argv[1], sys.argv[2], sys.argv[3]
games = [json.load(open(p)) for p in sorted(glob.glob(SRC + "/*.json"))]
by = collections.defaultdict(dict)
for d in games:
    us_elf = d["elf"] == TEAM
    if not us_elf and d["goblin"] != TEAM: continue
    opp = d["goblin"] if us_elf else d["elf"]
    by[d["n_nodes"]][(opp, "goblin" if us_elf else "elf")] = d        # role = the built-in's role
maps = []
for n in sorted(by):
    halves = by[n]
    assert len(halves) == 6, (n, sorted(halves))
    base = halves[("reference", "goblin")]                  # our elf half: we place no tiles
    for opp in ("heuristic", "smart"):
        assert halves[(opp, "goblin")]["graph"] == base["graph"], "our elf placed tiles?"
    cfg = base["config"]; st = cfg["slow_ticks"]
    edges = sorted((int(u), int(v), w) for u, nb in base["graph"].items() for v, w in nb.items() if int(u) < int(v))
    gifts = {g["gid"]: g["dest"] for g in base["gifts"]}
    kind = cfg["graph_kind"]
    if kind == "grid" and cfg.get("grid_walls", 0): kind = "walls"
    m = {"n_nodes": n, "kind": kind, "n_elves": base["n_elves"], "n_goblins": base["n_goblins"],
         "n_gifts": base["n_gifts"], "n_roadblocks": cfg["n_roadblocks"], "n_slow_tiles": cfg["n_slow_tiles"],
         "slow_ticks": st, "t_max": cfg["t_max"], "destroy_ticks": cfg["destroy_ticks"],
         "goblin_max_dwell": cfg["goblin_max_dwell"], "edges": edges,
         "gift_dests": [gifts[g] for g in sorted(gifts)], "bots": {}}
    assert sorted(gifts) == list(range(len(gifts)))
    for opp in ("reference", "heuristic", "smart"):
        g = halves[(opp, "goblin")]; e = halves[(opp, "elf")]
        assert {x["gid"]: x["dest"] for x in e["gifts"]} == gifts
        f0 = g["frames"][0]
        gob = {"starts": [x["node"] for x in f0["goblins"]], "roadblocks": [sorted(r) for r in g["roadblocks"]],
               "official": {"delivered": g["delivered"], "destroyed": g["destroyed"], "ticks": g["ticks"]}}
        # the built-in as elf: tiles from the effective graph, loadout in carry order, starts
        eg, bg = e["graph"], base["graph"]
        changed = {(int(u), int(v)) for u in eg for v in eg[u] if eg[u][v] != bg[u][v]}
        cand = {u for u in range(n) if any((u, int(v)) in changed for v in eg[str(u)])
                and all(w >= st for w in eg[str(u)].values())}
        assert all(u in cand or v in cand for u, v in changed), "tiles do not explain the graph"
        # A changed road names a tile for certain when only one end can be one.  Where both
        # ends can, any cover gives the same weights: take a small one (greedy).
        tset = {u if u in cand else v for u, v in changed if not (u in cand and v in cand)}
        left = {(u, v) for u, v in changed if u < v and u not in tset and v not in tset}
        while left:
            count = collections.Counter(x for e2 in left for x in e2)
            best = max(sorted(count), key=lambda x: count[x])
            tset.add(best)
            left = {e2 for e2 in left if best not in e2}
        tiles = sorted(tset)
        assert len(tiles) <= cfg["n_slow_tiles"], (n, opp, len(tiles), cfg["n_slow_tiles"])
        for u in eg:
            for v, w in eg[u].items():
                want = max(bg[u][v], st) if (int(u) in tset or int(v) in tset) else bg[u][v]
                assert w == want, (n, opp, u, v, w, want)
        f0 = e["frames"][0]
        owner = {x["gid"]: x["owner"] for x in e["gifts"]}
        load = []
        for i, el in enumerate(f0["elves"]):
            car = list(el["carrying"])
            assert all(owner[x] == i for x in car)
            car += sorted(x for x in gifts if owner[x] == i and x not in car)   # delivered at setup
            load.append(car)
        assert sorted(x for c in load for x in c) == sorted(gifts)
        elf = {"loadout": load, "tiles": tiles, "starts": [x["node"] for x in f0["elves"]],
               "our_goblin_starts": [x["node"] for x in f0["goblins"]],
               "our_roadblocks": [sorted(r) for r in e["roadblocks"]],
               "official": {"delivered": e["delivered"], "destroyed": e["destroyed"], "ticks": e["ticks"]}}
        m["bots"][opp] = {"goblin": gob, "elf": elf}
    maps.append(m)
blob = json.dumps({"source": TEAM, "maps": maps}, separators=(",", ":")).encode()
with open(OUT, "wb") as raw:                               # no file name or time in the header
    with gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as f:
        f.write(blob)
print(len(maps), "maps", len(blob), "bytes raw")
for m in maps:
    print(m["n_nodes"], m["kind"], "E%d G%d gifts %d edges %d" % (m["n_elves"], m["n_goblins"], m["n_gifts"], len(m["edges"])),
          {o: (b["goblin"]["official"]["delivered"], b["elf"]["official"]["delivered"]) for o, b in m["bots"].items()},
          "ref elf starts", m["bots"]["reference"]["elf"]["starts"], "tiles", {o: len(b["elf"]["tiles"]) for o, b in m["bots"].items()},
          "blocks", {o: len(b["goblin"]["roadblocks"]) for o, b in m["bots"].items()})
