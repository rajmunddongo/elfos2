import contextlib
import io
import json
import os
import subprocess
import sys
import unittest

from helpers import BOT_DIR, make_spec, path
from sim.engine import Half
from sim.mapgen import generate_map
from sim.play import ProcBot, play_half

import bot as botmod

BOT = os.path.join(BOT_DIR, "bot.py")


def tiny_half():
    spec = make_spec(path(6), {0: 5, 1: 0}, n_elves=2, n_goblins=2, elf_starts=[2, 3],
                     goblin_starts=[4, 1], n_roadblocks=1, n_slow_tiles=1, t_max=40)
    return Half(spec)


def bare_static(h, side):
    st = h.static_for(side)
    for key in ("n_slow_tiles", "slow_ticks", "slow_tiles_when"):
        del st[key]
    return st


class ProtocolTest(unittest.TestCase):
    def test_ready_names_the_bot(self):
        b = botmod.Bot()
        reply = b.handle({"type": "init", "static": tiny_half().static_for("elf")})
        self.assertEqual(reply["type"], "ready")
        self.assertTrue(0 < len(reply["name"]) <= 60)

    def test_every_reply_is_legal_without_optional_fields(self):     # Review Focus 1
        h = tiny_half()
        elf, gob = botmod.Bot(), botmod.Bot()
        self.assertEqual(elf.handle({"type": "init", "static": bare_static(h, "elf")})["type"], "ready")
        self.assertEqual(gob.handle({"type": "init", "static": bare_static(h, "goblin")})["type"], "ready")
        self.assertTrue(h.apply_loadout(elf.handle({"type": "loadout", "view": h.loadout_view()})))
        view = h.slow_tiles_view()
        del view["n_goblins"]
        reply = elf.handle({"type": "slow_tiles", "view": view})
        self.assertEqual(reply["type"], "slow_tiles")
        self.assertTrue(h.apply_slow_tiles(reply))
        view = h.goblin_setup_view()
        del view["slow_tiles"]
        self.assertEqual(h.apply_goblin_setup(gob.handle({"type": "goblin_setup", "view": view})),
                         (True, True))
        view = h.elf_starts_view()
        del view["slow_tiles"]
        self.assertTrue(h.apply_elf_starts(elf.handle({"type": "elf_starts", "view": view})))
        for side, b in (("elf", elf), ("goblin", gob)):
            obs = h.obs_for(side)
            del obs["slow_tiles"]
            del obs["roadblocks"]
            reply = b.handle({"type": "obs", "obs": obs})
            self.assertEqual((reply["type"], reply["tick"]), ("action", 0))
            self.assertEqual(len(reply["moves"]), 2)
            for unit, move in zip(obs["my"], reply["moves"]):
                self.assertTrue(move is None or move in unit["legal_targets"])

    def test_all_units_mid_road(self):                                # Review Focus 2
        h = tiny_half()
        b = botmod.Bot()
        b.handle({"type": "init", "static": h.static_for("goblin")})
        obs = h.obs_for("goblin")
        obs["tick"] = 5
        for unit in obs["my"] + obs["goblins"]:
            unit["node"] = None
            unit["transit"] = {"frm": 0, "to": 1, "progress": 1, "weight": 3}
        for unit in obs["my"]:
            unit["legal_targets"] = []
        self.assertEqual(b.handle({"type": "obs", "obs": obs}),
                         {"type": "action", "tick": 5, "moves": [None, None]})

    def test_decision_exception_falls_back(self):                     # Review Focus 5
        h = tiny_half()
        for side, method in (("elf", "_elf_moves"), ("goblin", "_goblin_moves")):
            b = botmod.Bot()
            b.handle({"type": "init", "static": h.static_for(side)})

            def boom(obs):
                raise RuntimeError("boom")
            setattr(b, method, boom)
            obs = h.obs_for(side)
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                reply = b.handle({"type": "obs", "obs": obs})
            self.assertIn("boom", err.getvalue())             # the failure is logged, on stderr
            self.assertEqual((reply["type"], reply["tick"]), ("action", 0))
            for unit, move in zip(obs["my"], reply["moves"]):
                self.assertTrue(move is None or move in unit["legal_targets"])

    def test_draft_exception_falls_back_to_the_defaults(self):
        h = tiny_half()
        b = botmod.Bot()                     # no init at all: every draft step must still answer
        self.assertTrue(h.apply_loadout(b.handle({"type": "loadout", "view": h.loadout_view()})))
        self.assertTrue(h.apply_slow_tiles(b.handle({"type": "slow_tiles", "view": h.slow_tiles_view()})))
        self.assertEqual(h.apply_goblin_setup(b.handle({"type": "goblin_setup", "view": h.goblin_setup_view()})),
                         (True, True))
        self.assertTrue(h.apply_elf_starts(b.handle({"type": "elf_starts", "view": h.elf_starts_view()})))

    def test_an_obs_without_a_usable_tick_still_gets_an_integer_tick(self):
        b = botmod.Bot()
        b.handle({"type": "init", "static": tiny_half().static_for("elf")})
        with contextlib.redirect_stderr(io.StringIO()):
            reply = b.handle({"type": "obs", "obs": {"my": []}})
        self.assertEqual(reply["type"], "action")
        self.assertIsInstance(reply["tick"], int)

    def test_a_damaged_obs_never_puts_anything_but_nodes_in_the_moves(self):
        b = botmod.Bot()
        obs = {"tick": 4, "my": [{"legal_targets": ["x", 2]}, {"legal_targets": "23"}, "unit", {}]}
        with contextlib.redirect_stderr(io.StringIO()):
            reply = b.handle({"type": "obs", "obs": obs})
        self.assertEqual(reply, {"type": "action", "tick": 4, "moves": [None, None, None, None]})

    def test_other_messages_get_no_reply(self):
        b = botmod.Bot()
        self.assertIsNone(b.handle({"type": "game_over", "result": {}}))
        self.assertIsNone(b.handle({"type": "something_new"}))
        self.assertIsNone(b.handle([1, 2]))


