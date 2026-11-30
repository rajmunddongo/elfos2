import contextlib
import copy
import io
import unittest
from unittest.mock import patch

from helpers import grid, make_spec, path
import bot as botmod
from bot import meet_plan
from sim.bots import GreedyBot
from sim.engine import Half
from sim.mapgen import generate_map
from sim.play import play_half
from test_bot_elf import LegalCheck


def goblin_side(spec, loadout, elf_starts, goblin_starts, roadblocks=None, tiles=None):
    h = Half(spec)
    assert h.apply_loadout({"loadout": loadout})
    assert h.apply_slow_tiles({"tiles": tiles or []})
    assert h.apply_goblin_setup({"starts": goblin_starts, "roadblocks": roadblocks or []}) == (True, True)
    assert h.apply_elf_starts({"starts": elf_starts})
    b = botmod.Bot()
    b.handle({"type": "init", "static": h.static_for("goblin")})
    return h, b


def ask(b, obs):
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        reply = b.handle({"type": "obs", "obs": obs})
    assert "decision failed" not in err.getvalue(), err.getvalue()
    return reply["moves"]


def moves(b, h):
    return ask(b, h.obs_for("goblin"))


def step(h, elf_moves, goblin_moves):
    h.step({"type": "action", "tick": h.tick, "moves": elf_moves},
           {"type": "action", "tick": h.tick, "moves": goblin_moves})


class MeetPlanTest(unittest.TestCase):
    def test_go_when_it_can_be_there_as_the_elf_arrives(self):
        self.assertEqual(meet_plan(4, 5, 3), "go")
        self.assertEqual(meet_plan(6, 5, 3), "go")        # arrives the tick after: still a catch
        self.assertEqual(meet_plan(1, 5, 3), "go")        # arrives early, may stand for 3 ticks

    def test_no_when_it_cannot_make_it(self):
        self.assertIsNone(meet_plan(7, 5, 3))

    def test_wait_when_it_would_have_to_stand_too_long(self):
        self.assertEqual(meet_plan(0, 5, 3), "wait")
        self.assertEqual(meet_plan(0, 4, 3), "go")


