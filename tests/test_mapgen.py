import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sim.mapgen import generate_map, is_connected  # noqa: E402

KINDS = ("grid", "walls", "spatial")


class MapgenTest(unittest.TestCase):
    def test_same_seed_same_map(self):
        self.assertEqual(generate_map(7), generate_map(7))

    def test_different_seeds_differ(self):
        self.assertNotEqual(generate_map(12).graph, generate_map(24).graph)

    def test_every_kind_is_connected_and_symmetric(self):
        for seed in range(12):
            m = generate_map(seed, n_nodes=400)
            self.assertEqual(set(m.graph), set(range(m.n_nodes)))
            for u, nb in m.graph.items():
                self.assertNotIn(u, nb)
                for v, w in nb.items():
                    self.assertEqual(m.graph[v][u], w)
                    self.assertGreaterEqual(w, 1)
            self.assertTrue(is_connected(m.graph), (seed, m.kind))

    def test_counts_follow_the_rules(self):
        for seed in range(24):
            m = generate_map(seed)
            self.assertTrue(m.n_elves + 1 <= m.n_goblins <= 32)
            self.assertEqual(len(m.gift_dests), m.n_gifts)
            self.assertEqual(len(set(m.gift_dests.values())), m.n_gifts)
            self.assertLessEqual(m.n_gifts, m.n_nodes // 2)
            self.assertFalse(set(m.default_elf_starts) & set(m.gift_dests.values()))
            self.assertEqual(len(m.default_elf_starts), m.n_elves)
            self.assertEqual(len(m.default_goblin_starts), m.n_goblins)
            self.assertEqual((m.kind, m.n_elves), (KINDS[seed % 12 // 4], seed % 12 % 4 + 1))
            self.assertTrue(300 <= m.n_nodes <= 1600, m.n_nodes)
            self.assertIn(m.slow_ticks, (8, 12, 16))
            self.assertTrue(0.015 * m.n_nodes <= m.n_slow_tiles <= 0.085 * m.n_nodes)
            self.assertAlmostEqual(m.n_roadblocks, 0.02 * m.n_nodes, delta=1)

    def test_t_max_grows_with_elves_and_kind(self):
        factor = {"grid": 40, "walls": 50, "spatial": 60}
        for seed in range(12):
            m = generate_map(seed, n_nodes=900)
            want = factor[m.kind] * math.sqrt(m.n_nodes) * (1 + 0.25 * (m.n_elves - 1))
            self.assertAlmostEqual(m.t_max, want, delta=1)

    def test_grid_roads_weigh_one_or_slow_ticks(self):
        for seed in (0, 5):                       # an open grid and a walled grid
            m = generate_map(seed, n_nodes=400)
            weights = {w for nb in m.graph.values() for w in nb.values()}
            self.assertEqual(weights, {1, m.slow_ticks})

    def test_spatial_roads_weigh_between_one_and_slow_ticks(self):
        m = generate_map(8, n_nodes=400)
        weights = {w for nb in m.graph.values() for w in nb.values()}
        self.assertEqual(min(weights), 1)
        self.assertEqual(max(weights), m.slow_ticks)

    def test_explicit_kind_and_elves_override_the_seed(self):
        m = generate_map(0, kind="spatial", n_elves=3, n_nodes=400)
        self.assertEqual((m.kind, m.n_elves), ("spatial", 3))


if __name__ == "__main__":
    unittest.main()
