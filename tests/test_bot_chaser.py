"""Recognising goblins that simply walk at the nearest elf, and what follows from it."""
import random
import unittest

from helpers import grid, make_spec, path
from test_bot_elf import elf_side, moves

import bot as botmod
from sim.bots import RandomBot
from sim.clones import HeuristicGoblin, ReferenceGoblin
from sim.engine import Half


def weighted(seed=3, n=40, extra=50):
    """A connected graph with road lengths 1..5 and plenty of equally short routes."""
    rng = random.Random(seed)
    edges = {}
    for v in range(1, n):
        edges[(rng.randrange(v), v)] = rng.randint(1, 5)
    while len(edges) < n - 1 + extra:
        u, v = rng.sample(range(n), 2)
        edges.setdefault((min(u, v), max(u, v)), rng.randint(1, 5))
    return [(u, v, w) for (u, v), w in sorted(edges.items())]


def play(spec, loadout, elf_starts, goblin, goblin_starts, ticks, roadblocks=None):
    """Our elves against `goblin` for `ticks` ticks; returns (half, our bot)."""
    h, b = elf_side(spec, loadout, elf_starts, goblin_starts, roadblocks)
    goblin.handle({"type": "init", "static": h.static_for("goblin")})
    for _ in range(ticks):
        if h.done:
            break
        mine = b.handle({"type": "obs", "obs": h.obs_for("elf")})
        theirs = goblin.handle({"type": "obs", "obs": h.obs_for("goblin")})
        h.step(mine, theirs)
    b.handle({"type": "obs", "obs": h.obs_for("elf")})        # let it see the last tick
    return h, b


class TreeHopTest(unittest.TestCase):
    def test_matches_the_search_tree_of_the_built_in_bots_everywhere(self):
        edges = weighted()
        spec = make_spec(edges, {0: 39}, elf_starts=[0], goblin_starts=[20], n_nodes=40)
        h, b = elf_side(spec, {"0": [0]}, [0], [20])
        moves(b, h)
        clone = ReferenceGoblin()
        clone.handle({"type": "init", "static": h.static_for("goblin")})
        clone._build(h.obs_for("goblin"))
        for x in range(40):
            for t in range(40):
                if x != t:
                    self.assertEqual(b._tree_hop(x, t), clone._step(x, [t]), (x, t))

    def test_a_direct_road_that_is_a_shortest_route_is_taken(self):
        spec = make_spec([(0, 1, 2), (0, 2, 1), (2, 1, 1)], {0: 1}, elf_starts=[0],
                         goblin_starts=[2], n_nodes=4)
        h, b = elf_side(spec, {"0": [0]}, [0], [2])
        moves(b, h)
        self.assertEqual(b._tree_hop(0, 1), 1)      # node 0 itself is node 1's first parent


