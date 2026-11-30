import unittest

from helpers import make_spec, path, square
from sim.engine import Half


def start(spec, loadout=None, elf_starts=None, goblin_starts=None, roadblocks=None, tiles=None):
    h = Half(spec)
    h.apply_loadout({"loadout": loadout} if loadout is not None else None)
    h.apply_slow_tiles({"tiles": tiles or []})
    h.apply_goblin_setup({"starts": goblin_starts or spec.default_goblin_starts,
                          "roadblocks": roadblocks or []})
    h.apply_elf_starts({"starts": elf_starts or spec.default_elf_starts})
    return h


def act(h, elf_moves, goblin_moves):
    h.step({"type": "action", "tick": h.tick, "moves": elf_moves},
           {"type": "action", "tick": h.tick, "moves": goblin_moves})


def elf(h, i=0):
    return h.obs_for("elf")["elves"][i]


def gob(h, j=0):
    return h.obs_for("goblin")["goblins"][j]


class MovingTest(unittest.TestCase):
    def test_a_move_takes_weight_ticks_and_cannot_be_changed(self):
        spec = make_spec([(0, 1, 3), (1, 2, 1)], {0: 2}, elf_starts=[0], goblin_starts=[2], t_max=50)
        h = start(spec, {"0": [0]})
        self.assertEqual(h.obs_for("elf")["tick"], 0)
        act(h, [1], [None])
        self.assertEqual(elf(h), {"idx": 0, "node": None, "carry_count": 1,
                                  "transit": {"frm": 0, "to": 1, "progress": 1, "weight": 3}})
        self.assertEqual(h.obs_for("elf")["my"][0]["legal_targets"], [])
        act(h, [0], [None])                     # no turning back
        self.assertEqual(elf(h)["transit"]["progress"], 2)
        act(h, [0], [None])
        self.assertEqual(elf(h)["node"], 1)
        self.assertIsNone(elf(h)["transit"])
        self.assertEqual(h.tick, 3)

    def test_slow_tiles_stretch_the_road(self):
        spec = make_spec(path(3), {0: 2}, elf_starts=[0], goblin_starts=[2], slow_ticks=8)
        h = start(spec, {"0": [0]}, tiles=[1])
        self.assertEqual(h.obs_for("elf")["slow_tiles"], [1])
        act(h, [1], [None])
        self.assertEqual(elf(h)["transit"]["weight"], 8)

    def test_elves_cannot_take_a_roadblocked_road_goblins_can(self):
        spec = make_spec(square(), {0: 2}, n_elves=2, elf_starts=[0, 3],
                         goblin_starts=[0], t_max=50)
        h = start(spec, {"0": [], "1": [0]}, roadblocks=[[0, 1]])
        self.assertEqual(h.obs_for("elf")["my"][0]["legal_targets"], [3])
        self.assertEqual(h.obs_for("goblin")["my"][0]["legal_targets"], [1, 3])
        self.assertEqual(h.obs_for("elf")["roadblocks"], [[0, 1]])
        act(h, [1, None], [1])
        self.assertEqual(elf(h)["node"], 0)     # illegal for the elf: it stays
        self.assertEqual(gob(h)["node"], 1)

    def test_a_malformed_action_makes_every_unit_stay(self):
        spec = make_spec(path(4), {0: 3}, elf_starts=[1], goblin_starts=[3])
        for moves in ([2, 2], ["2"], [True], [1.5], [float("nan")],
                      [float("inf")], "2", None):
            h = start(spec, {"0": [0]})
            h.step({"type": "action", "tick": 0, "moves": moves}, None)
            self.assertEqual(elf(h)["node"], 1, moves)
        h = start(spec, {"0": [0]})
        h.step({"type": "action", "tick": 0, "moves": [2.0]}, None)   # 2.0 counts as 2
        self.assertEqual(elf(h)["node"], 2)

    def test_no_camping_a_goblin_is_moved_on_after_max_dwell_stays(self):
        spec = make_spec(path(5), {0: 0}, elf_starts=[4], goblin_starts=[2], t_max=50)
        h = start(spec, {"0": []})
        dwell = []
        for _ in range(3):
            act(h, [None], [None])
            dwell.append(gob(h)["dwell"])
        self.assertEqual(dwell, [1, 2, 3])
        self.assertEqual(gob(h)["node"], 2)
        act(h, [None], [None])                  # dwell has reached the limit: it moves this tick
        self.assertEqual(gob(h)["node"], 1)     # the lowest-numbered neighbour
        self.assertEqual(gob(h)["dwell"], 0)

    def test_an_illegal_goblin_move_at_the_limit_also_becomes_the_forced_move(self):
        spec = make_spec(path(5), {0: 0}, elf_starts=[4], goblin_starts=[2], t_max=50)
        h = start(spec, {"0": []})
        for _ in range(3):
            act(h, [None], [None])
        act(h, [None], [4])                     # 4 is not a neighbour of 2
        self.assertEqual(gob(h)["node"], 1)


