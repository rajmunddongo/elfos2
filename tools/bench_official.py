#!/usr/bin/env python3
"""Compare bots on new maps using the unmodified Sleigh & Seek player kit.

    python3 tools/bench_official.py old_bot.py bot/bot.py --seeds 0-11 --json
    python3 tools/bench_official.py old_bot.py candidate.py --in-process --jobs 2

The first candidate is the baseline; opponents default to random and baseline.
Subprocess mode uses the kit's protocol runner and site deadlines. In-process
mode requires a Bot.handle interface and is strength screening without enforced
timeouts. The resolved seeds are included in every report for repeatable trials.
"""
from __future__ import annotations

import argparse
import copy
import dataclasses
import hashlib
import importlib
import importlib.util
import json
import multiprocessing
from pathlib import Path
import random
import sys
import time

# Imports from the read-only kit must not create __pycache__ in Downloads.
sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
DEFAULT_KIT = Path.home() / "Downloads" / "sleigh-and-seek-player-kit"
_KIT = None
_MAPS = {}
_BOT_MODULES = {}


def load_kit(path):
    """Load the supplied engine lazily so summary tests do not require the kit."""
    global _KIT
    path = Path(path).resolve()
    if _KIT is not None:
        if _KIT[0] != path:
            raise ValueError("one player-kit directory may be used per process")
        return _KIT[1]
    for filename in ("game/engine.py", "protocol/game_loop.py", "harness/maps.py"):
        if not (path / filename).is_file():
            raise ValueError("not a player-kit directory: " + str(path))
    existing = sys.modules.get("game")
    if existing is not None and Path(existing.__file__).resolve().parent != path / "game":
        raise ValueError("another game package is already imported")
    sys.path.insert(0, str(path))
    kit = {name: importlib.import_module(name) for name in (
        "game.config", "game.graph_gen", "harness.maps", "protocol.base",
        "protocol.game_loop", "protocol.runner")}
    _KIT = (path, kit)
    return kit


def resolve_seeds(text, kit, kind=None, elves=None):
    maps = kit["harness.maps"]
    if text.startswith("random:"):
        count = int(text[7:])
        if count < 1:
            raise ValueError("random seed count must be positive")
        combos = [c for c in maps.COMBOS if kind in (None, c[0]) and elves in (None, c[1])]
        rng = random.SystemRandom()
        return [maps.league_seed(combos[i % len(combos)], rng) for i in range(count)]
    if kind is not None or elves is not None:
        raise ValueError("--map and --elves select random maps; fixed seeds select their own maps")
    seeds = []
    for part in text.split(","):
        a, separator, b = part.partition("-")
        first, last = int(a), int(b) if separator else int(a)
        if first < 0 or last < first:
            raise ValueError("seeds must be nonnegative and ranges ascending")
        seeds.extend(range(first, last + 1))
    if not seeds or len(seeds) != len(set(seeds)):
        raise ValueError("provide at least one seed without duplicates")
    return seeds


def _wire(value, parse_float=None):
    kwargs = {"parse_float": parse_float} if parse_float else {}
    return json.loads(json.dumps(value), **kwargs)


def _bot_module(path):
    path = str(Path(path).resolve())
    source = Path(path).read_bytes()
    digest = hashlib.sha256(source).hexdigest()
    identity = (path, digest)
    if identity not in _BOT_MODULES:
        name = "_official_bench_bot_" + hashlib.sha256((path + digest).encode()).hexdigest()
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        # Execute exactly the bytes whose hash identifies this module, bypassing
        # any pre-existing bytecode cache with a coarse timestamp.
        exec(compile(source, path, "exec"), module.__dict__)
        if not hasattr(module, "Bot"):
            raise ValueError("in-process mode needs Bot.handle: " + path)
        _BOT_MODULES[identity] = module
    return _BOT_MODULES[identity]