class ChaserWatchTest(unittest.TestCase):
    def spec(self, weight=2):
        gifts = {0: 35, 1: 30, 2: 5}
        return make_spec(grid(6, 6, weight), gifts, n_elves=2, n_goblins=4, t_max=400,
                         elf_starts=[0, 1], goblin_starts=[34, 33, 29, 23])

    def test_goblins_that_count_an_elf_on_a_road_at_its_end_are_recognised(self):
        h, b = play(self.spec(), {"0": [0, 2], "1": [1]}, [0, 1], HeuristicGoblin(),
                    [34, 33, 29, 23], 40)
        self.assertEqual(b.chaser, "road")
        self.assertTrue(b.chaser_exact)

    def long_roads(self):
        """Goblins start on a street of 1-tick roads; the elf's houses lie along 5-tick roads."""
        edges = path(7) + [(6 + i, 7 + i, 5) for i in range(10)]
        return make_spec(edges, {0: 8, 1: 10, 2: 12, 3: 14, 4: 16}, n_goblins=3, t_max=400,
                         elf_starts=[6], goblin_starts=[0, 1, 2], n_nodes=17)

    def test_goblins_that_only_see_elves_on_nodes_are_recognised(self):
        # While the elf is on a 5-tick road these goblins stand (and get moved on); the
        # other kind would keep walking to the road's end.
        h, b = play(self.long_roads(), {"0": [0, 1, 2, 3, 4]}, [6], ReferenceGoblin(),
                    [0, 1, 2], 45)
        self.assertEqual(b.chaser, "node")
        self.assertEqual(b.chaser_dead, {"road"})
        self.assertTrue(b.chaser_exact)

    def test_the_two_kinds_are_told_apart_the_other_way_too(self):
        h, b = play(self.long_roads(), {"0": [0, 1, 2, 3, 4]}, [6], HeuristicGoblin(),
                    [0, 1, 2], 45)
        self.assertEqual(b.chaser_dead, {"node"})    # too few moves here to believe "road" yet
        self.assertGreater(b.chaser_fit["road"], 20)

    def test_wandering_goblins_are_not_chasers(self):
        h, b = play(self.spec(1), {"0": [0, 2], "1": [1]}, [0, 1], RandomBot(5),
                    [34, 33, 29, 23], 40)
        self.assertIsNone(b.chaser)

    def test_it_takes_enough_fitting_moves_to_believe(self):
        h, b = play(self.spec(), {"0": [0, 2], "1": [1]}, [0, 1], HeuristicGoblin(),
                    [34, 33, 29, 23], 3)
        self.assertIsNone(b.chaser)                  # 4 goblins, 3 ticks: far too few

    def test_one_move_off_the_pattern_ends_the_belief_for_good(self):
        spec = self.spec()
        h, b = play(spec, {"0": [0, 2], "1": [1]}, [0, 1], HeuristicGoblin(),
                    [34, 33, 29, 23], 40)
        self.assertEqual(b.chaser, "road")
        # one free goblin now steps away from every elf
        obs = h.obs_for("elf")
        j = next(i for i, g in enumerate(obs["goblins"])
                 if g["node"] is not None and g["destroy_timer"] == 0)
        x = obs["goblins"][j]["node"]
        anchors = [e["node"] if e["node"] is not None else e["transit"]["to"] for e in obs["elves"]]
        away = max(b.adjG[x], key=lambda vw: min(b.DG[vw[0]][a] for a in anchors))[0]
        nxt = dict(obs, tick=obs["tick"] + 1)
        nxt["goblins"] = [dict(g) for g in obs["goblins"]]
        w = b.ticks[x][away]
        if w == 1:
            nxt["goblins"][j].update(node=away, transit=None)
        else:
            nxt["goblins"][j].update(node=None, transit={"frm": x, "to": away, "progress": 1, "weight": w})
        b.handle({"type": "obs", "obs": nxt})
        self.assertIsNone(b.chaser)
        self.assertEqual(b.chaser_dead, {"road", "node"})   # ruled out for the rest of the half
        self.assertEqual(b.catch_cost, botmod.LAMBDA)

    def test_a_goblin_made_to_move_on_after_standing_still_fits_the_pattern(self):
        # One elf, always on a long road: the node-only chaser stands until it is moved on.
        spec = make_spec([(0, 1, 30), (1, 2, 30), (3, 4, 1), (4, 5, 1), (5, 0, 1), (3, 5, 1)],
                         {0: 2}, elf_starts=[0], goblin_starts=[4], n_goblins=1, t_max=200, n_nodes=6)
        h, b = play(spec, {"0": [0]}, [0], ReferenceGoblin(), [4], 25)
        self.assertNotIn("node", b.chaser_dead)

    def test_recognised_chasers_make_a_catch_cost_more(self):
        h, b = play(self.spec(), {"0": [0, 2], "1": [1]}, [0, 1], HeuristicGoblin(),
                    [34, 33, 29, 23], 40)
        self.assertEqual(b.catch_cost, botmod.CHASER_LAMBDA)
        self.assertEqual(b.stall_steps, botmod.CHASER_STALL_STEPS)

    def test_a_lone_elf_keeps_its_costs_against_goblins_that_follow_onto_roads(self):
        spec = make_spec(grid(6, 6, 2), {0: 35, 1: 30, 2: 5}, n_goblins=4, t_max=400,
                         elf_starts=[0], goblin_starts=[34, 33, 29, 23])
        h, b = play(spec, {"0": [0, 1, 2]}, [0], HeuristicGoblin(), [34, 33, 29, 23], 60)
        self.assertEqual(b.chaser, "road")
        self.assertEqual(b.catch_cost, botmod.LAMBDA)
        self.assertEqual(b.stall_steps, botmod.STALL_STEPS)

    def test_other_goblins_leave_the_costs_alone(self):
        h, b = play(self.spec(1), {"0": [0, 2], "1": [1]}, [0, 1], RandomBot(5),
                    [34, 33, 29, 23], 40)
        self.assertEqual(b.catch_cost, botmod.LAMBDA)
        self.assertEqual(b.stall_steps, botmod.STALL_STEPS)


if __name__ == "__main__":
    unittest.main()
