"""Analysis uses replay state and pairs independently drafted halves correctly."""
import copy
import unittest

from tools.analyze_games import analyze_game, elf_behavior, map_fingerprint, summarize


def replay(side="elf", delivered=1, gifts=2):
    return {
        "id": side, "elf": "DROP-TABLE@2" if side == "elf" else "smart",
        "goblin": "smart" if side == "elf" else "DROP-TABLE@2",
        "config": {"graph_kind": "grid", "grid_walls": 0.2, "t_max": 100},
        "graph": {"0": {"1": 1}, "1": {"0": 1}},
        "pos": [[0, 0], [1, 0]], "n_nodes": 2, "n_elves": 1, "n_gifts": gifts,
        "gifts": [{"gid": i, "dest": 1, "owner": 0} for i in range(gifts)],
        "delivered": delivered, "destroyed": gifts - delivered, "ticks": 1,
        "forfeit": None,
        "frames": [
            {"tick": 0, "elves": [{"node": 0, "carrying": list(range(gifts))}],
             "goblins": [{"node": 1, "destroy_timer": 0, "destroying_gift": None}],
             "gift_status": {str(i): "carried" for i in range(gifts)}},
            {"tick": 1, "elves": [{"node": 1, "carrying": []}],
             "goblins": [{"node": 1, "destroy_timer": 0, "destroying_gift": None}],
             "gift_status": {str(i): "delivered" if i < delivered else "destroyed"
                             for i in range(gifts)}},
        ],
    }


def frames(nodes, carrying=None):
    return [{"tick": i, "elves": [{"node": node,
                                    "carrying": carrying[i] if carrying else [0, 1]}]}
            for i, node in enumerate(nodes)]


class AnalysisTest(unittest.TestCase):
    def test_pairs_halves_with_different_snow_weights_and_loadout(self):
        elf, goblin = replay(), replay("goblin", delivered=0)
        goblin["graph"] = {"0": {"1": 12}, "1": {"0": 12}}
        goblin["gifts"][0]["owner"] = 1
        self.assertEqual(map_fingerprint(elf), map_fingerprint(goblin))
        report = summarize([analyze_game(goblin), analyze_game(elf)])
        self.assertEqual(report["paired_games"], 1)
        self.assertEqual(report["games"][0]["result"], "win")
        self.assertEqual(report["opponents"][0]["margin"], 0.5)
        self.assertEqual(analyze_game(elf)["kind"], "walls")

    def test_ambiguous_repeated_halves_are_reported_unpaired(self):
        rows = [analyze_game(replay()), analyze_game(replay()),
                analyze_game(replay("goblin"))]
        report = summarize(rows)
        self.assertEqual(report["paired_games"], 0)
        self.assertEqual(len(report["unpaired"]), 3)

    def test_map_weighting_is_not_gift_weighting(self):
        small = [replay(delivered=2), replay("goblin", delivered=0)]
        large = [replay(delivered=0, gifts=10), replay("goblin", delivered=10, gifts=10)]
        large[0]["config"]["t_max"] = large[1]["config"]["t_max"] = 200
        report = summarize([analyze_game(d) for d in small + large])
        self.assertEqual(report["opponents"][0]["margin"], 0)
        self.assertEqual(report["opponents"][0]["roles"]["elf"]["delivery_fraction"], 0.5)

    def test_transit_and_empty_elves_do_not_count_as_stays(self):
        behavior = elf_behavior(frames([0, 0, None, None, 1, 1, 1, 1],
                                      [[0], [0], [0], [0], [0], [0], [], []]), 0)
        self.assertEqual(behavior["longest_stay"]["ticks"], 1)
        self.assertEqual(behavior["remaining"], 0)
        self.assertEqual(behavior["longest_no_progress"]["ticks"], 5)

    def test_finds_cycle_through_long_roads(self):
        behavior = elf_behavior(frames([0, None, 1, None, 2, None, 0, None, 1, None, 2]), 0)
        cycle = behavior["longest_cycle"]
        self.assertEqual(cycle["ticks"], 10)
        self.assertEqual(cycle["nodes"], [0, 1, 2])

    def test_delivery_breaks_cycle(self):
        behavior = elf_behavior(frames([0, 1, 0, 1], [[0, 1], [0, 1], [1], [1]]), 0)
        self.assertIsNone(behavior["longest_cycle"])

    def test_exact_team_match(self):
        game = replay()
        game["elf"] = "DROP-TABLE-OTHER"
        self.assertIsNone(analyze_game(game))

    def test_goblin_crowding_counts_only_free_units(self):
        game = replay()
        frame = game["frames"][0]
        frame["goblins"] += [copy.deepcopy(frame["goblins"][0]),
                             {"node": 1, "destroy_timer": 3, "destroying_gift": 0}]
        behavior = analyze_game(game)["goblins"]
        self.assertEqual(behavior["free_node_unit_frames"], 3)
        self.assertEqual(behavior["duplicate_node_unit_frames"], 1)
        self.assertEqual(behavior["empty_elf_contact_unit_frames"], 1)


if __name__ == "__main__":
    unittest.main()
