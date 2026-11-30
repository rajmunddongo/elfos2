import unittest

from helpers import make_spec, path
from test_bot_elf import elf_side, moves


def isolated_goblin_spec(edges, gifts, start, n_nodes):
    return make_spec(edges, gifts, elf_starts=[start], goblin_starts=[n_nodes - 1],
                     t_max=5000, n_nodes=n_nodes)


def at_node(b, h, pos, tick):
    obs = h.obs_for("elf")
    obs["tick"] = tick
    obs["elves"][0]["node"] = pos
    obs["elves"][0]["transit"] = None
    obs["my"][0].update(node=pos, transit=None,
                          legal_targets=[v for v, _ in b.adjE[pos]])
    return obs


class RecoveryTest(unittest.TestCase):
    def test_a_useful_journey_does_not_commit_after_thirty_ticks(self):
        # A 35-tick trip: its last few steps must remain ordinary routing even
        # though carrying has not changed. This matches the g013168 regression.
        spec = isolated_goblin_spec(path(102), {0: 100}, 65, 103)
        h, b = elf_side(spec, {"0": [0]}, [65], [102])
        moves(b, h)
        b._elf_note_target(0, 100, 65, 0)
        for tick in range(1, 34):
            pos = 65 + tick
            reply = b.handle({"type": "obs", "obs": at_node(b, h, pos, tick)})
            self.assertIsNone(b.elf_progress[0][2], tick)
            self.assertEqual(reply["moves"], [pos + 1], tick)
        self.assertEqual(b.elf_motion[0]["advanced"], 33)

    def test_progress_on_a_long_road_counts_before_arrival(self):
        spec = isolated_goblin_spec([(0, 1, 50), (1, 2, 1)], {0: 2}, 0, 4)
        h, b = elf_side(spec, {"0": [0]}, [0], [3])
        moves(b, h)
        b._elf_note_target(0, 2, 0, 0)
        for tick in (1, 20, 40):
            obs = h.obs_for("elf")
            obs["tick"] = tick
            road = {"frm": 0, "to": 1, "weight": 50, "progress": tick}
            obs["elves"][0].update(node=None, transit=road)
            obs["my"][0].update(node=None, transit=road, legal_targets=[])
            reply = b.handle({"type": "obs", "obs": obs})
            self.assertEqual(reply["moves"], [None])
            self.assertEqual(b.elf_motion[0]["advanced"], tick)
            self.assertEqual(b.elf_motion[0]["best"], 51 - tick)
        self.assertIsNone(b.elf_motion[0]["standing"])

    def test_skipped_ticks_at_a_stalled_node_still_recover(self):
        spec = make_spec([(0, 1, 16), (1, 2, 1), (2, 3, 1)], {0: 2, 1: 3},
                         n_goblins=2, elf_starts=[0], goblin_starts=[2, 3], t_max=2000)
        h, b = elf_side(spec, {"0": [0, 1]}, [0], [2, 3])
        self.assertEqual(moves(b, h), [None])
        reply = b.handle({"type": "obs", "obs": at_node(b, h, 0, 1000)})
        self.assertEqual(reply["moves"], [1])
        self.assertIsNotNone(b.elf_progress[0][2])

    def test_a_repeated_arrival_cycle_starts_recovery(self):
        spec = isolated_goblin_spec(path(10), {0: 8}, 1, 11)
        h, b = elf_side(spec, {"0": [0]}, [1], [10])
        moves(b, h)
        b._elf_note_target(0, 8, 1, 0)
        for tick in range(1, 32):
            b.handle({"type": "obs", "obs": at_node(b, h, 1 + tick % 2, tick)})
        self.assertEqual(b.elf_progress[0][2], 8)

    def test_distance_stagnation_detects_a_nonrepeating_excursion(self):
        # Visiting fresh spokes is not a repeated cycle, but repeatedly leaving
        # the hub never gets closer to the chosen destination.
        spec = isolated_goblin_spec([(0, i, 1) for i in range(1, 120)], {0: 100}, 1, 121)
        h, b = elf_side(spec, {"0": [0]}, [1], [120])
        moves(b, h)
        b._elf_note_target(0, 100, 1, 0)
        for tick in range(1, 62):
            pos = 0 if tick % 2 else tick // 2 + 1
            unit = at_node(b, h, pos, tick)["my"][0]
            b._elf_observe_motion(0, unit, tick)
            self.assertEqual(b._elf_stagnant(0, b.DE[100][pos], tick), tick >= 61)

    def test_changing_goals_does_not_allow_unbounded_wandering(self):
        spec = isolated_goblin_spec([(0, i, 1) for i in range(1, 140)],
                                   {0: 130, 1: 131}, 1, 141)
        h, b = elf_side(spec, {"0": [0, 1]}, [1], [140])
        moves(b, h)
        b.scale = 1.0
        b._elf_note_target(0, 130, 1, 0)
        for tick in range(1, 121):
            pos = 0 if tick % 2 else tick // 2 + 1
            b._elf_observe_motion(0, at_node(b, h, pos, tick)["my"][0], tick)
            b._elf_note_target(0, 130 + tick % 2, pos, tick)
            self.assertEqual(b._elf_stagnant(0, b.DE[130][pos], tick), tick >= 120)

    def test_a_tick_gap_does_not_create_a_false_cycle(self):
        spec = isolated_goblin_spec(path(10), {0: 8}, 1, 11)
        h, b = elf_side(spec, {"0": [0]}, [1], [10])
        moves(b, h)
        for tick, pos in enumerate((2, 1, 2, 1), 1):
            b._elf_observe_motion(0, at_node(b, h, pos, tick)["my"][0], tick)
        self.assertEqual(b.elf_motion[0]["history"][-4:], [2, 1, 2, 1])
        b._elf_observe_motion(0, at_node(b, h, 1, 20)["my"][0], 20)
        self.assertEqual(b.elf_motion[0]["history"], [])

    def test_a_changed_loadout_resets_recovery_and_route_state(self):
        spec = isolated_goblin_spec(path(12), {0: 1, 1: 10}, 5, 13)
        h, b = elf_side(spec, {"0": [0, 1]}, [5], [12])
        moves(b, h)
        b.elf_progress[0][2] = 10
        b.elf_routes[0] = (10, [6, 7])
        b.elf_detours[0] = 4
        obs = at_node(b, h, 5, 10)
        obs["carrying"]["0"] = []
        b.handle({"type": "obs", "obs": obs})
        self.assertIsNone(b.elf_progress[0][2])
        self.assertNotIn(0, b.elf_routes)
        self.assertEqual(b.elf_detours[0], 0)
        self.assertIsNone(b.elf_motion[0]["goal"])


if __name__ == "__main__":
    unittest.main()
