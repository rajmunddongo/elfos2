import copy
import unittest

import helpers  # Adds the repository root to sys.path.
from sim.replay import map_from_replay, observations_from_replay


def small_replay():
    frames = []
    for tick in range(5):
        transit = {"to": 1, "progress": tick, "weight": 3} if tick in (1, 2) else None
        frames.append({
            "tick": tick, "score": int(tick >= 3),
            "elves": [{"node": 0 if tick == 0 else None if transit else 1,
                       "transit": transit, "carrying": [0, 1] if tick < 3 else []}],
            "goblins": [{"node": 2 if tick < 2 else 1, "transit": None,
                         "destroy_timer": 0 if tick < 3 else 6 - tick,
                         "destroying_gift": None if tick < 3 else 0}],
            "gift_status": {"0": "carried" if tick < 3 else "destroying",
                            "1": "carried" if tick < 3 else "delivered"},
        })
        if tick:
            frames[-1]["moves"] = {"elf": [1 if tick == 1 else None],
                                   "goblin": [1 if tick == 2 else None]}
    return {
        "id": "g-test", "n_nodes": 3, "n_elves": 1, "n_goblins": 1, "n_gifts": 2,
        "config": {"graph_kind": "grid", "grid_walls": 0.2, "n_roadblocks": 1,
                   "n_slow_tiles": 1, "slow_ticks": 8, "t_max": 100,
                   "destroy_ticks": 3, "goblin_max_dwell": 3},
        "pos": [[0, 0], [1, 0], [1, 1]],
        "graph": {"0": {"1": 3, "2": 1}, "1": {"0": 3, "2": 1},
                  "2": {"0": 1, "1": 1}},
        "roadblocks": [[0, 2]], "gifts": [{"gid": 0, "dest": 2, "owner": 0},
                                          {"gid": 1, "dest": 1, "owner": 0}],
        "frames": frames,
    }


class ReplayTest(unittest.TestCase):
    def test_effective_weights_and_rules_are_preserved(self):
        spec = map_from_replay(small_replay())
        self.assertEqual(spec.graph[0][1], 3)
        self.assertEqual(spec.gift_dests, {0: 2, 1: 1})
        self.assertEqual(spec.kind, "walls")
        self.assertEqual((spec.n_nodes, spec.n_elves, spec.n_goblins, spec.t_max), (3, 1, 1, 100))

    def test_paired_halves_share_the_local_seed(self):
        game = small_replay()
        other = copy.deepcopy(game)
        other["id"] = "g-other"
        other["graph"]["0"]["1"] = other["graph"]["1"]["0"] = 8
        other["frames"][0]["elves"][0]["node"] = 2
        self.assertEqual(map_from_replay(game).seed, map_from_replay(other).seed)

    def test_transit_origins_are_restored_without_mutating_the_export(self):
        game = small_replay()
        before = copy.deepcopy(game)
        obs = list(observations_from_replay(game, "elf"))
        self.assertEqual(obs[1]["elves"][0]["transit"],
                         {"frm": 0, "to": 1, "progress": 1, "weight": 3})
        self.assertEqual(obs[2]["elves"][0]["transit"]["frm"], 0)
        self.assertEqual(obs[1]["my"][0]["legal_targets"], [])
        self.assertEqual(game, before)

    def test_only_elves_see_the_gift_secrets_and_roadblocks_close_elf_roads(self):
        game = small_replay()
        elf = list(observations_from_replay(game, "elf"))
        goblin = list(observations_from_replay(game, "goblin"))
        self.assertEqual(elf[0]["my"][0]["legal_targets"], [1])
        self.assertEqual(goblin[0]["my"][0]["legal_targets"], [0, 1])
        self.assertEqual(elf[0]["carrying"], {"0": [0, 1]})
        self.assertEqual(elf[0]["gifts"][0], {"gid": 0, "status": "carried", "dest": 2, "owner": 0})
        self.assertNotIn("carrying", goblin[0])
        self.assertNotIn("carry_count", goblin[0]["elves"][0])
        self.assertEqual(goblin[0]["gifts"][0], {"gid": 0, "status": "carried"})
        self.assertEqual(elf[0]["slow_tiles"], [])

    def test_dwell_resets_on_departure_and_does_not_advance_while_busy(self):
        obs = list(observations_from_replay(small_replay(), "goblin"))
        self.assertEqual([o["goblins"][0]["dwell"] for o in obs], [0, 1, 0, 0, 0])

    def test_bad_side_is_rejected(self):
        with self.assertRaises(ValueError):
            list(observations_from_replay(small_replay(), "santa"))


if __name__ == "__main__":
    unittest.main()