class GoblinMoveTest(unittest.TestCase):
    def test_steps_onto_an_elf_one_tick_away(self):
        spec = make_spec(path(8), {0: 7, 1: 0}, elf_starts=[4], goblin_starts=[3], t_max=60)
        h, b = goblin_side(spec, {"0": [0, 1]}, [4], [3])
        self.assertEqual(moves(b, h), [4])

    def test_walks_toward_an_elf_that_is_far_away(self):
        spec = make_spec(path(12), {0: 11, 1: 0}, elf_starts=[9], goblin_starts=[2], t_max=60)
        h, b = goblin_side(spec, {"0": [0, 1]}, [9], [2])
        self.assertEqual(moves(b, h), [3])

    def test_walks_to_where_a_committed_elf_will_arrive(self):
        # elf walks the 6-tick road 0->1; the goblin on node 6 is 4 ticks from node 1 another way
        edges = [(0, 1, 6), (1, 2, 1), (2, 3, 1), (3, 4, 1), (4, 6, 1), (6, 7, 1), (0, 8, 1)]
        spec = make_spec(edges, {0: 3, 1: 8}, elf_starts=[0], goblin_starts=[6], t_max=60)
        h, b = goblin_side(spec, {"0": [0, 1]}, [0], [6])
        step(h, [1], [None])
        self.assertEqual(h.obs_for("goblin")["elves"][0]["transit"]["progress"], 1)
        self.assertEqual(moves(b, h), [4])

    def test_waits_where_the_elf_will_arrive(self):
        edges = [(0, 1, 4), (1, 2, 1), (0, 3, 1)]
        spec = make_spec(edges, {0: 2, 1: 3}, elf_starts=[0], goblin_starts=[1], t_max=60)
        h, b = goblin_side(spec, {"0": [0, 1]}, [0], [1])
        step(h, [1], [None])
        self.assertEqual(moves(b, h), [None])

    def test_meets_a_long_road_elf_head_on_when_it_cannot_wait_at_the_end(self):
        edges = [(0, 1, 12), (1, 2, 1), (0, 3, 1)]
        spec = make_spec(edges, {0: 2, 1: 3}, elf_starts=[0], goblin_starts=[1], t_max=60)
        h, b = goblin_side(spec, {"0": [0, 1]}, [0], [1])
        step(h, [1], [None])                     # eleven ticks left: too long to camp
        self.assertEqual(moves(b, h), [0])
        step(h, [None], [0])
        for _ in range(5):
            step(h, [None], [None])
        self.assertIsNone(h.obs_for("goblin")["elves"][0]["node"])
        self.assertEqual(len(h.obs_for("elf")["carrying"]["0"]), 1)

    def test_intercept_wait_uses_the_goblins_remaining_dwell_allowance(self):
        edges = [(0, 1, 4), (1, 2, 1), (0, 3, 1)]
        spec = make_spec(edges, {0: 2, 1: 3}, elf_starts=[0], goblin_starts=[1], t_max=60)
        h, b = goblin_side(spec, {"0": [0, 1]}, [0], [1])
        step(h, [1], [None])
        obs = h.obs_for("goblin")                # elf three ticks away
        obs["goblins"][0]["dwell"] = 2
        self.assertEqual(ask(b, obs), [0])         # only one stay remains
        obs["elves"][0]["transit"]["progress"] = 2
        self.assertEqual(ask(b, obs), [None])      # two ticks away: can leave on arrival

    def test_made_to_move_on_it_walks_down_the_road_to_meet_the_elf(self):
        edges = [(0, 1, 4), (1, 2, 1), (0, 3, 1)]
        spec = make_spec(edges, {0: 2, 1: 3}, elf_starts=[0], goblin_starts=[1], t_max=60)
        h, b = goblin_side(spec, {"0": [0, 1]}, [0], [1])
        step(h, [1], [None])
        obs = h.obs_for("goblin")
        obs["goblins"][0]["dwell"] = 3            # it may not stand here any longer
        self.assertEqual(ask(b, obs), [0])

    def test_two_goblins_do_not_take_the_same_step(self):
        # 7x7 grid, elf in the middle, both goblins on the same node three steps to its left
        spec = make_spec(grid(7, 7), {0: 0, 1: 6, 2: 42, 3: 48}, n_goblins=2, elf_starts=[24],
                         goblin_starts=[21, 21], t_max=60)
        h, b = goblin_side(spec, {"0": [0, 1, 2, 3]}, [24], [21, 21])
        out = moves(b, h)
        self.assertNotEqual(out[0], out[1])

    def test_out_of_time_the_remaining_goblins_just_close_in(self):
        # same position as above; with no thinking time left both take the direct step
        spec = make_spec(grid(7, 7), {0: 0, 1: 6, 2: 42, 3: 48}, n_goblins=2, elf_starts=[24],
                         goblin_starts=[21, 21], t_max=60)
        h, b = goblin_side(spec, {"0": [0, 1, 2, 3]}, [24], [21, 21])
        moves(b, h)                               # first move builds the tables
        budget = botmod.TICK_BUDGET
        botmod.TICK_BUDGET = 0.0
        try:
            out = moves(b, h)
        finally:
            botmod.TICK_BUDGET = budget
        self.assertEqual(out, [22, 22])

    def test_at_the_dwell_limit_it_never_answers_stay(self):
        spec = make_spec(path(12), {0: 11, 1: 0}, elf_starts=[9], goblin_starts=[2], t_max=60)
        h, b = goblin_side(spec, {"0": [0, 1]}, [9], [2])
        obs = h.obs_for("goblin")
        obs["goblins"][0]["dwell"] = 2
        self.assertIsNotNone(ask(b, obs)[0])

    def test_busy_and_walking_goblins_get_no_move(self):
        spec = make_spec([(0, 1, 3), (1, 2, 1), (2, 3, 1)], {0: 3, 1: 0}, n_goblins=2, elf_starts=[2],
                         goblin_starts=[0, 1], t_max=60)
        h, b = goblin_side(spec, {"0": [0, 1]}, [2], [0, 1])
        step(h, [None], [1, 2])                   # goblin 0 starts the long road, goblin 1 catches
        obs = h.obs_for("goblin")
        self.assertIsNone(obs["goblins"][0]["node"])
        self.assertEqual(obs["goblins"][1]["destroy_timer"], 3)
        self.assertEqual(ask(b, obs), [None, None])

    def test_leaves_an_elf_that_twice_had_nothing_to_take(self):
        # elf 0 carries nothing and stands next to the goblin; elf 1 has the gift, far right
        spec = make_spec(path(12), {0: 0}, n_elves=2, elf_starts=[3, 9], goblin_starts=[2], t_max=80)
        h, b = goblin_side(spec, {"0": [], "1": [0]}, [3, 9], [2])
        seen = []
        for _ in range(6):
            out = moves(b, h)
            step(h, [None, None], out)
            seen.append(h.obs_for("goblin")["goblins"][0]["node"])
        self.assertGreater(seen[-1], 4)           # it has walked past the empty elf toward the other

    def test_skipped_observations_do_not_label_a_gift_carrying_elf_empty(self):
        spec = make_spec(path(12), {0: 0, 1: 11}, n_elves=2,
                         elf_starts=[3, 9], goblin_starts=[2], t_max=80)
        h, b = goblin_side(spec, {"0": [0], "1": [1]}, [3, 9], [2])
        obs = h.obs_for("goblin")
        for tick in (0, 5, 10):
            obs["tick"] = tick
            ask(b, obs)                         # a catch timer could expire between these
        self.assertNotIn(0, b.empty)
        self.assertEqual(b.fruitless.get(0, 0), 0)

    def test_every_elf_start_is_known_not_to_be_a_destination(self):
        spec = make_spec(path(12), {0: 0, 1: 11}, n_elves=2,
                         elf_starts=[3, 9], goblin_starts=[2], t_max=80)
        h, b = goblin_side(spec, {"0": [0], "1": [1]}, [3, 9], [2])
        moves(b, h)
        self.assertEqual(b.not_dest, {0: {3, 9}, 1: {3, 9}})