class CatchingTest(unittest.TestCase):
    def spec(self, **kw):
        # 0-1-2-3-4, gifts 0 -> node 4 and 1 -> node 0
        return make_spec(path(5), {0: 4, 1: 0}, t_max=60, **kw)

    def test_goblin_arriving_where_the_elf_stands_catches_it_even_as_it_leaves(self):
        h = start(self.spec(elf_starts=[2], goblin_starts=[1]), {"0": [0, 1]})
        act(h, [3], [2])
        self.assertEqual(h.obs_for("elf")["carrying"], {"0": [1]})      # the first gift is gone
        self.assertEqual(elf(h)["node"], 3)                              # and the elf goes on
        self.assertEqual(gob(h)["destroy_timer"], 3)
        status = {g["gid"]: g["status"] for g in h.obs_for("goblin")["gifts"]}
        self.assertEqual(status, {0: "destroying", 1: "carried"})

    def test_elf_arriving_where_a_goblin_started_the_tick_is_caught(self):
        h = start(self.spec(elf_starts=[2], goblin_starts=[3]), {"0": [0, 1]})
        act(h, [3], [None])
        self.assertEqual(h.obs_for("elf")["carrying"], {"0": [1]})

    def test_swapping_the_ends_of_a_one_tick_road_catches(self):
        h = start(self.spec(elf_starts=[2], goblin_starts=[3]), {"0": [0, 1]})
        act(h, [3], [2])
        self.assertEqual(h.obs_for("elf")["carrying"], {"0": [1]})
        self.assertEqual(gob(h)["node"], 2)

    def test_node_catch_cancels_a_goblins_departure_and_destroys_there(self):
        # Official replay g006104 at ticks 24..26: an elf arrives at 40
        # while a goblin tries 40->39 (12 ticks). The goblin stays at 40.
        for departure_weight in (1, 12):
            with self.subTest(weight=departure_weight):
                spec = make_spec([(0, 1, 1), (1, 2, departure_weight), (2, 3, 1)],
                                 {0: 3, 1: 2}, elf_starts=[0], goblin_starts=[1], t_max=60)
                h = start(spec, {"0": [0, 1]})
                act(h, [1], [2])
                self.assertEqual(gob(h)["node"], 1)
                self.assertIsNone(gob(h)["transit"])
                self.assertEqual(gob(h)["destroy_timer"], 3)
                act(h, [2], [3])
                self.assertEqual(gob(h)["node"], 1)
                self.assertEqual(gob(h)["destroy_timer"], 2)

    def test_two_ticks_apart_is_safe_while_the_elf_keeps_moving(self):
        h = start(self.spec(elf_starts=[2], goblin_starts=[0]), {"0": [0, 1]})
        act(h, [3], [1])
        act(h, [None], [2])       # the elf waited one tick: the goblin is now next to it
        self.assertEqual(h.obs_for("elf")["carrying"], {"0": [0, 1]})
        act(h, [None], [3])
        self.assertEqual(h.obs_for("elf")["carrying"], {"0": [1]})

    def test_an_elf_starting_on_a_goblin_is_caught_on_the_first_tick(self):
        h = start(self.spec(elf_starts=[2], goblin_starts=[2]), {"0": [0, 1]})
        act(h, [3], [1])
        self.assertEqual(h.obs_for("elf")["carrying"], {"0": [1]})

    def test_co_located_units_moving_together_are_caught_at_the_start(self):
        # g006155 tick 55: both sides choose 28->29, but the catches
        # use the minimum shared node, so goblins remain at 28.
        h = start(self.spec(elf_starts=[2], goblin_starts=[2]), {"0": [0, 1]})
        act(h, [3], [3])
        self.assertEqual(elf(h)["node"], 3)
        self.assertEqual((gob(h)["node"], gob(h)["destroy_timer"]), (2, 3))
        self.assertEqual(h.obs_for("elf")["carrying"], {"0": [1]})

    def test_co_located_units_moving_together_can_catch_at_the_arrival(self):
        # Official g019587 tick 361: both move 46->16; min(shared) is 16.
        h = start(self.spec(elf_starts=[3], goblin_starts=[3]), {"0": [0, 1]})
        act(h, [2], [2])
        self.assertEqual((gob(h)["node"], gob(h)["destroy_timer"]), (2, 3))
        self.assertIsNone(gob(h)["transit"])
        self.assertEqual(h.obs_for("elf")["carrying"], {"0": [1]})

    def test_all_node_catches_precede_road_catches(self):
        spec = make_spec([(0, 1, 3), (1, 2, 1)], {0: 1, 1: 2}, n_goblins=2,
                         elf_starts=[0], goblin_starts=[1, 0], t_max=60)
        h = start(spec, {"0": [0, 1]})
        h.obs_for("elf")
        h._catch_order = [0, 1]
        h.goblins[0].update(node=None, transit={"frm": 1, "to": 0, "progress": 1, "weight": 3})
        act(h, [1], [None, None])
        # Goblin 1 gets the first gift on node 0 before goblin 0 meets the elf
        # on the road, despite goblin 0 preceding it in the seeded order.
        self.assertEqual([g["gift"] for g in h.goblins], [1, 0])
        self.assertEqual(h.goblins[0]["transit"]["progress"], 2)
        self.assertEqual(h.goblins[1]["node"], 0)
        self.assertEqual(h.carrying[0], [])

    def test_one_tick_swap_is_an_edge_catch_after_other_node_contacts(self):
        spec = make_spec(path(4), {0: 2, 1: 0}, n_elves=2,
                         elf_starts=[1, 1], goblin_starts=[2], t_max=60)
        h = start(spec, {"0": [0], "1": [1]})
        act(h, [2, None], [1])
        # Swapping with elf 0 is deferred to the road phase. The goblin first
        # catches elf 1 on node 1, letting elf 0 deliver at node 2.
        self.assertEqual(h.goblins[0]["gift"], 1)
        self.assertEqual(h.goblins[0]["node"], 1)
        self.assertEqual(h.status, {0: "delivered", 1: "destroying"})
        self.assertEqual(h.score, 1)

    def test_seeded_catch_order_is_independent_of_loadout(self):
        spec = make_spec(path(7), {0: 3, 1: 4, 2: 5, 3: 6}, n_goblins=4,
                         elf_starts=[2], goblin_starts=[2] * 4, t_max=60)
        # Official seed 1 orders goblins [1, 3, 0, 2].
        for loadout in (None, {"0": [0, 1, 2, 3]}):
            with self.subTest(loadout=loadout):
                h = start(spec, loadout)
                act(h, [None], [None] * 4)
                self.assertEqual([g["gift"] for g in h.goblins], [2, 0, 3, 1])

    def test_units_arriving_from_different_roads_catch_at_the_arrival_node(self):
        spec = make_spec([(0, 2, 2), (1, 2, 2), (2, 3, 1)], {0: 3},
                         elf_starts=[0], goblin_starts=[1], t_max=60)
        h = start(spec, {"0": [0]})
        act(h, [2], [2])
        act(h, [None], [None])
        self.assertEqual((gob(h)["node"], gob(h)["destroy_timer"]), (2, 3))
        self.assertIsNone(gob(h)["transit"])

    def test_opposite_ways_on_a_long_road_catch_and_the_goblin_walks_on_first(self):
        spec = make_spec([(0, 1, 1), (1, 2, 3), (2, 3, 1)], {0: 3, 1: 0}, elf_starts=[1],
                         goblin_starts=[2], t_max=60)
        h = start(spec, {"0": [0, 1]})
        act(h, [2], [1])                         # both enter the 3-tick road
        self.assertEqual(h.obs_for("elf")["carrying"], {"0": [0, 1]})
        act(h, [None], [None])                   # they pass each other
        self.assertEqual(h.obs_for("elf")["carrying"], {"0": [1]})
        g = gob(h)
        self.assertEqual((g["node"], g["destroy_timer"]), (None, 3))     # still walking, gift in hand
        act(h, [None], [None])
        self.assertEqual((gob(h)["node"], gob(h)["destroy_timer"]), (1, 3))
        timers = []
        for _ in range(3):
            act(h, [None], [None])
            timers.append(gob(h)["destroy_timer"])
        self.assertEqual(timers, [2, 1, 0])

    def test_same_way_on_a_road_never_catches(self):
        spec = make_spec([(0, 1, 2), (1, 2, 3), (2, 3, 1), (3, 4, 1)], {0: 4, 1: 0},
                         elf_starts=[1], goblin_starts=[0], t_max=60)
        h = start(spec, {"0": [0, 1]})
        act(h, [2], [1])          # elf enters 1->2; goblin needs two ticks to reach node 1
        act(h, [None], [None])    # goblin arrives at 1; the elf left it a tick ago
        act(h, [None], [2])       # goblin follows on the same road; elf arrives at 2
        act(h, [3], [None])       # elf moves on before the goblin arrives
        act(h, [None], [None])
        self.assertEqual(h.obs_for("elf")["carrying"], {"0": [0, 1]})

    def test_a_catch_on_arrival_comes_before_the_delivery(self):
        # goblin waits on node 4, the destination of gift 0
        h = start(self.spec(elf_starts=[3], goblin_starts=[4]), {"0": [1, 0]})
        act(h, [4], [None])
        obs = h.obs_for("elf")
        self.assertEqual(obs["carrying"], {"0": []})
        self.assertEqual(obs["score"], 1)        # gift 1 was taken, gift 0 still delivered
        h = start(self.spec(elf_starts=[3], goblin_starts=[4]), {"0": [0, 1]})
        act(h, [4], [None])
        obs = h.obs_for("elf")
        self.assertEqual(obs["carrying"], {"0": [1]})
        self.assertEqual(obs["score"], 0)        # the gift for this node was first: it is gone

    def test_a_busy_goblin_catches_no_one_and_is_free_destroy_ticks_later(self):
        h = start(self.spec(elf_starts=[2], goblin_starts=[1]), {"0": [0, 1]})
        act(h, [3], [2])                          # catch at tick 0 on node 2
        timers = [gob(h)["destroy_timer"]]
        act(h, [2], [None])                       # the elf walks back onto the busy goblin
        timers.append(gob(h)["destroy_timer"])
        act(h, [None], [1])                       # a busy goblin ignores its move
        timers.append(gob(h)["destroy_timer"])
        self.assertEqual(h.obs_for("elf")["carrying"], {"0": [1]})
        self.assertEqual(gob(h)["node"], 2)
        act(h, [3], [None])
        timers.append(gob(h)["destroy_timer"])
        self.assertEqual(timers, [3, 2, 1, 0])    # obs at ticks 1, 2, 3, 4
        status = {g["gid"]: g["status"] for g in h.obs_for("goblin")["gifts"]}
        self.assertEqual(status[0], "destroyed")

    def test_two_goblins_on_one_elf_take_two_gifts(self):
        spec = make_spec(path(5), {0: 4, 1: 0, 2: 3}, n_goblins=2, elf_starts=[2],
                         goblin_starts=[1, 1], t_max=60)
        h = start(spec, {"0": [0, 1, 2]})
        act(h, [None], [2, 2])
        self.assertEqual(h.obs_for("elf")["carrying"], {"0": [2]})
        self.assertEqual([g["destroy_timer"] for g in h.obs_for("goblin")["goblins"]], [3, 3])

    def test_a_catch_resets_dwell_for_three_fresh_stays_after_destroying(self):
        spec = make_spec([(0, 2, 3), (2, 3, 1), (3, 4, 1), (4, 5, 1)], {0: 3, 1: 5},
                         n_elves=2, elf_starts=[0, 4], goblin_starts=[2], t_max=60)
        h = start(spec, {"0": [0], "1": [1]})
        act(h, [2, None], [None])
        act(h, [None, None], [None])
        self.assertEqual(gob(h)["dwell"], 2)
        act(h, [None, None], [None])
        self.assertEqual((gob(h)["dwell"], gob(h)["destroy_timer"]), (0, 3))
        for _ in range(3):
            act(h, [None, None], [None])
        for expected_dwell in (1, 2, 3):
            act(h, [None, None], [None])
            self.assertEqual((gob(h)["node"], gob(h)["dwell"]), (2, expected_dwell))
        act(h, [None, None], [None])
        self.assertEqual(gob(h)["transit"]["to"], 0)

    def test_an_empty_handed_elf_costs_the_goblin_nothing(self):
        spec = make_spec(path(5), {0: 4}, n_elves=2, elf_starts=[2, 0], goblin_starts=[1], t_max=60)
        h = start(spec, {"0": [], "1": [0]})
        act(h, [None, None], [2])
        self.assertEqual(gob(h)["destroy_timer"], 0)
        self.assertEqual(h.obs_for("elf")["carrying"], {"0": [], "1": [0]})


