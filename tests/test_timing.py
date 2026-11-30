"""Worst-case timing over the real protocol: the largest maps, four elves, both sides."""
import os
import sys
import unittest

from helpers import BOT_DIR
from sim.mapgen import generate_map
from sim.play import ProcBot, play_half

BOT = os.path.join(BOT_DIR, "bot.py")


class TimingTest(unittest.TestCase):
    def test_largest_maps_stay_inside_the_limits(self):                 # Review Focus 5
        for seed, kind in ((3, "grid"), (7, "walls"), (11, "spatial")):
            spec = generate_map(seed, kind=kind, n_elves=4, n_nodes=1500)
            elf, gob = ProcBot([sys.executable, BOT]), ProcBot([sys.executable, BOT])
            try:
                res = play_half(spec, elf, gob, max_ticks=150)
            finally:
                elf.close()
                gob.close()
            label = "%s: elf max %.0f ms, goblin max %.0f ms, drafts %s %s" % (
                kind, elf.max_tick_ms, gob.max_tick_ms,
                {k: round(v) for k, v in elf.draft_ms.items()},
                {k: round(v) for k, v in gob.draft_ms.items()})
            print(label, file=sys.stderr)
            self.assertIsNone(res["forfeit"], label)
            self.assertEqual((elf.late_ticks, gob.late_ticks), (0, 0), label)
            self.assertLess(max(elf.max_tick_ms, gob.max_tick_ms), 60.0, label)
            for bot in (elf, gob):
                for step, ms in bot.draft_ms.items():
                    self.assertLess(ms, 4000.0, (label, step))
            self.assertEqual(res["draft"], {"loadout": True, "slow_tiles": True,
                                            "goblin_setup": (True, True), "elf_starts": True}, label)


if __name__ == "__main__":
    unittest.main()