class GoblinHalfTest(unittest.TestCase):
    def test_every_move_is_legal_and_nothing_fails_over_full_halves(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            for seed in (1, 3, 4, 6, 9, 10):
                gob = LegalCheck(botmod.Bot())
                res = play_half(generate_map(seed, n_nodes=400), GreedyBot(), gob)
                self.assertEqual(gob.illegal, [], seed)
                self.assertIsNone(res["forfeit"])
        self.assertNotIn("decision failed", err.getvalue())

    def test_lets_fewer_gifts_through_than_goblins_that_only_chase(self):
        mine = chase = 0
        for seed in (0, 5, 9):
            spec = generate_map(seed, n_nodes=400)
            mine += play_half(spec, GreedyBot(), botmod.Bot())["delivered"]
            chase += play_half(spec, GreedyBot(), GreedyBot())["delivered"]
        self.assertLess(mine, chase)


class GoblinHeadingTest(unittest.TestCase):
    def setUp(self):
        edges = [(i, i + 1, 1 + i % 4) for i in range(13)]
        spec = make_spec(edges, {0: 8, 1: 13}, elf_starts=[3], goblin_starts=[11])
        self.h, self.bot = goblin_side(spec, {"0": [0, 1]}, [3], [11])
        self.obs = self.h.obs_for("goblin")
        self.bot._ensure_maps(self.obs)
        self.bot._watch(self.obs)
        self.assertTrue(self.bot.heading_spatial)

    def observe(self, tick, node=None, road=None, score=0):
        obs = copy.deepcopy(self.obs)
        obs["tick"] = tick
        obs["score"] = score
        obs["elves"][0].update(node=node, transit=road)
        self.bot._watch(obs)

    def arrive_at_four(self):
        for progress in range(1, 4):
            self.observe(progress, road={"frm": 3, "to": 4, "weight": 4, "progress": progress})
        self.observe(4, node=4)

    def test_visible_road_updates_direction_even_after_skipped_observations(self):
        self.observe(1, road={"frm": 3, "to": 4, "weight": 4, "progress": 1})
        self.observe(8, road={"frm": 6, "to": 7, "weight": 3, "progress": 1})
        self.assertEqual(self.bot.elf_headings[0], (6, 7, 3, 8))

    def test_skipped_node_observations_drop_ambiguous_history(self):
        self.arrive_at_four()
        self.observe(12, node=10)                # unseen intervening roads cannot be inferred
        self.assertEqual(self.bot.elf_headings, {})

    def test_consecutive_node_jump_without_an_edge_does_not_create_a_heading(self):
        self.arrive_at_four()
        self.observe(5, node=9)
        self.assertEqual(self.bot.elf_headings, {})

    def test_arrival_retains_heading_but_standing_expires_it(self):
        self.arrive_at_four()
        self.assertEqual(self.bot.elf_headings[0], (3, 4, 4, 4))
        ttl = int(botmod.HEADING_TTL_STEPS * self.bot.gscale)
        for tick in range(5, 5 + ttl):
            self.observe(tick, node=4)
        self.assertIn(0, self.bot.elf_headings)
        self.observe(5 + ttl, node=4)
        self.assertEqual(self.bot.elf_headings, {})

    def test_turn_replaces_old_direction_and_delivery_clears_it(self):
        self.arrive_at_four()
        self.observe(5, node=5)                  # a one-tick road without a delivery
        self.assertEqual(self.bot.elf_headings[0], (4, 5, 1, 5))
        self.observe(6, road={"frm": 5, "to": 6, "weight": 2, "progress": 1})
        self.observe(7, node=6)
        for progress in range(1, 3):
            self.observe(7 + progress, road={"frm": 6, "to": 7, "weight": 3, "progress": progress})
        self.observe(10, node=7)
        for progress in range(1, 4):
            self.observe(10 + progress, road={"frm": 7, "to": 8, "weight": 4, "progress": progress})
        self.observe(14, node=8, score=1)        # its gift arrived, so the old direction is consumed
        self.assertEqual(self.bot.elf_headings, {})

    def test_reversal_clears_the_old_prior_until_the_new_direction_persists(self):
        self.arrive_at_four()
        self.observe(5, road={"frm": 4, "to": 3, "weight": 4, "progress": 1})
        self.assertEqual(self.bot.elf_headings, {})
        self.observe(6, road={"frm": 4, "to": 3, "weight": 4, "progress": 2})
        self.assertEqual(self.bot.elf_headings[0], (4, 3, 4, 6))

    def test_heading_biases_forward_houses_without_increasing_total_coverage(self):
        self.arrive_at_four()
        nodes, worth = [2, 8], [2.0, 2.0]
        # Official games regressed with the prior, so production coverage ignores it.
        self.assertEqual(self.bot._heading_weights(0, nodes, worth, 4), worth)
        with patch.object(botmod, "HEADING_FORWARD", 2.0):
            weighted = self.bot._heading_weights(0, nodes, worth, 4)
        self.assertGreater(weighted[1], weighted[0])
        self.assertAlmostEqual(sum(weighted), sum(worth))
        self.assertEqual(worth, [2.0, 2.0])

    def test_grid_graphs_keep_original_coverage_and_do_not_track_direction(self):
        spec = make_spec(grid(4, 4), {0: 15}, elf_starts=[0], goblin_starts=[10])
        h, b = goblin_side(spec, {"0": [0]}, [0], [10])
        moves(b, h)
        step(h, [1], [None])
        moves(b, h)
        self.assertFalse(b.heading_spatial)
        self.assertEqual(b.elf_headings, {})
        b.elf_headings[0] = (0, 1, 1, h.tick)
        worth = [1.0, 2.0]
        self.assertEqual(b._heading_weights(0, [3, 15], worth, h.tick), worth)

    def test_reinitializing_a_bot_clears_direction_state(self):
        self.arrive_at_four()
        self.bot.handle({"type": "init", "static": self.h.static_for("goblin")})
        self.assertEqual(self.bot.elf_headings, {})
        self.assertEqual(self.bot.watch_tick, -1)


if __name__ == "__main__":
    unittest.main()