class ScoringTest(unittest.TestCase):
    def test_owned_gifts_at_a_default_start_deliver_during_setup(self):
        spec = make_spec(path(5), {0: 3, 1: 4}, elf_starts=[3], goblin_starts=[0], t_max=60)
        h = start(spec, {"0": [0, 1]})
        obs = h.obs_for("elf")
        self.assertEqual((obs["tick"], obs["score"], obs["carrying"]), (0, 1, {"0": [1]}))
        self.assertEqual(h.status[0], "delivered")
        self.assertFalse(h.done)

    def test_a_restored_stationary_elf_delivers_on_its_occupied_node(self):
        spec = make_spec(path(5), {0: 3, 1: 4}, elf_starts=[2], goblin_starts=[0], t_max=60)
        h = start(spec, {"0": [0, 1]})
        h.obs_for("elf")
        h.elves[0]["node"] = 3
        act(h, [None], [None])
        self.assertEqual((h.score, h.carrying[0]), (1, [1]))
        self.assertEqual(h.status[0], "delivered")

    def test_all_initial_deliveries_get_the_end_check_after_one_tick(self):
        spec = make_spec(path(3), {0: 1}, elf_starts=[1], goblin_starts=[2], t_max=60)
        h = start(spec, {"0": [0]})
        self.assertEqual(h.obs_for("elf")["score"], 1)
        self.assertFalse(h.done)
        act(h, [None], [None])
        self.assertTrue(h.done)
        self.assertEqual(h.result()["ticks"], 1)

    def test_a_gift_is_delivered_when_its_elf_arrives(self):
        spec = make_spec(path(5), {0: 3, 1: 4}, elf_starts=[2], goblin_starts=[0], t_max=60)
        h = start(spec, {"0": [0, 1]})
        act(h, [3], [None])
        obs = h.obs_for("elf")
        self.assertEqual((obs["score"], obs["carrying"]), (1, {"0": [1]}))
        self.assertEqual(obs["gifts"][0], {"gid": 0, "status": "delivered", "dest": 3, "owner": 0})
        self.assertFalse(h.done)
        act(h, [4], [None])
        self.assertTrue(h.done)
        self.assertEqual(h.result(), {"score": 2, "delivered": 2, "destroyed": 0, "ticks": 2,
                                      "n_gifts": 2, "forfeit": None})

    def test_the_half_ends_after_t_max_ticks(self):
        spec = make_spec(path(5), {0: 4}, elf_starts=[0], goblin_starts=[2], t_max=4)
        h = start(spec, {"0": [0]})
        for _ in range(4):
            self.assertFalse(h.done)
            act(h, [None], [None])
        self.assertTrue(h.done)
        self.assertEqual(h.result()["ticks"], 4)

    def test_the_half_ends_when_the_last_gift_is_destroyed(self):
        spec = make_spec(path(5), {0: 4}, elf_starts=[2], goblin_starts=[1], t_max=60)
        h = start(spec, {"0": [0]})
        act(h, [None], [2])
        ticks = 1
        while not h.done:
            act(h, [None], [None])
            ticks += 1
        self.assertEqual(ticks, 4)
        self.assertEqual(h.result()["destroyed"], 1)

    def test_forfeits(self):
        spec = make_spec(path(5), {0: 3, 1: 4, 2: 0}, elf_starts=[2], goblin_starts=[1], t_max=60)
        h = start(spec, {"0": [2, 0, 1]})
        act(h, [3], [2])            # gift 2 caught, gift 0 delivered
        self.assertEqual(h.result(forfeit="elf")["score"], 1)
        self.assertEqual(h.result(forfeit="goblin")["score"], 3)   # one being destroyed still counts
        self.assertEqual(h.result(forfeit="goblin")["forfeit"], "goblin")


