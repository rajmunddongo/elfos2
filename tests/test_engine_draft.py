import unittest

from helpers import make_spec, path, square
from sim.engine import Half
from sim.mapgen import generate_map


def two_elf_half():
    # a 6-node ring, two elves, gifts 0..3 at nodes 1, 2, 4, 5
    ring = [(i, (i + 1) % 6, 1) for i in range(6)]
    spec = make_spec(ring, {0: 1, 1: 2, 2: 4, 3: 5}, n_elves=2, n_goblins=2,
                     elf_starts=[0, 3], goblin_starts=[3, 0], n_roadblocks=2, n_slow_tiles=2)
    return Half(spec)


class StaticTest(unittest.TestCase):
    def test_only_the_elf_gets_destinations(self):
        h = two_elf_half()
        self.assertEqual(h.static_for("elf")["gift_dests"], {"0": 1, "1": 2, "2": 4, "3": 5})
        self.assertNotIn("gift_dests", h.static_for("goblin"))

    def test_static_lists_the_map_and_my_units(self):
        st = two_elf_half().static_for("goblin")
        self.assertEqual(st["side"], "goblin")
        self.assertEqual(st["my_units"], [0, 1])
        self.assertEqual(st["graph"]["0"], {"1": 1, "5": 1})
        self.assertIsNone(st["elf_starts"])
        self.assertIsNone(st["goblin_starts"])
        for key in ("t_max", "n_nodes", "destroy_ticks", "goblin_max_dwell", "n_roadblocks",
                    "n_slow_tiles", "slow_ticks", "slow_tiles_when"):
            self.assertIn(key, st)


class LoadoutTest(unittest.TestCase):
    def test_default_loadout_is_seeded_balanced_and_sorted(self):
        spec = make_spec(path(9), {i: i + 1 for i in range(7)}, n_elves=3,
                         elf_starts=[0] * 3, goblin_starts=[8])
        h = Half(spec)
        # Authoritative default_loadout for seed 1, seven gifts and three elves.
        expected = {0: [1, 3, 4], 1: [0, 6], 2: [2, 5]}
        self.assertEqual(h.carrying, expected)
        self.assertFalse(h.apply_loadout(None))
        self.assertEqual(h.carrying, expected)
        self.assertEqual(Half(spec).carrying, expected)

    def test_view_lists_gifts_and_elves(self):
        self.assertEqual(two_elf_half().loadout_view(), {"gift_ids": [0, 1, 2, 3], "n_elves": 2})

    def test_legal_loadout_is_installed_in_carry_order(self):
        h = two_elf_half()
        self.assertTrue(h.apply_loadout({"type": "loadout", "loadout": {"0": [3, 0], "1": [2, 1]}}))
        self.assertEqual(h.carrying, {0: [3, 0], 1: [2, 1]})

    def test_an_elf_may_carry_nothing(self):
        h = two_elf_half()
        self.assertTrue(h.apply_loadout({"type": "loadout", "loadout": {"0": [0, 1, 2, 3], "1": []}}))
        self.assertEqual(h.carrying[1], [])

    def assert_default(self, h):
        got = sorted(g for gifts in h.carrying.values() for g in gifts)
        self.assertEqual(got, [0, 1, 2, 3])
        for gifts in h.carrying.values():
            self.assertEqual(gifts, sorted(gifts))

    def test_gift_listed_twice_gets_the_default(self):
        h = two_elf_half()
        self.assertFalse(h.apply_loadout({"type": "loadout", "loadout": {"0": [0, 1, 1], "1": [2, 3]}}))
        self.assert_default(h)

    def test_missing_gift_gets_the_default(self):
        h = two_elf_half()
        self.assertFalse(h.apply_loadout({"type": "loadout", "loadout": {"0": [0, 1], "1": [2]}}))
        self.assert_default(h)

    def test_unknown_elf_gets_the_default(self):
        h = two_elf_half()
        self.assertFalse(h.apply_loadout({"type": "loadout", "loadout": {"0": [0, 1], "7": [2, 3]}}))
        self.assert_default(h)

    def test_late_answer_gets_the_default(self):
        h = two_elf_half()
        self.assertFalse(h.apply_loadout(None))
        self.assert_default(h)