class HandlePolicy:
    """JSON-message adapter for fast, explicitly untimed strength screening."""
    def __init__(self, path, side, kit):
        self.bot = _bot_module(path).Bot()
        self.side, self.kit = side, kit
        self.name, self.fault, self.forfeited = str(path), None, None

    def _reply(self, message, expect):
        reply = self.bot.handle(_wire(message))
        reply = _wire(reply, self.kit["protocol.runner"]._number)
        if isinstance(reply, dict) and reply.get("type", expect) != expect:
            reply = None                       # a reply to another request is skipped by the runner
        self.fault = "late" if reply is None else None if isinstance(reply, dict) else "malformed"
        return reply if isinstance(reply, dict) else {}

    def reset(self, static):
        self._n_units = len(static["my_units"])
        reply = self._reply({"type": "init", "static": static}, "ready")
        if isinstance(reply.get("name"), str) and reply["name"]:
            self.name = reply["name"][:60]

    def _ask(self, kind, view):
        return self._reply({"type": kind, "view": view}, kind)

    def choose_loadout(self, view):
        try:
            return {int(e): gids for e, gids in self._ask("loadout", view)["loadout"].items()}
        except (KeyError, TypeError, ValueError, AttributeError):
            self.fault = self.fault or "malformed"
            return None

    def goblin_setup(self, view):
        return self._ask("goblin_setup", view)

    def choose_elf_starts(self, view):
        return self._ask("elf_starts", view).get("starts")

    def place_slow_tiles(self, view):
        return self._ask("slow_tiles", view).get("tiles") or []

    def act(self, obs):
        reply = self._reply({"type": "obs", "obs": obs}, "action")
        if self.fault:
            return [None] * self._n_units
        if type(reply.get("tick")) is not int:
            self.forfeited = "action without its tick (echo obs.tick)"
            raise self.kit["protocol.game_loop"].Forfeit(self.side, self.forfeited)
        if reply["tick"] != obs["tick"]:
            self.fault = "late"
            return [None] * self._n_units
        moves = reply.get("moves")
        if not isinstance(moves, list) or not all(m is None or type(m) is int for m in moves):
            self.fault = "malformed"
        elif len(moves) != self._n_units:
            self.fault = "wrong count"
        return [None] * self._n_units if self.fault else moves

    def game_over(self, result):
        self.bot.handle(_wire({"type": "game_over", "result": result}))

    def close(self):
        if hasattr(self.bot, "close"):
            self.bot.close()


class MeasuredPolicy:
    """Measure the unchanged official runner's calls, including JSON and pipe costs."""
    def __init__(self, policy, enforced):
        self.policy = policy
        self.timing = {"timeout_enforced": enforced, "obs_count": 0,
                       "max_tick_ms": 0.0, "total_tick_ms": 0.0, "draft_ms": {}}

    def __getattr__(self, name):
        return getattr(self.policy, name)

    def _call(self, name, arg):
        started = time.perf_counter()
        try:
            return getattr(self.policy, name)(arg)
        finally:
            elapsed = 1000 * (time.perf_counter() - started)
            if name == "act":
                self.timing["obs_count"] += 1
                self.timing["max_tick_ms"] = max(self.timing["max_tick_ms"], elapsed)
                self.timing["total_tick_ms"] += elapsed
            else:
                self.timing["draft_ms"][name] = elapsed

    def reset(self, static):
        return self._call("reset", static)

    def choose_loadout(self, view):
        return self._call("choose_loadout", view)

    def goblin_setup(self, view):
        return self._call("goblin_setup", view)

    def choose_elf_starts(self, view):
        return self._call("choose_elf_starts", view)

    def place_slow_tiles(self, view):
        return self._call("place_slow_tiles", view)

    def act(self, obs):
        return self._call("act", obs)


def policy_for(name, side, config, kit, in_process):
    if name == "random":
        return MeasuredPolicy(kit["protocol.base"].RandomPolicy(), False)
    path = Path(name).resolve()
    if in_process:
        policy = HandlePolicy(path, side, kit)
    else:
        policy = kit["protocol.runner"].SubprocessBotPolicy(
            [sys.executable, "-B", "-u", str(path)], side, config, name=str(path), cwd=str(path.parent))
    return MeasuredPolicy(policy, not in_process)


def run_half(kit_path, config, scenario, candidate, opponent_label, opponent, role,
             in_process=False, log_dir=None, fingerprint=None):
    kit = load_kit(kit_path)
    elf_name, goblin_name = (candidate, opponent) if role == "elf" else (opponent, candidate)
    elf = policy_for(elf_name, "elf", config, kit, in_process)
    try:
        goblin = policy_for(goblin_name, "goblin", config, kit, in_process)
    except BaseException:
        elf.close()
        raise
    started = time.perf_counter()
    result, log = kit["protocol.game_loop"].play_game(
        config, elf, goblin, scenario=copy.deepcopy(scenario), seed=config.seed, record=bool(log_dir))
    row = {"candidate": candidate, "opponent": opponent_label, "role": role,
           "seed": config.seed, "map": fingerprint,
           "kind": "walls" if config.graph_kind == "grid" and config.grid_walls else config.graph_kind,
           "n_nodes": config.n_nodes, "n_elves": config.n_elves, "n_goblins": config.n_goblins,
           "n_gifts": config.n_gifts, "t_max": config.t_max, "config": dataclasses.asdict(config),
           "elf_bot": elf_name, "goblin_bot": goblin_name, "result": result,
           "delivery_fraction": result["delivered"] / result["n_gifts"],
           "score_fraction": result["score"] / result["n_gifts"],
           "unresolved_gifts": result["n_gifts"] - result["delivered"] - result["destroyed"],
           "timing": {"elf": elf.timing, "goblin": goblin.timing},
           "elapsed_seconds": time.perf_counter() - started}
    if log_dir:
        path = Path(log_dir)
        path.mkdir(parents=True, exist_ok=True)
        case = hashlib.sha256(json.dumps([candidate, opponent_label, role]).encode()).hexdigest()[:10]
        identity = f"seed{config.seed}-{role}-{case}"
        target = path / (identity + ".json")
        target.write_text(json.dumps({"id": identity, "kind": "local", "game": 1,
                                     "elf": elf_name, "goblin": goblin_name, **log, **result},
                                    separators=(",", ":")), encoding="utf-8")
        row["log"] = str(target.resolve())
    return row


