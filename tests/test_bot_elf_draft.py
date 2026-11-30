import random
import time
import unittest

from helpers import graph_of, grid, init_graph, make_spec
import bot as botmod
from bot import Apsp, Rows, build_adj, choose_elf_starts, plan_loadout
from sim.engine import Half
from sim.mapgen import generate_map

FAR = 1e18


def rows_of(n, edges, slow=(), slow_ticks=8, table=True):
    adj = build_adj(n, graph_of(edges), set(slow), slow_ticks)
    apsp = Apsp(n, adj)
    if table:
        apsp.run(FAR)
    return Rows(adj, apsp)


class LoadoutTest(unittest.TestCase):
    def test_every_gift_exactly_once_for_any_number_of_elves(self):
        D = rows_of(100, grid(10, 10))
        dests = {g: d for g, d in enumerate(random.Random(3).sample(range(100), 37))}
        for n_elves in (1, 2, 3, 4):
            plan = plan_loadout(n_elves, dests, D)
            self.assertEqual(sorted(plan), list(range(n_elves)))
            self.assertEqual(sorted(g for gifts in plan.values() for g in gifts), sorted(dests))

    def test_one_elf_carries_everything(self):
        D = rows_of(25, grid(5, 5))
        self.assertEqual(sorted(plan_loadout(1, {0: 3, 1: 7, 2: 20}, D)[0]), [0, 1, 2])

    def test_a_snowed_in_house_is_carried_first(self):
        # node 12 is snow: every road to it takes 8 ticks.  A catch takes the first gift.
        D = rows_of(25, grid(5, 5), slow=[12])
        plan = plan_loadout(1, {0: 0, 1: 1, 2: 12, 3: 5}, D)
        self.assertEqual(plan[0][0], 2)

    def test_a_far_away_house_is_carried_before_a_tight_cluster(self):
        D = rows_of(40, grid(20, 2))
        plan = plan_loadout(1, {0: 0, 1: 1, 2: 2, 3: 19}, D)
        self.assertEqual(plan[0][0], 3)

    def test_two_far_apart_clumps_go_to_two_elves(self):
        D = rows_of(60, grid(20, 3))
        left = {0: 0, 1: 1, 2: 20, 3: 21}
        right = {4: 18, 5: 19, 6: 38, 7: 39}
        plan = plan_loadout(2, {**left, **right}, D)
        groups = sorted(sorted(g) for g in plan.values())
        self.assertEqual(groups, [[0, 1, 2, 3], [4, 5, 6, 7]])

    def test_no_elf_carries_more_than_fifteen_percent_over_an_even_share(self):
        D = rows_of(40, grid(40, 1))
        nodes = list(range(0, 40, 2)) + [1, 3, 5, 7, 9, 11]   # 20 along a line, 6 more crowded left
        dests = dict(enumerate(nodes))
        plan = plan_loadout(2, dests, D)
        sizes = sorted(len(g) for g in plan.values())
        self.assertEqual(sum(sizes), 26)
        self.assertLessEqual(sizes[1], 15)                    # ceil(1.15 * 26 / 2)
        # nearest-seed alone would give the crowded left end 16 or more
        left = max(plan.values(), key=lambda gifts: sum(1 for g in gifts if dests[g] < 12))
        self.assertTrue(all(dests[g] < 26 for g in left))     # and the split stays compact

    def test_no_gifts_and_more_elves_than_gifts(self):
        D = rows_of(25, grid(5, 5))
        self.assertEqual(plan_loadout(2, {}, D), {0: [], 1: []})
        plan = plan_loadout(3, {0: 4}, D)
        self.assertEqual(sorted(g for gifts in plan.values() for g in gifts), [0])

    def test_works_before_the_table_is_finished(self):
        D = rows_of(100, grid(10, 10), table=False)
        dests = {g: d for g, d in enumerate(random.Random(3).sample(range(100), 20))}
        plan = plan_loadout(2, dests, D)
        self.assertEqual(sorted(g for gifts in plan.values() for g in gifts), sorted(dests))


