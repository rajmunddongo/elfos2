"""Play halves and games between bots, in-process or as subprocesses over the protocol.

    python -m sim.play mine greedy --seeds 0-11
    python -m sim.play bot/bot.py sim/starter_bot.py --proc --seeds 3 --nodes 1500

A bot name is starter, random, greedy, mine (bot/bot.py) or a path to a .py file.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import queue
import subprocess
import sys
import threading
import time

from .bots import GreedyBot, RandomBot, StarterBot
from .engine import Half, as_int
from .mapgen import generate_map

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPLY_TYPE = {"init": "ready", "obs": "action"}


class ProcBot:
    """A bot process speaking the protocol: one JSON line in, one JSON line out."""

    def __init__(self, argv, tick_timeout: float = 0.1, handshake_timeout: float = 5.0,
                 stderr=None):
        self.tick_timeout = tick_timeout
        self.handshake_timeout = handshake_timeout
        self.proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=stderr if stderr is not None else subprocess.DEVNULL,
                                     bufsize=0)
        self.lines: queue.Queue = queue.Queue()
        self.crashed = False
        self.late_ticks = 0
        self.max_tick_ms = 0.0
        self.tick_ms: list = []
        self.draft_ms: dict = {}
        threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self) -> None:
        for raw in self.proc.stdout:
            self.lines.put(raw)
        self.lines.put(None)

    def handle(self, msg):
        kind = msg.get("type")
        started = time.perf_counter()
        try:
            self.proc.stdin.write((json.dumps(msg) + "\n").encode())
            self.proc.stdin.flush()
        except (BrokenPipeError, OSError, ValueError):
            self.crashed = True
            return None
        if kind == "game_over":
            return None
        deadline = started + (self.tick_timeout if kind == "obs" else self.handshake_timeout)
        want = REPLY_TYPE.get(kind, kind)
        while True:
            left = deadline - time.perf_counter()
            if left <= 0:
                if kind == "obs":
                    self.late_ticks += 1
                return None
            try:
                raw = self.lines.get(timeout=left)
            except queue.Empty:
                continue
            if raw is None:
                self.crashed = True
                return None
            if len(raw) > 1 << 20:
                self.crashed = True              # a line over 1 MiB forfeits
                return None
            try:
                reply = json.loads(raw)
            except ValueError:
                return None                      # malformed: units stay / default
            if not isinstance(reply, dict) or reply.get("type") != want:
                continue                         # a late answer to an earlier request
            if kind == "obs":
                tick = as_int(reply.get("tick"))
                if tick is not None and tick != msg["obs"]["tick"]:
                    continue                     # a late answer to an earlier tick
                ms = (time.perf_counter() - started) * 1000.0
                self.tick_ms.append(ms)
                self.max_tick_ms = max(self.max_tick_ms, ms)
            else:
                self.draft_ms[kind] = (time.perf_counter() - started) * 1000.0
            return reply

    def close(self) -> None:
        try:
            self.proc.stdin.close()
        except OSError:
            pass
        try:
            self.proc.wait(timeout=1.0)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        try:
            self.proc.stdout.close()
        except OSError:
            pass


def _ask(bot, msg):
    reply = bot.handle(json.loads(json.dumps(msg)))
    if reply is None:
        return None
    try:
        return json.loads(json.dumps(reply))
    except (TypeError, ValueError):
        return None


def _typed(reply, kind):
    return reply if isinstance(reply, dict) and reply.get("type") == kind else None


def _action(reply, tick):
    """(action or None, forfeits).  No integer tick forfeits; another tick is skipped."""
    if not isinstance(reply, dict) or reply.get("type") != "action":
        return None, False
    got = as_int(reply.get("tick"))
    if got is None:
        return None, True
    return (reply if got == tick else None), False


def play_half(spec, elf_bot, goblin_bot, max_ticks=None) -> dict:
    h = Half(spec)
    _ask(elf_bot, {"type": "init", "static": h.static_for("elf")})
    _ask(goblin_bot, {"type": "init", "static": h.static_for("goblin")})
    draft = {
        "loadout": h.apply_loadout(_typed(_ask(elf_bot, {"type": "loadout", "view": h.loadout_view()}), "loadout")),
        "slow_tiles": h.apply_slow_tiles(_typed(_ask(elf_bot, {"type": "slow_tiles", "view": h.slow_tiles_view()}), "slow_tiles")),
        "goblin_setup": h.apply_goblin_setup(_typed(_ask(goblin_bot, {"type": "goblin_setup", "view": h.goblin_setup_view()}), "goblin_setup")),
        "elf_starts": h.apply_elf_starts(_typed(_ask(elf_bot, {"type": "elf_starts", "view": h.elf_starts_view()}), "elf_starts")),
    }
    forfeit = None
    for side, bot in (("elf", elf_bot), ("goblin", goblin_bot)):
        if getattr(bot, "crashed", False) and forfeit is None:
            forfeit = side
    h.obs_for("elf")                                   # places the units
    while forfeit is None and not h.done and (max_ticks is None or h.tick < max_ticks):
        elf_reply = _ask(elf_bot, {"type": "obs", "obs": h.obs_for("elf")})
        gob_reply = _ask(goblin_bot, {"type": "obs", "obs": h.obs_for("goblin")})
        elf_action, elf_bad = _action(elf_reply, h.tick)
        gob_action, gob_bad = _action(gob_reply, h.tick)
        if elf_bad or getattr(elf_bot, "crashed", False):
            forfeit = "elf"
        elif gob_bad or getattr(goblin_bot, "crashed", False):
            forfeit = "goblin"
        else:
            h.step(elf_action, gob_action)
    res = h.result(forfeit)
    over = {"type": "game_over", "result": dict(res)}
    for bot in (elf_bot, goblin_bot):
        try:
            _ask(bot, over)
        except Exception:                              # a bot that dies on game_over is fine
            pass
    res["draft"] = draft
    return res


def _close(*bots) -> None:
    for bot in bots:
        if hasattr(bot, "close"):
            bot.close()


def play_game(spec, make_a, make_b) -> dict:
    """Both halves of one map: A as elves then B as elves.  Scores are gifts delivered."""
    halves = []
    for make_elf, make_goblin in ((make_a, make_b), (make_b, make_a)):
        elf, goblin = make_elf(), make_goblin()
        try:
            halves.append(play_half(spec, elf, goblin))
        finally:
            _close(elf, goblin)
    return {"a": halves[0]["score"], "b": halves[1]["score"], "n_gifts": spec.n_gifts,
            "halves": halves}


def load_bot(name: str, proc: bool = False):
    """A zero-argument factory for the named bot.

    `mine:LAMBDA=0.8,KAPPA=0.3` loads a separate copy of the bot with those module
    constants changed, for comparing settings (in-process only).
    """
    builtin = {"starter": StarterBot, "random": RandomBot, "greedy": GreedyBot}
    if name in builtin:
        return builtin[name]
    name, _, tweaks = name.partition(":")
    path = os.path.join(ROOT, "bot", "bot.py") if name == "mine" else os.path.abspath(name)
    if not os.path.isfile(path):
        raise SystemExit("no such bot: %s" % name)
    if not proc:
        mod_name = "_bot_" + "".join(c if c.isalnum() else "_" for c in path + ":" + tweaks)
        if mod_name in sys.modules:
            mod = sys.modules[mod_name]
        else:
            spec = importlib.util.spec_from_file_location(mod_name, path)
            mod = importlib.util.module_from_spec(spec)
            sys.modules[mod_name] = mod
            spec.loader.exec_module(mod)
            for pair in filter(None, tweaks.split(",")):
                key, _, value = pair.partition("=")
                if not hasattr(mod, key):
                    raise SystemExit("%s has no constant %s" % (name, key))
                setattr(mod, key, type(getattr(mod, key))(float(value)))
        if hasattr(mod, "Bot"):
            return mod.Bot
    return lambda: ProcBot([sys.executable, path], stderr=sys.stderr)


def parse_seeds(text: str) -> list:
    out = []
    for part in text.split(","):
        if "-" in part:
            lo, hi = part.split("-")
            out.extend(range(int(lo), int(hi) + 1))
        else:
            out.append(int(part))
    return out


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("elf")
    ap.add_argument("goblin")
    ap.add_argument("--seeds", default="0")
    ap.add_argument("--kind", choices=("grid", "walls", "spatial"))
    ap.add_argument("--elves", type=int)
    ap.add_argument("--nodes", type=int)
    ap.add_argument("--proc", action="store_true", help="run .py bots as subprocesses over the protocol")
    ap.add_argument("--max-ticks", type=int)
    args = ap.parse_args(argv)
    make_elf, make_goblin = load_bot(args.elf, args.proc), load_bot(args.goblin, args.proc)
    for seed in parse_seeds(args.seeds):
        spec = generate_map(seed, args.kind, args.elves, args.nodes)
        elf, goblin = make_elf(), make_goblin()
        t0 = time.perf_counter()
        try:
            res = play_half(spec, elf, goblin, args.max_ticks)
        finally:
            _close(elf, goblin)
        line = "seed %d %-7s n=%d elves=%d goblins=%d gifts=%d: delivered %d destroyed %d ticks %d/%d (%.1fs)" % (
            seed, spec.kind, spec.n_nodes, spec.n_elves, spec.n_goblins, spec.n_gifts,
            res["delivered"], res["destroyed"], res["ticks"], spec.t_max, time.perf_counter() - t0)
        if res["forfeit"]:
            line += " FORFEIT " + res["forfeit"]
        for label, bot in (("elf", elf), ("goblin", goblin)):
            if isinstance(bot, ProcBot):
                line += " | %s max %.0f ms late %d" % (label, bot.max_tick_ms, bot.late_ticks)
        print(line, flush=True)


if __name__ == "__main__":
    main()
