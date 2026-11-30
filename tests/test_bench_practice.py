"""The practice fixture loads into legal local maps and drafts."""
import unittest

import helpers  # noqa: F401  (puts the repo on sys.path)

from sim.engine import Half
from sim.mapgen import is_connected
from tools import bench_practice as bp


class PracticeFixtureTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.maps = bp.load_maps()

    def test_twelve_distinct_maps_with_all_three_built_ins(self):
        self.assertEqual(len(self.maps), 12)
        self.assertEqual(len({m["n_nodes"] for m in self.maps}), 12)
        for m in self.maps:
            self.assertEqual(sorted(m["bots"]), ["heuristic", "reference", "smart"])
            self.assertEqual(len(m["gift_dests"]), m["n_gifts"])
            self.assertEqual(len(set(m["gift_dests"])), m["n_gifts"])

    def test_graphs_are_connected_and_symmetric(self):
        for m in self.maps:
            spec = bp.spec_of(m)
            self.assertTrue(is_connected(spec.graph), m["n_nodes"])
            for u, nb in spec.graph.items():
                for v, w in nb.items():
                    self.assertEqual(spec.graph[v][u], w)

    def test_every_recorded_draft_is_legal_in_the_local_engine(self):
        for m in self.maps:
            for name, bot in m["bots"].items():
                h = Half(bp.spec_of(m))
                e, g = bot["elf"], bot["goblin"]
                load = {str(i): c for i, c in enumerate(e["loadout"])}
                self.assertTrue(h.apply_loadout({"type": "loadout", "loadout": load}), (m["n_nodes"], name))
                self.assertTrue(h.apply_slow_tiles({"type": "slow_tiles", "tiles": e["tiles"]}))
                self.assertLessEqual(len(e["tiles"]), m["n_slow_tiles"])
                self.assertEqual(h.apply_goblin_setup({"type": "goblin_setup", "starts": g["starts"],
                                                       "roadblocks": g["roadblocks"]}), (True, True),
                                 (m["n_nodes"], name))
                self.assertTrue(h.apply_elf_starts({"type": "elf_starts", "starts": e["starts"]}),
                                (m["n_nodes"], name))

    def test_opponents_replay_their_recorded_draft(self):
        m = min(self.maps, key=lambda x: x["n_nodes"])
        gob, official = bp.opponent(m, "elf", "heuristic")
        self.assertEqual(gob.draft["starts"], m["bots"]["heuristic"]["goblin"]["starts"])
        self.assertEqual(official, m["bots"]["heuristic"]["goblin"]["official"])
        elf, _ = bp.opponent(m, "goblin", "smart~")
        self.assertEqual(elf.draft["tiles"], m["bots"]["smart"]["elf"]["tiles"])

    def test_a_short_half_runs_and_is_summarized(self):
        m = min(self.maps, key=lambda x: x["n_nodes"])["n_nodes"]
        rows = bp.run(["greedy"], ["elf", "goblin"], ["reference"], {m}, jobs=1, max_ticks=3)
        self.assertEqual(sorted(r["role"] for r in rows), ["elf", "goblin"])
        for r in rows:
            self.assertIsNone(r["forfeit"])
            self.assertTrue(r["draft_ok"])
            self.assertEqual(r["ticks"], 3)
        summary = bp.summarize(rows, ["greedy"])
        self.assertEqual(len(summary), 2)
        self.assertEqual(summary[0]["maps"], 1)


if __name__ == "__main__":
    unittest.main()
