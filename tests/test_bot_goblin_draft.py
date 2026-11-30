import random
import time
import unittest

from helpers import graph_of, grid, init_graph, make_spec
import bot as botmod
from bot import Apsp, Rows, build_adj, choose_goblin_starts, choose_roadblocks
from sim.engine import Half, count_components
from sim.mapgen import generate_map

FAR = 1e18


def rows_for(n, adj, table=True):
    apsp = Apsp(n, adj)
    if table:
        apsp.run(FAR)
    return Rows(adj, apsp)


def setup(edges, n):
    adj = build_adj(n, graph_of(edges), set(), 8)
    return adj, rows_for(n, adj)


class StartsTest(unittest.TestCase):
    def test_one_valid_start_per_goblin(self):
        spec = generate_map(2, n_nodes=400)
        adj = build_adj(spec.n_nodes, init_graph(spec), set(), spec.slow_ticks)
        starts = choose_goblin_starts(spec.n_nodes, rows_for(spec.n_nodes, adj), spec.n_goblins,
                                      FAR, random.Random(1))
        self.assertEqual(len(starts), spec.n_goblins)
        self.assertTrue(all(0 <= s < spec.n_nodes for s in starts))
        self.assertEqual(len(set(starts)), spec.n_goblins)

    def test_four_goblins_cover_an_open_grid(self):
        adj, DG = setup(grid(20, 20), 400)
        starts = choose_goblin_starts(400, DG, 4, FAR, random.Random(1))
        worst = max(min(DG[s][v] for s in starts) for v in range(400))
        self.assertLessEqual(worst, 14)

    def test_works_before_the_table_is_finished(self):
        adj = build_adj(400, graph_of(grid(20, 20)), set(), 8)
        DG = rows_for(400, adj, table=False)
        starts = choose_goblin_starts(400, DG, 4, time.perf_counter() + 0.5, random.Random(1))
        self.assertEqual(len(set(starts)), 4)

    def test_more_goblins_than_nodes_share_nodes(self):
        adj, DG = setup([(0, 1, 1), (1, 2, 1)], 3)
        starts = choose_goblin_starts(3, DG, 5, FAR, random.Random(1))
        self.assertEqual(len(starts), 5)
        self.assertEqual(set(starts), {0, 1, 2})

    def test_an_isolated_tile_gets_no_goblin(self):                    # Review Focus 4
        adj, DG = setup(grid(5, 5), 26)                                 # node 25 has no roads
        starts = choose_goblin_starts(26, DG, 3, FAR, random.Random(1))
        self.assertEqual(len(starts), 3)
        self.assertNotIn(25, starts)


class RoadblocksTest(unittest.TestCase):
    def check_legal(self, n, edges, blocks, budget):
        roads = {(min(u, v), max(u, v)) for u, v, _ in edges}
        self.assertLessEqual(len(blocks), budget)
        self.assertEqual(len(set(blocks)), len(blocks))
        for u, v in blocks:
            self.assertLess(u, v)
            self.assertIn((u, v), roads)
        graph = {v: {} for v in range(n)}
        for u, v, w in edges:
            graph[u][v] = w
            graph[v][u] = w
        self.assertEqual(count_components(n, graph, set(blocks)), count_components(n, graph, set()))

    def test_a_ring_gets_exactly_one_block(self):
        edges = [(i, (i + 1) % 20, 1) for i in range(20)]
        adj, DG = setup(edges, 20)
        blocks = choose_roadblocks(20, adj, DG, 3, FAR, random.Random(1))
        self.assertEqual(len(blocks), 1)          # a second one would cut the ring in two
        self.check_legal(20, edges, blocks, 3)

    def test_an_open_grid_has_nothing_worth_blocking(self):
        adj, DG = setup(grid(6, 6), 36)
        self.assertEqual(choose_roadblocks(36, adj, DG, 5, FAR, random.Random(1)), [])

    def test_the_shortcut_is_blocked_before_the_side_street(self):
        # two 4x4 blocks joined by a 1-tick bridge (3-16) and by a 12-road way round
        edges = grid(4, 4) + [(u + 16, v + 16, w) for u, v, w in grid(4, 4)] + [(3, 16, 1)]
        way_round = [15] + list(range(32, 43)) + [28]
        edges += [(a, b, 1) for a, b in zip(way_round, way_round[1:])]
        adj, DG = setup(edges, 43)
        blocks = choose_roadblocks(43, adj, DG, 1, FAR, random.Random(1))
        self.assertEqual(blocks, [(3, 16)])
        self.check_legal(43, edges, blocks, 1)

    def test_zero_budget_or_no_time_gives_no_blocks(self):
        edges = [(i, (i + 1) % 20, 1) for i in range(20)]
        adj, DG = setup(edges, 20)
        self.assertEqual(choose_roadblocks(20, adj, DG, 0, FAR, random.Random(1)), [])
        self.assertEqual(choose_roadblocks(20, adj, DG, 3, time.perf_counter() - 1, random.Random(1)), [])

    def test_legal_on_generated_maps_and_with_an_isolated_tile(self):  # Review Focus 4
        for seed in range(12):
            spec = generate_map(seed, n_nodes=400)
            edges = [(u, v, w) for u, nb in spec.graph.items() for v, w in nb.items() if u < v]
            n = spec.n_nodes + 1                                        # one extra tile, no roads
            adj = build_adj(n, init_graph(spec), set(), spec.slow_ticks)
            blocks = choose_roadblocks(n, adj, rows_for(n, adj), spec.n_roadblocks, FAR,
                                       random.Random(seed))
            self.check_legal(n, edges, blocks, spec.n_roadblocks)


class WiredTest(unittest.TestCase):
    def test_the_engine_accepts_the_bots_setup_on_every_kind_of_map(self):
        for seed in range(12):
            spec = generate_map(seed, n_nodes=400)
            h = Half(spec)
            h.apply_slow_tiles({"tiles": list(range(0, spec.n_slow_tiles * 3, 3))})
            b = botmod.Bot()
            b.handle({"type": "init", "static": h.static_for("goblin")})
            t0 = time.perf_counter()
            reply = b.handle({"type": "goblin_setup", "view": h.goblin_setup_view()})
            self.assertLess(time.perf_counter() - t0, 4.0)
            self.assertEqual(h.apply_goblin_setup(reply), (True, True), seed)
            self.assertEqual(len(set(reply["starts"])), spec.n_goblins)

    def test_slow_tiles_from_the_view_shape_the_goblin_map(self):
        spec = make_spec([(0, 1, 1), (1, 2, 1), (2, 3, 1)], {0: 3}, n_goblins=1, slow_ticks=8)
        h = Half(spec)
        h.apply_slow_tiles({"tiles": [1]})
        b = botmod.Bot()
        b.handle({"type": "init", "static": h.static_for("goblin")})
        b.handle({"type": "goblin_setup", "view": h.goblin_setup_view()})
        self.assertEqual(b.DG[0][3], 17)          # 8 + 8 + 1


if __name__ == "__main__":
    unittest.main()
