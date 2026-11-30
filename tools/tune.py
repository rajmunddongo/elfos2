#!/usr/bin/env python3
"""Compare settings of the bot, one role at a time.

    python tools/tune.py mine mine:LAMBDA=0.8 mine:LAMBDA=0.4 --seeds 0-23

For each candidate, over the seeds:
  elf vs greedy   share of gifts its elves deliver against goblins that only chase
  elf vs base     ... against the goblins of the first candidate (the baseline)
  gob vs greedy   share the nearest-gift elf delivers against its goblins (lower is better)
  gob vs base     share the baseline's elves deliver against its goblins (lower is better)
Every map counts the same.
"""
import argparse
import multiprocessing
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from sim.mapgen import generate_map          # noqa: E402
from sim.play import load_bot, parse_seeds, play_half   # noqa: E402

COLUMNS = ("elf vs greedy", "elf vs base", "gob vs greedy", "gob vs base")


def one(job):
    cand, base, seed, column, nodes = job
    spec = generate_map(seed, n_nodes=nodes)
    if column == "elf vs greedy":
        elf, gob = load_bot(cand)(), load_bot("greedy")()
    elif column == "elf vs base":
        elf, gob = load_bot(cand)(), load_bot(base)()
    elif column == "gob vs greedy":
        elf, gob = load_bot("greedy")(), load_bot(cand)()
    else:
        elf, gob = load_bot(base)(), load_bot(cand)()
    res = play_half(spec, elf, gob)
    return cand, column, spec.kind, res["delivered"] / res["n_gifts"]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("candidates", nargs="+", help="the first one is the baseline")
    ap.add_argument("--seeds", default="0-23")
    ap.add_argument("--nodes", type=int)
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--only", choices=("elf", "gob"), help="only the elf columns or only the goblin columns")
    args = ap.parse_args(argv)
    base = args.candidates[0]
    columns = [c for c in COLUMNS if not args.only or c.startswith(args.only)]
    jobs = [(cand, base, seed, column, args.nodes)
            for cand in args.candidates for column in columns for seed in parse_seeds(args.seeds)]
    with multiprocessing.Pool(args.jobs) as pool:
        out = pool.map(one, jobs, chunksize=1)
    table = {}
    kinds = {}
    for cand, column, kind, share in out:
        table.setdefault((cand, column), []).append(share)
        kinds.setdefault((cand, column, kind), []).append(share)
    width = max(len(c) for c in args.candidates)
    print(" " * width + "".join("%16s" % c for c in columns))
    for cand in args.candidates:
        print(cand.ljust(width) + "".join("%15.1f%%" % (100 * sum(v) / len(v))
                                          for v in (table[(cand, c)] for c in columns)))
        for kind in ("grid", "walls", "spatial"):
            if (cand, columns[0], kind) in kinds:
                print(("  " + kind).ljust(width) + "".join(
                    "%15.1f%%" % (100 * sum(v) / len(v)) for v in (kinds[(cand, c, kind)] for c in columns)))


if __name__ == "__main__":
    main()
