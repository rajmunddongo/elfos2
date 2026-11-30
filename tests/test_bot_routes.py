import time
import unittest
from unittest.mock import patch

from helpers import make_spec, path
import bot as botmod
from test_bot_elf import elf_side, moves


class RouteTest(unittest.TestCase):
    def setup_escape(self):
        # The direct road is eight ticks. A fast side route can draw the goblin
        # onto that road while the elf reaches the house by a different road.
        spec = make_spec([(0, 1, 8), (1, 2, 1), (0, 3, 1), (3, 4, 1),
                          (4, 1, 7), (5, 1, 1), (2, 6, 16)],
                         {0: 6, 1: 2}, elf_starts=[0], goblin_starts=[5], t_max=100)
        half, bot = elf_side(spec, {"0": [0, 1]}, [0], [5])
        moves(bot, half)
        bot.scale = 1.0
        bot.elf_routes.clear()
        bot.elf_detours[0] = 0.0
        bot.elf_progress[0][2] = 2
        return half, bot

    def test_recovery_takes_a_short_safe_route_and_keeps_it(self):
        half, bot = self.setup_escape()
        self.assertEqual(moves(bot, half), [3])
        self.assertEqual(bot.elf_routes[0]["nodes"], [0, 3, 4])
        half.step({"moves": [3]}, {"moves": [1]})
        self.assertEqual(moves(bot, half), [4])
        half.step({"moves": [4]}, {"moves": [0]})
        # The goblin committed to 1->0. The elf can now reach 1 by 4->1.
        self.assertEqual(moves(bot, half), [1])
        half.step({"moves": [1]}, {"moves": [None]})
        while half.elves[0]["transit"]:
            half.step({"moves": [None]}, {"moves": [None]})
        self.assertEqual(half.carrying[0], [0, 1])
        self.assertEqual(moves(bot, half), [2])
        half.step({"moves": [2]}, {"moves": [None]})
        self.assertEqual(half.status[1], "delivered")

    def test_normal_routing_avoids_an_already_committed_head_on_goblin(self):
        half, bot = self.setup_escape()
        bot.elf_progress[0][2] = None
        half.goblins[0]["node"] = 1
        half.step({"moves": [None]}, {"moves": [0]})
        self.assertIsNotNone(half.goblins[0]["transit"])
        self.assertEqual(moves(bot, half), [3])
        self.assertEqual(bot.elf_routes[0]["target"], 2)

    def test_spent_detour_budget_prevents_repeated_extra_walks(self):
        half, bot = self.setup_escape()
        obs = half.obs_for("elf")
        threats = botmod.goblin_threats(obs["goblins"], bot.destroy_ticks)
        gob = [(node, busy) for node, busy, _ in threats]
        bot.elf_detours[0] = botmod.ROUTE_EXTRA * bot.scale
        bot.started = time.perf_counter()
        self.assertEqual(bot._elf_route_move(0, 0, [1, 3], 2, gob, threats, 0, 1, recovery=True), 1)
        self.assertNotIn(0, bot.elf_routes)

    def test_cached_route_survives_the_cheap_time_budget_fallback(self):
        half, bot = self.setup_escape()
        self.assertEqual(moves(bot, half), [3])
        half.step({"moves": [3]}, {"moves": [1]})
        with patch.object(botmod, "TICK_BUDGET", 0.0):
            self.assertEqual(moves(bot, half), [4])

    def test_expired_or_illegal_cached_steps_are_discarded(self):
        half, bot = self.setup_escape()
        self.assertEqual(moves(bot, half), [3])
        threats = botmod.goblin_threats(half.obs_for("elf")["goblins"], 3)
        gob = [(node, busy) for node, busy, _ in threats]
        self.assertIsNone(bot._elf_cached_route(0, 0, [1], [2, 6], gob, threats, 0))
        self.assertNotIn(0, bot.elf_routes)
        bot.elf_routes[0] = {"target": 2, "nodes": [0, 3, 4], "expires": 1}
        self.assertIsNone(bot._elf_cached_route(0, 0, [1, 3], [2, 6], gob, threats, 2))

    def test_actual_map_changes_reset_cached_routes_and_progress(self):
        half, bot = self.setup_escape()
        self.assertEqual(moves(bot, half), [3])
        bot._set_slow([3])
        self.assertEqual(bot.elf_routes, {})
        self.assertEqual(bot.elf_progress, {})
        self.assertEqual(bot.elf_motion, {})
        self.assertIsNone(bot.scale)

    def test_walk_rollout_does_not_catch_twice_while_destroying(self):
        spec = make_spec(path(4), {0: 3}, elf_starts=[0], goblin_starts=[1])
        half, bot = elf_side(spec, {"0": [0]}, [0], [1])
        moves(bot, half)
        first_risk, after = bot._elf_walk_risk(0, 1, 0, [(1, 0)], [(1, 0, None)])
        second_risk, _ = bot._elf_walk_risk(1, 2, 1, after, [(1, 0, None)])
        self.assertEqual(first_risk, 1.0)
        self.assertEqual(second_risk, 0.0)

    def test_timer_one_goblin_is_busy_for_the_whole_current_tick(self):
        spec = make_spec(path(4), {0: 3, 1: 1}, elf_starts=[0], goblin_starts=[0])
        half, bot = elf_side(spec, {"0": [0, 1]}, [0], [0])
        half.step({"moves": [None]}, {"moves": [None]})
        half.step({"moves": [None]}, {"moves": [None]})
        half.step({"moves": [None]}, {"moves": [None]})
        self.assertEqual(half.goblins[0]["destroy_timer"], 1)
        self.assertEqual(moves(bot, half), [1])
        risk, _ = bot._elf_walk_risk(0, 1, 0, [(0, 1)], [(0, 1, None)])
        self.assertEqual(risk, 0.0)
        half.step({"moves": [1]}, {"moves": [None]})
        self.assertEqual(half.status[1], "delivered")

    def test_arrival_on_a_timer_one_goblin_can_deliver_before_it_is_free(self):
        spec = make_spec(path(4), {0: 1, 1: 3}, elf_starts=[0], goblin_starts=[1])
        half, bot = elf_side(spec, {"0": [0, 1]}, [0], [1])
        moves(bot, half)
        risk, _ = bot._elf_walk_risk(0, 1, 0, [(1, 1)], [(1, 1, None)])
        self.assertEqual(risk, 0.0)

    def test_free_transit_finishing_on_departure_node_is_an_unavoidable_catch(self):
        spec = make_spec([(0, 1, 3), (1, 2, 1), (2, 3, 1)], {0: 3, 1: 2},
                         elf_starts=[1], goblin_starts=[0])
        half, bot = elf_side(spec, {"0": [0, 1]}, [1], [0])
        half.step({"moves": [None]}, {"moves": [1]})
        half.step({"moves": [None]}, {"moves": [None]})
        self.assertEqual(half.goblins[0]["transit"]["progress"], 2)
        self.assertEqual(moves(bot, half), [2])
        risk, after = bot._elf_walk_risk(1, 2, 0, [(1, 1)], [(1, 1, (0, 1))])
        self.assertEqual(risk, 1.0)
        self.assertEqual(after, [(1, 4)])
        half.step({"moves": [2]}, {"moves": [None]})
        self.assertEqual(half.status[0], "destroying")
        self.assertEqual(half.status[1], "delivered")

    def test_free_transit_finishing_on_arrival_node_can_catch_that_tick(self):
        spec = make_spec([(0, 3, 3), (1, 3, 2), (3, 2, 1)], {0: 3, 1: 2},
                         elf_starts=[1], goblin_starts=[0])
        half, bot = elf_side(spec, {"0": [0, 1]}, [1], [0])
        half.step({"moves": [None]}, {"moves": [3]})
        moves(bot, half)
        risk, _ = bot._elf_walk_risk(1, 3, 0, [(3, 2)], [(3, 2, (0, 3))])
        self.assertEqual(risk, 1.0)
        half.step({"moves": [3]}, {"moves": [None]})
        half.step({"moves": [None]}, {"moves": [None]})
        self.assertEqual(half.status[0], "destroying")

    def test_head_on_catch_waits_for_road_completion_before_destroying(self):
        spec = make_spec([(0, 1, 8), (1, 2, 1)], {0: 2},
                         elf_starts=[0], goblin_starts=[1])
        half, bot = elf_side(spec, {"0": [0]}, [0], [1])
        moves(bot, half)
        risk, after = bot._elf_walk_risk(0, 1, 0, [(0, 5)], [(0, 5, (1, 0))])
        self.assertEqual(risk, 1.0)
        self.assertEqual(after, [(0, 8)])
        busy_risk, _ = bot._elf_walk_risk(0, 1, 0, [(0, 8)], [(0, 8, None)])
        self.assertEqual(busy_risk, 0.0)

    def test_out_of_time_search_returns_the_existing_step(self):
        half, bot = self.setup_escape()
        threats = botmod.goblin_threats(half.obs_for("elf")["goblins"], 3)
        gob = [(node, busy) for node, busy, _ in threats]
        with patch.object(botmod, "TICK_BUDGET", 0.0):
            self.assertEqual(bot._elf_route_move(0, 0, [1, 3], 2, gob, threats, 0, 1, recovery=True), 1)
        self.assertNotIn(0, bot.elf_routes)


if __name__ == "__main__":
    unittest.main()