def one_half(job):
    kit_path, seed, candidate, opponent_label, opponent, role, in_process, log_dir = job
    kit = load_kit(kit_path)
    if seed not in _MAPS:
        config = dataclasses.replace(kit["harness.maps"].league_config(seed), seed=seed)
        scenario = kit["game.graph_gen"].generate_scenario(config)
        raw = json.dumps(dataclasses.asdict(scenario), sort_keys=True, separators=(",", ":"))
        _MAPS[seed] = (config, scenario, hashlib.sha256(raw.encode()).hexdigest()[:16])
    config, scenario, fingerprint = _MAPS[seed]
    return run_half(kit_path, config, scenario, candidate, opponent_label, opponent, role,
                    in_process, log_dir, fingerprint)


def summarize(rows, candidates, opponents, roles):
    summary = []
    for role in roles:
        for opponent in opponents:
            for kind in ("all", "grid", "walls", "spatial"):
                group = [r for r in rows if r["role"] == role and r["opponent"] == opponent
                         and (kind == "all" or r["kind"] == kind)]
                base = [r for r in group if r["candidate"] == candidates[0]]
                if not base:
                    continue
                baseline = sum(r["delivery_fraction"] for r in base) / len(base)
                for candidate in candidates:
                    selected = [r for r in group if r["candidate"] == candidate]
                    if not selected:
                        continue
                    fraction = sum(r["delivery_fraction"] for r in selected) / len(selected)
                    faults = {}
                    for row in selected:
                        for side, values in row["result"].get("faults", {}).items():
                            dest = faults.setdefault(side, {})
                            for name, value in values.items():
                                if name == "draft":
                                    dest.setdefault(name, []).extend(value)
                                else:
                                    dest[name] = dest.get(name, 0) + value
                    timing = [t for r in selected for t in r.get("timing", {}).values()]
                    summary.append({"candidate": candidate, "opponent": opponent, "role": role,
                        "kind": kind, "maps": len(selected), "delivery_fraction": fraction,
                        "improvement_pp": (1 if role == "elf" else -1) * 100 * (fraction - baseline),
                        "forfeits": sum(r["result"].get("forfeit") is not None for r in selected),
                        "candidate_forfeits": sum(r["result"].get("forfeit") == role for r in selected),
                        "faults": faults, "unresolved_gifts": sum(r["unresolved_gifts"] for r in selected),
                        "night_limit_halves": sum(r["result"]["ticks"] == r["t_max"] for r in selected),
                        "max_tick_ms": max((t["max_tick_ms"] for t in timing), default=None),
                        "max_draft_ms": max((ms for t in timing for ms in t["draft_ms"].values()), default=None)})
    return summary


def game_summaries(rows, candidates, opponents):
    games, summaries = [], []
    for candidate in candidates:
        for opponent in opponents:
            pairs = {}
            for row in rows:
                if row["candidate"] == candidate and row["opponent"] == opponent:
                    pairs.setdefault(row["seed"], {})[row["role"]] = row
            selected = []
            for seed, halves in pairs.items():
                if set(halves) != {"elf", "goblin"}:
                    continue
                a, b = halves["elf"]["result"]["score"], halves["goblin"]["result"]["score"]
                game = {"candidate": candidate, "opponent": opponent, "seed": seed,
                        "result": "win" if a > b else "loss" if a < b else "draw",
                        "elf_score": a, "opposing_elf_score": b,
                        "margin": (a - b) / halves["elf"]["n_gifts"]}
                selected.append(game)
                games.append(game)
            if selected:
                wins = sum(g["result"] == "win" for g in selected)
                draws = sum(g["result"] == "draw" for g in selected)
                summaries.append({"candidate": candidate, "opponent": opponent,
                                  "games": len(selected), "wins": wins, "draws": draws,
                                  "losses": len(selected) - wins - draws,
                                  "points": (wins + 0.5 * draws) / len(selected),
                                  "margin": sum(g["margin"] for g in selected) / len(selected)})
    return games, summaries


