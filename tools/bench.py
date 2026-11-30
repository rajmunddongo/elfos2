#!/usr/bin/env python3
"""Play games between two bots over a set of seeds and print a table.

    python tools/bench.py mine greedy --seeds 0-23 --jobs 2
    python tools/bench.py mine path/to/other_bot.py --seeds 0-11 --nodes 600

A game is both halves of one map.  "A" is the first bot.  Per game: gifts each side
delivered as elf, and the margin (A minus B) as a share of the map's gifts.
A bot name is starter, random, greedy, mine or a path to a .py file.
"""
import argparse
import multiprocessing
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from sim.mapgen import generate_map          # noqa: E402
from sim.play import load_bot, parse_seeds, play_game   # noqa: E402


def one_game(job):
    seed, a, b, kind, elves, nodes, proc = job
    spec = generate_map(seed, kind, elves, nodes)
    t0 = time.perf_counter()
    res = play_game(spec, load_bot(a, proc), load_bot(b, proc))
    return (seed, spec.kind, spec.n_nodes, spec.n_elves, spec.n_goblins, spec.n_gifts,
            res["a"], res["b"], res["halves"][0]["ticks"], res["halves"][1]["ticks"],
            time.perf_counter() - t0)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("a")
    ap.add_argument("b")
    ap.add_argument("--seeds", default="0-11")
    ap.add_argument("--kind", choices=("grid", "walls", "spatial"))
    ap.add_argument("--elves", type=int)
    ap.add_argument("--nodes", type=int)
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--proc", action="store_true", help="run .py bots as subprocesses")
    ap.add_argument("--quiet", action="store_true", help="only the totals")
    args = ap.parse_args(argv)
    jobs = [(s, args.a, args.b, args.kind, args.elves, args.nodes, args.proc)
            for s in parse_seeds(args.seeds)]
    if args.jobs > 1:
        with multiprocessing.Pool(args.jobs) as pool:
            rows = pool.map(one_game, jobs, chunksize=1)
    else:
        rows = [one_game(j) for j in jobs]
    wins = draws = 0
    margin = 0.0
    by_kind = {}
    if not args.quiet:
        print("seed kind    nodes elves gob gifts |   A   B | margin  ticks")
    for seed, kind, n, elves, gob, gifts, a, b, ta, tb, dt in rows:
        m = (a - b) / gifts
        margin += m
        wins += a > b
        draws += a == b
        k = by_kind.setdefault(kind, [0, 0.0, 0.0, 0.0])
        k[0] += 1
        k[1] += m
        k[2] += a / gifts
        k[3] += b / gifts
        if not args.quiet:
            print("%4d %-7s %5d %5d %3d %5d | %3d %3d | %+.3f  %d/%d  (%.0fs)" % (
                seed, kind, n, elves, gob, gifts, a, b, m, ta, tb, dt))
    games = len(rows)
    print("%s vs %s: %d games, A wins %d, draws %d, losses %d, points %.3f, margin %+.3f" % (
        args.a, args.b, games, wins, draws, games - wins - draws,
        (wins + 0.5 * draws) / games, margin / games))
    for kind, (cnt, m, da, db) in sorted(by_kind.items()):
        print("  %-7s %2d games: A delivers %.0f%%, B delivers %.0f%%, margin %+.3f" % (
            kind, cnt, 100 * da / cnt, 100 * db / cnt, m / cnt))


if __name__ == "__main__":
    main()