class ObservationTest(unittest.TestCase):
    def test_goblins_never_see_the_secrets(self):
        spec = make_spec(path(5), {0: 4, 1: 0}, elf_starts=[2], goblin_starts=[1])
        h = start(spec, {"0": [0, 1]})
        obs = h.obs_for("goblin")
        self.assertNotIn("carrying", obs)
        self.assertEqual(obs["elves"][0], {"idx": 0, "node": 2, "transit": None})
        self.assertEqual(obs["gifts"][0], {"gid": 0, "status": "carried"})
        self.assertEqual(obs["my"][0], {"idx": 0, "node": 1, "transit": None, "legal_targets": [0, 2]})
        self.assertEqual(obs["goblins"][0], {"idx": 0, "node": 1, "transit": None,
                                             "destroy_timer": 0, "dwell": 0})

    def test_elves_see_destinations_owners_and_carry_order(self):
        spec = make_spec(path(5), {0: 4, 1: 0}, elf_starts=[2], goblin_starts=[1])
        h = start(spec, {"0": [1, 0]})
        obs = h.obs_for("elf")
        self.assertEqual(obs["carrying"], {"0": [1, 0]})
        self.assertEqual(obs["elves"][0]["carry_count"], 2)
        self.assertEqual(obs["gifts"][1], {"gid": 1, "status": "carried", "dest": 0, "owner": 0})
        self.assertEqual(obs["my"][0]["legal_targets"], [1, 3])


if __name__ == "__main__":
    unittest.main()
