import random
import time
import unittest

import helpers  # noqa: F401  (puts bot/ on the path)
import bot as botmod
from bot import INF, Apsp, build_adj, dial_row


def random_graph(seed, isolated=False):
    rng = random.Random(seed)
    n = rng.randint(30, 120)
    graph = {v: {} for v in range(n + (1 if isolated else 0))}
    for v in range(1, n):                       # a random tree keeps it connected
        u = rng.randrange(v)
        w = rng.randint(1, 16)
        graph[u][v] = w
        graph[v][u] = w
    for _ in range(rng.randint(n // 2, 2 * n)):
        u, v = rng.sample(range(n), 2)
        w = rng.randint(1, 16)
        graph[u][v] = w
        graph[v][u] = w
    return graph


def finish(apsp):
    while not apsp.run(time.perf_counter() + 60):
        pass
    return apsp.rows


class BuildAdjTest(unittest.TestCase):
    GRAPH = {"0": {"1": 1, "2": 3}, "1": {"0": 1, "3": 1}, "2": {"0": 3, "3": 1}, "3": {"1": 1, "2": 1}}

    def test_plain_graph_keeps_its_weights(self):
        adj = build_adj(4, self.GRAPH, set(), 8)
        self.assertEqual(adj, [[(1, 1), (2, 3)], [(0, 1), (3, 1)], [(0, 3), (3, 1)], [(1, 1), (2, 1)]])

    def test_roads_touching_a_slow_tile_take_at_least_slow_ticks(self):
        adj = build_adj(4, self.GRAPH, {1}, 2)
        self.assertEqual(adj[0], [(1, 2), (2, 3)])          # 0-1 raised to 2, 0-2 keeps its 3
        self.assertEqual(adj[3], [(1, 2), (2, 1)])

    def test_blocked_roads_are_left_out_in_both_directions(self):
        adj = build_adj(4, self.GRAPH, set(), 8, blocked={(0, 1)})
        self.assertEqual(adj[0], [(2, 3)])
        self.assertEqual(adj[1], [(3, 1)])

    def test_nodes_without_roads_get_an_empty_list(self):
        self.assertEqual(build_adj(3, {"0": {"1": 2}, "1": {"0": 2}}, set(), 8), [[(1, 2)], [(0, 2)], []])


class DialRowTest(unittest.TestCase):
    def test_shortest_distances_and_unreachable(self):
        adj = build_adj(5, {"0": {"1": 1, "2": 3}, "1": {"0": 1, "3": 1}, "2": {"0": 3, "3": 1},
                            "3": {"1": 1, "2": 1}}, set(), 8)
        self.assertEqual(dial_row(adj, 0), [0, 1, 3, 2, INF])
        self.assertEqual(dial_row(adj, 4), [INF, INF, INF, INF, 0])


class ApspTest(unittest.TestCase):
    def test_matches_single_source_search_on_random_graphs(self):
        for seed in range(20):
            graph = random_graph(seed, isolated=(seed % 4 == 0))     # Review Focus 4
            n = len(graph)
            adj = build_adj(n, graph, set(), 8)
            rows = finish(Apsp(n, adj))
            for u in range(n):
                self.assertEqual(list(rows[u]), dial_row(adj, u), (seed, u))

    def test_unreachable_pairs_are_inf_and_the_diagonal_is_zero(self):
        adj = build_adj(4, {"0": {"1": 5}, "1": {"0": 5}, "2": {"3": 1}, "3": {"2": 1}}, set(), 8)
        rows = finish(Apsp(4, adj))
        self.assertEqual([list(r) for r in rows],
                         [[0, 5, INF, INF], [5, 0, INF, INF], [INF, INF, 0, 1], [INF, INF, 1, 0]])

    def test_a_single_node(self):
        self.assertEqual([list(r) for r in finish(Apsp(1, [[]]))], [[0]])

    def test_no_call_overruns_its_deadline_by_much_even_when_it_finishes(self):
        # found by the timing test: unpacking the finished table in one go cost a whole move
        from helpers import init_graph
        from sim.mapgen import generate_map
        spec = generate_map(0, n_nodes=1500)
        adj = build_adj(spec.n_nodes, init_graph(spec), set(), spec.slow_ticks)
        apsp = Apsp(spec.n_nodes, adj)
        worst = 0.0
        done = False
        while not done:
            t0 = time.perf_counter()
            done = apsp.run(t0 + 0.005)
            worst = max(worst, time.perf_counter() - t0 - 0.005)
        self.assertLess(worst, 0.03)
        self.assertEqual(list(apsp.rows[5]), dial_row(adj, 5))

    def test_rows_is_none_until_finished_and_run_can_be_resumed(self):
        graph = random_graph(99)
        n = len(graph)
        adj = build_adj(n, graph, set(), 8)
        whole = finish(Apsp(n, adj))
        sliced = Apsp(n, adj)
        self.assertIsNone(sliced.rows)
        self.assertFalse(sliced.run(time.perf_counter() - 1.0))       # a deadline already past
        self.assertIsNone(sliced.rows)
        calls = 0
        while not sliced.run(time.perf_counter() + 0.0002):
            calls += 1
        self.assertGreater(calls, 1)
        self.assertEqual([list(r) for r in sliced.rows], [list(r) for r in whole])
        self.assertTrue(sliced.run(0.0))                              # finished stays finished


if __name__ == "__main__":
    unittest.main()