def collect_rows(results, total):
    """Keep JSON output clean while reporting completion during long trials."""
    rows = []
    started = time.perf_counter()
    for row in results:
        rows.append(row)
        if len(rows) % 12 == 0 or len(rows) == total:
            print(f"completed {len(rows)}/{total} halves ({time.perf_counter() - started:.1f}s)",
                  file=sys.stderr, flush=True)
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("candidates", nargs="+", help="baseline .py file first, followed by candidates")
    parser.add_argument("--kit", type=Path, default=DEFAULT_KIT)
    parser.add_argument("--opponents", nargs="+", default=["random", "baseline"])
    parser.add_argument("--role", choices=("elf", "goblin", "both"), default="both")
    parser.add_argument("--seeds", default="random:12")
    parser.add_argument("--map", choices=("mix", "grid", "walls", "spatial"), default="mix")
    parser.add_argument("--elves", type=int, choices=(1, 2, 3, 4))
    parser.add_argument("--in-process", action="store_true", help="strength screening; deadlines are not enforced")
    parser.add_argument("--jobs", type=int, default=1, help="parallel workers, available for in-process screening")
    parser.add_argument("--log", type=Path, help="directory for full logs compatible with viewer.html")
    parser.add_argument("--output", type=Path, help="save the JSON report including resolved seeds")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if args.jobs < 1 or (args.jobs > 1 and not args.in_process):
        parser.error("--jobs must be positive; parallel workers require --in-process")
    if len(set(args.candidates)) != len(args.candidates) or len(set(args.opponents)) != len(args.opponents):
        parser.error("candidate and opponent names must be distinct")
    names = args.candidates + [o for o in args.opponents if o not in ("random", "baseline")]
    for name in names:
        if not Path(name).is_file() or not name.endswith(".py"):
            parser.error("expected a Python bot file: " + name)
    try:
        kit = load_kit(args.kit)
        seeds = resolve_seeds(args.seeds, kit, None if args.map == "mix" else args.map, args.elves)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    roles = ["elf", "goblin"] if args.role == "both" else [args.role]
    # Capture source identity before any process starts or in-process bot is imported.
    files = ("game/engine.py", "game/graph_gen.py", "protocol/game_loop.py",
             "protocol/runner.py", "harness/maps.py")
    kit_hashes = {f: hashlib.sha256((args.kit / f).read_bytes()).hexdigest() for f in files}
    bot_hashes = {str(Path(name).resolve()): hashlib.sha256(Path(name).read_bytes()).hexdigest()
                  for name in names}
    print("official map seeds: " + ",".join(map(str, seeds)), file=sys.stderr, flush=True)
    jobs = [(str(args.kit.resolve()), seed, candidate, opponent,
             args.candidates[0] if opponent == "baseline" else opponent, role,
             args.in_process, str(args.log.resolve()) if args.log else None)
            for seed in seeds for opponent in args.opponents for role in roles for candidate in args.candidates]
    if args.jobs == 1:
        rows = collect_rows(map(one_half, jobs), len(jobs))
    else:
        with multiprocessing.Pool(args.jobs) as pool:
            rows = collect_rows(pool.imap(one_half, jobs, chunksize=1), len(jobs))
    games, game_summary = game_summaries(rows, args.candidates, args.opponents)
    report = {"mode": "official_engine_in_process_screening" if args.in_process else "official_engine_subprocess",
              "kit": str(args.kit.resolve()),
              "kit_sha256": kit_hashes, "bot_sha256": bot_hashes,
              "baseline": args.candidates[0], "seeds": seeds,
              "summary": summarize(rows, args.candidates, args.opponents, roles),
              "game_summary": game_summary, "games": games, "rows": rows,
              "limitations": "Official engine and generated maps with local opponents; the site's private "
              "built-ins are not included. In-process screening does not enforce deadlines."}
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2) + chr(10), encoding="utf-8")
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(f"{report['mode']}: {len(seeds)} maps, {len(rows)} halves")
        print("role   opponent   kind     candidate  elf delivery  improvement  forfeits  faults")
        for row in report["summary"]:
            print(f"{row['role']:<6} {row['opponent']:<10} {row['kind']:<8} {row['candidate']}  "
                  f"{100 * row['delivery_fraction']:.2f}%  {row['improvement_pp']:+.2f} pp  "
                  f"{row['forfeits']}  {json.dumps(row['faults'], separators=(',', ':'))}")
        for row in game_summary:
            print(f"{row['candidate']} vs {row['opponent']}: {row['wins']}/{row['draws']}/{row['losses']} "
                  f"W/D/L, points {row['points']:.2%}, margin {row['margin']:+.2%}")
        if args.output:
            print("JSON report: " + str(args.output.resolve()))
    return report


if __name__ == "__main__":
    main()