class SlowTilesTest(unittest.TestCase):
    def test_view(self):
        h = two_elf_half()
        h.apply_loadout({"type": "loadout", "loadout": {"0": [0, 1], "1": [2, 3]}})
        self.assertEqual(h.slow_tiles_view(), {"n_slow_tiles": 2, "slow_ticks": 8, "n_elves": 2,
                                               "n_goblins": 2, "carrying": {"0": [0, 1], "1": [2, 3]}})

    def test_legal_tiles_slow_every_road_touching_them(self):
        h = two_elf_half()
        self.assertTrue(h.apply_slow_tiles({"type": "slow_tiles", "tiles": [2.0]}))
        self.assertEqual(h.slow_tiles, [2])
        self.assertEqual(h.weight(1, 2), 8)
        self.assertEqual(h.weight(2, 3), 8)
        self.assertEqual(h.weight(0, 1), 1)

    def test_too_many_repeated_or_unknown_tiles_place_none(self):
        for tiles in ([0, 1, 2], [1, 1], [99], ["2"], [True]):
            h = two_elf_half()
            self.assertFalse(h.apply_slow_tiles({"type": "slow_tiles", "tiles": tiles}), tiles)
            self.assertEqual(h.slow_tiles, [])


class GoblinSetupTest(unittest.TestCase):
    def test_view(self):
        h = two_elf_half()
        h.apply_slow_tiles({"type": "slow_tiles", "tiles": [2]})
        self.assertEqual(h.goblin_setup_view(), {"n_goblins": 2, "n_roadblocks": 2, "n_elves": 2,
                                                 "n_gifts": 4, "default_starts": [3, 0], "slow_tiles": [2]})

    def test_legal_setup(self):
        h = two_elf_half()
        ok = h.apply_goblin_setup({"type": "goblin_setup", "starts": [5, 5], "roadblocks": [[1, 0]]})
        self.assertEqual(ok, (True, True))
        self.assertEqual(h.goblin_starts, [5, 5])
        self.assertEqual(h.roadblocks, [[0, 1]])

    def test_roadblocks_may_be_left_out(self):
        h = two_elf_half()
        self.assertEqual(h.apply_goblin_setup({"type": "goblin_setup", "starts": [1, 2]}), (True, True))
        self.assertEqual(h.roadblocks, [])

    def test_bad_starts_get_the_default_but_roadblocks_stand(self):
        h = two_elf_half()
        ok = h.apply_goblin_setup({"type": "goblin_setup", "starts": [5], "roadblocks": [[0, 1]]})
        self.assertEqual(ok, (False, True))
        self.assertEqual(h.goblin_starts, [3, 0])
        self.assertEqual(h.roadblocks, [[0, 1]])

    def test_bad_roadblocks_get_none_but_starts_stand(self):
        cases = ([[0, 2]],                      # not a road
                 [[0, 1], [1, 2], [2, 3]],      # more than n_roadblocks
                 [[0, 1], [1, 0]],              # the same road twice
                 [[0, 1], [1, 2]])              # cuts node 1 off
        for blocks in cases:
            h = two_elf_half()
            ok = h.apply_goblin_setup({"type": "goblin_setup", "starts": [4, 4], "roadblocks": blocks})
            self.assertEqual(ok, (True, False), blocks)
            self.assertEqual(h.goblin_starts, [4, 4])
            self.assertEqual(h.roadblocks, [])


class ElfStartsTest(unittest.TestCase):
    def test_view(self):
        h = two_elf_half()
        h.apply_loadout({"type": "loadout", "loadout": {"0": [0, 1], "1": [2, 3]}})
        h.apply_slow_tiles({"type": "slow_tiles", "tiles": [2]})
        h.apply_goblin_setup({"type": "goblin_setup", "starts": [5, 5], "roadblocks": [[0, 1]]})
        self.assertEqual(h.elf_starts_view(), {
            "goblin_starts": [5, 5], "roadblocks": [[0, 1]], "carrying": {"0": [0, 1], "1": [2, 3]},
            "n_elves": 2, "default_starts": [0, 3], "slow_tiles": [2]})

    def test_legal_starts_may_share_a_node(self):
        h = two_elf_half()
        self.assertTrue(h.apply_elf_starts({"type": "elf_starts", "starts": [3, 3]}))
        self.assertEqual(h.elf_starts, [3, 3])

    def test_start_on_a_destination_or_wrong_count_gets_the_default(self):
        for starts in ([1, 3], [0], [0, 3, 3], [0, 99]):
            h = two_elf_half()
            self.assertFalse(h.apply_elf_starts({"type": "elf_starts", "starts": starts}), starts)
            self.assertEqual(h.elf_starts, [0, 3])


class GeneratedMapTest(unittest.TestCase):
    def test_defaults_are_legal_on_generated_maps(self):
        for seed in range(12):
            h = Half(generate_map(seed, n_nodes=400))
            h.apply_loadout(None)
            h.apply_slow_tiles(None)
            self.assertEqual(h.apply_goblin_setup(None), (False, False))
            h.apply_elf_starts(None)
            self.assertEqual(sum(len(g) for g in h.carrying.values()), h.spec.n_gifts)


if __name__ == "__main__":
    unittest.main()