class ProcessTest(unittest.TestCase):
    def run_lines(self, lines):
        data = "".join(l if isinstance(l, str) else json.dumps(l) + "\n" for l in lines)
        proc = subprocess.run([sys.executable, BOT], input=data.encode(), capture_output=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr.decode()[-500:])
        return [json.loads(l) for l in proc.stdout.decode().splitlines()]

    def test_backlog_answers_every_tick(self):                        # Review Focus 5
        h = tiny_half()
        msgs = [{"type": "init", "static": h.static_for("elf")}]
        for tick in (0, 1, 2):
            obs = h.obs_for("elf")
            obs["tick"] = tick
            msgs.append({"type": "obs", "obs": obs})
        out = self.run_lines(msgs)
        self.assertEqual([m["type"] for m in out], ["ready", "action", "action", "action"])
        self.assertEqual([m["tick"] for m in out[1:]], [0, 1, 2])

    def test_garbage_lines_are_ignored_and_stdout_stays_clean(self):
        h = tiny_half()
        out = self.run_lines(["\n", "not json\n", {"type": "init", "static": h.static_for("goblin")},
                              "{\"type\": \"obs\"\n", {"type": "game_over", "result": {}}])
        self.assertEqual([m["type"] for m in out], ["ready"])

    def test_plays_a_full_half_over_the_protocol(self):
        spec = generate_map(1, n_nodes=400)
        elf, gob = ProcBot([sys.executable, BOT]), ProcBot([sys.executable, BOT])
        try:
            res = play_half(spec, elf, gob, max_ticks=150)
        finally:
            elf.close()
            gob.close()
        self.assertIsNone(res["forfeit"])
        self.assertEqual((elf.late_ticks, gob.late_ticks), (0, 0))
        self.assertEqual(res["draft"], {"loadout": True, "slow_tiles": True,
                                        "goblin_setup": (True, True), "elf_starts": True})


if __name__ == "__main__":
    unittest.main()