class StartsTest(unittest.TestCase):
    def test_starts_avoid_destinations_and_goblins(self):
        D = rows_of(100, grid(10, 10))
        dests = {g: d for g, d in enumerate(random.Random(5).sample(range(100), 30))}
        goblins = [d for d in range(100) if d not in dests.values()][:4]
        starts = choose_elf_starts(100, {0: list(range(15)), 1: list(range(15, 30))}, dests, D, D,
                                   goblins, set(dests.values()), FAR)
        self.assertEqual(len(starts), 2)
        for s in starts:
            self.assertNotIn(s, dests.values())
            self.assertNotIn(s, goblins)

    def sure_gifts(self, D, start, dests, goblins):
        """Gifts a nearest-first tour delivers two ticks ahead of every goblin."""
        reach = {d: min(D[g][d] for g in goblins) for d in dests}
        t, pos, left = 0, start, set(dests)
        while True:
            ok = [d for d in left if t + D[pos][d] + 2 <= reach[d]]
            if not ok:
                return len(dests) - len(left)
            nxt = min(ok, key=lambda d: (D[pos][d], d))
            t += D[pos][nxt]
            pos = nxt
            left.discard(nxt)

    def test_the_start_delivers_at_least_as_many_sure_gifts_as_the_obvious_ones(self):
        D = rows_of(100, grid(10, 10))
        dests = {g: d for g, d in enumerate(range(5, 100, 7))}
        goblins = [0, 0, 1]
        start = choose_elf_starts(100, {0: sorted(dests)}, dests, D, D, goblins,
                                  set(dests.values()), FAR)[0]
        mine = self.sure_gifts(D, start, dests.values(), goblins)
        self.assertGreaterEqual(D[0][start], 3)               # not within a goblin's reach
        self.assertGreater(mine, 0)
        for other in (99, 90, 9, 55, 2):                      # far corner, sides, middle, by the goblins
            self.assertGreaterEqual(mine, self.sure_gifts(D, other, dests.values(), goblins), other)

    def test_the_elf_starts_by_the_clump_it_can_finish(self):
        D = rows_of(60, grid(20, 3))
        dests = {0: 1, 1: 2, 2: 22, 3: 17, 4: 18, 5: 37}    # a clump at each end
        starts = choose_elf_starts(60, {0: sorted(dests)}, dests, D, D, [0, 20], set(dests.values()), FAR)
        self.assertGreaterEqual(starts[0] % 20, 14)           # the right-hand end

    def test_an_elf_without_gifts_still_gets_a_legal_start(self):
        D = rows_of(25, grid(5, 5))
        starts = choose_elf_starts(25, {0: [0], 1: []}, {0: 24}, D, D, [0], {24}, FAR)
        self.assertEqual(len(starts), 2)
        self.assertNotIn(24, starts)

    def test_returns_in_time_when_there_is_no_time(self):
        D = rows_of(100, grid(10, 10), table=False)
        dests = {g: d for g, d in enumerate(random.Random(5).sample(range(100), 30))}
        t0 = time.perf_counter()
        starts = choose_elf_starts(100, {0: sorted(dests)}, dests, D, D, [0], set(dests.values()),
                                   time.perf_counter() - 1)
        self.assertLess(time.perf_counter() - t0, 0.5)
        self.assertNotIn(starts[0], dests.values())


class WiredTest(unittest.TestCase):
    def test_the_engine_accepts_the_bots_elf_draft_on_every_kind_of_map(self):
        for seed in range(12):
            spec = generate_map(seed, n_nodes=400)
            h = Half(spec)
            b = botmod.Bot()
            b.handle({"type": "init", "static": h.static_for("elf")})
            self.assertTrue(h.apply_loadout(b.handle({"type": "loadout", "view": h.loadout_view()})), seed)
            self.assertTrue(h.apply_slow_tiles(b.handle({"type": "slow_tiles", "view": h.slow_tiles_view()})))
            h.apply_goblin_setup({"starts": spec.default_goblin_starts,
                                  "roadblocks": []})
            reply = b.handle({"type": "elf_starts", "view": h.elf_starts_view()})
            self.assertTrue(h.apply_elf_starts(reply), seed)
            self.assertFalse(set(reply["starts"]) & set(spec.default_goblin_starts))

    def test_roadblocks_from_the_view_shape_the_elf_map(self):
        spec = make_spec([(0, 1, 1), (1, 2, 1), (2, 3, 1), (3, 0, 1)], {0: 2}, n_goblins=1,
                         elf_starts=[0], goblin_starts=[3])
        h = Half(spec)
        b = botmod.Bot()
        b.handle({"type": "init", "static": h.static_for("elf")})
        b.handle({"type": "loadout", "view": h.loadout_view()})
        h.apply_goblin_setup({"starts": [3], "roadblocks": [[0, 1]]})
        b.handle({"type": "elf_starts", "view": h.elf_starts_view()})
        self.assertEqual(b.DE[0][1], 3)           # the long way round
        self.assertEqual(b.DG[0][1], 1)           # goblins walk through the roadblock


if __name__ == "__main__":
    unittest.main()
