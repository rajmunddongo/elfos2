"""The local stand-ins for the site's built-in bots follow the rules read off the exports."""
import unittest

from helpers import graph_of, path

from sim.clones import HeuristicGoblin, ReferenceGoblin, RusherElf


def static(side, edges, n_nodes=None, **extra):
    graph = graph_of(edges, n_nodes)
    st = {"side": side, "n_nodes": len(graph), "graph": graph, "slow_ticks": 8,
          "n_roadblocks": 0, "t_max": 100, "destroy_ticks": 3, "goblin_max_dwell": 3}
    st.update(extra)
    return st


def elf(idx, node=None, frm=None, to=None, progress=1, weight=4):
    transit = None if node is not None else {"frm": frm, "to": to, "progress": progress,
                                             "weight": weight}
    return {"idx": idx, "node": node, "transit": transit}


def goblin_obs(goblins, elves, legal):
    my = [{"idx": i, "node": g, "transit": None, "legal_targets": legal[i]}
          for i, g in enumerate(goblins)]
    gob = [{"idx": i, "node": g, "transit": None, "destroy_timer": 0, "dwell": 0}
           for i, g in enumerate(goblins)]
    return {"tick": 0, "score": 0, "roadblocks": [], "elves": elves, "goblins": gob,
            "gifts": [], "my": my, "slow_tiles": []}


def moves(bot, st, obs):
    assert bot.handle({"type": "init", "static": st})["type"] == "ready"
    reply = bot.handle({"type": "obs", "obs": obs})
    assert reply["type"] == "action" and reply["tick"] == obs["tick"]
    return reply["moves"]


class ReferenceGoblinTest(unittest.TestCase):
    def test_walks_toward_the_nearest_elf_standing_on_a_node(self):
        st = static("goblin", path(7))
        obs = goblin_obs([3], [elf(0, node=6), elf(1, node=1)], [[2, 4]])
        self.assertEqual(moves(ReferenceGoblin(), st, obs), [2])

    def test_ignores_an_elf_that_is_on_a_road(self):
        st = static("goblin", path(7))
        obs = goblin_obs([3], [elf(0, node=6), elf(1, frm=2, to=1)], [[2, 4]])
        self.assertEqual(moves(ReferenceGoblin(), st, obs), [4])

    def test_stays_when_every_elf_is_on_a_road(self):
        st = static("goblin", path(7))
        obs = goblin_obs([3], [elf(0, frm=5, to=6)], [[2, 4]])
        self.assertEqual(moves(ReferenceGoblin(), st, obs), [None])

    def test_leaves_an_elf_it_stands_on_for_the_next_nearest(self):
        st = static("goblin", path(7))
        obs = goblin_obs([3], [elf(0, node=3), elf(1, node=6)], [[2, 4]])
        self.assertEqual(moves(ReferenceGoblin(), st, obs), [4])

    def test_equally_near_elves_go_to_the_lower_numbered_node(self):
        st = static("goblin", path(7))
        obs = goblin_obs([3], [elf(0, node=5), elf(1, node=1)], [[2, 4]])
        self.assertEqual(moves(ReferenceGoblin(), st, obs), [2])

    def test_hop_follows_the_search_tree_rooted_at_the_goblin(self):
        # Two shortest routes 0 -> 3 of length 4: via 1 (1 + 3) and via 2 (3 + 1).
        # The search pops node 1 first (distance 1), so node 3's parent is 1.
        st = static("goblin", [(0, 1, 1), (1, 3, 3), (0, 2, 3), (2, 3, 1)])
        obs = goblin_obs([0], [elf(0, node=3)], [[1, 2]])
        self.assertEqual(moves(ReferenceGoblin(), st, obs), [1])

    def test_parent_is_the_earliest_popped_node_not_the_lowest_first_hop(self):
        # 0 -> 4 costs 4 by 0-2-4 (2 + 2) and by 0-1-3-4 (1 + 2 + 1).  Node 2 (distance 2)
        # is popped before node 3 (distance 3), so the tree reaches 4 through 2.
        st = static("goblin", [(0, 1, 1), (1, 3, 2), (3, 4, 1), (0, 2, 2), (2, 4, 2)])
        obs = goblin_obs([0], [elf(0, node=4)], [[1, 2]])
        self.assertEqual(moves(ReferenceGoblin(), st, obs), [2])

    def test_draft_replays_the_recorded_setup(self):
        bot = ReferenceGoblin({"starts": [4, 4], "roadblocks": [[1, 2]]})
        bot.handle({"type": "init", "static": static("goblin", path(7))})
        reply = bot.handle({"type": "goblin_setup", "view": {"default_starts": [0, 0]}})
        self.assertEqual(reply, {"type": "goblin_setup", "starts": [4, 4], "roadblocks": [[1, 2]]})


class HeuristicGoblinTest(unittest.TestCase):
    def test_heads_for_the_end_of_the_road_an_elf_is_walking(self):
        st = static("goblin", path(7))
        obs = goblin_obs([3], [elf(0, node=6), elf(1, frm=2, to=1)], [[2, 4]])
        self.assertEqual(moves(HeuristicGoblin(), st, obs), [2])

    def test_meets_an_elf_walking_toward_its_node_head_on(self):
        st = static("goblin", path(7, 4))
        obs = goblin_obs([3], [elf(0, frm=4, to=3), elf(1, node=0)], [[2, 4]])
        self.assertEqual(moves(HeuristicGoblin(), st, obs), [4])

    def test_alone_on_its_elf_it_stays(self):
        st = static("goblin", path(7))
        obs = goblin_obs([3], [elf(0, node=3)], [[2, 4]])
        self.assertEqual(moves(HeuristicGoblin(), st, obs), [None])

    def test_slow_tiles_from_the_observation_change_the_distances(self):
        # 0-1-2 costs 2 but node 1 is slow (8 a road); the direct road 0-2 costs 5.
        st = static("goblin", [(0, 1, 1), (1, 2, 1), (0, 2, 5)])
        obs = goblin_obs([0], [elf(0, node=2)], [[1, 2]])
        obs["slow_tiles"] = [1]
        self.assertEqual(moves(HeuristicGoblin(), st, obs), [2])


def elf_obs(nodes, carrying, legal, roadblocks=()):
    my = [{"idx": i, "node": v, "transit": None, "legal_targets": legal[i]}
          for i, v in enumerate(nodes)]
    elves = [{"idx": i, "node": v, "transit": None, "carry_count": len(carrying[i])}
             for i, v in enumerate(nodes)]
    return {"tick": 0, "score": 0, "roadblocks": [list(r) for r in roadblocks], "elves": elves,
            "goblins": [], "gifts": [], "my": my, "slow_tiles": [],
            "carrying": {str(i): list(c) for i, c in enumerate(carrying)}}


class RusherElfTest(unittest.TestCase):
    def test_walks_to_the_nearest_destination_it_carries(self):
        st = static("elf", path(7), gift_dests={"0": 6, "1": 1, "2": 0})
        obs = elf_obs([3], [[0, 1]], [[2, 4]])
        self.assertEqual(moves(RusherElf(), st, obs), [2])

    def test_does_not_use_a_roadblocked_road(self):
        st = static("elf", [(0, 1, 1), (1, 2, 1), (0, 3, 1), (3, 2, 2)], gift_dests={"0": 2})
        obs = elf_obs([0], [[0]], [[3]], roadblocks=[(0, 1)])
        self.assertEqual(moves(RusherElf(), st, obs), [3])

    def test_an_empty_elf_stays(self):
        st = static("elf", path(4), gift_dests={"0": 3})
        obs = elf_obs([1], [[]], [[0, 2]])
        self.assertEqual(moves(RusherElf(), st, obs), [None])

    def test_draft_replays_the_recorded_choices(self):
        bot = RusherElf({"loadout": [[1, 0], [2]], "tiles": [5], "starts": [3, 4]})
        bot.handle({"type": "init", "static": static("elf", path(7), gift_dests={"0": 6, "1": 1, "2": 0})})
        self.assertEqual(bot.handle({"type": "loadout", "view": {"gift_ids": [0, 1, 2], "n_elves": 2}}),
                         {"type": "loadout", "loadout": {"0": [1, 0], "1": [2]}})
        self.assertEqual(bot.handle({"type": "slow_tiles", "view": {}}),
                         {"type": "slow_tiles", "tiles": [5]})
        self.assertEqual(bot.handle({"type": "elf_starts", "view": {"default_starts": [0, 0]}}),
                         {"type": "elf_starts", "starts": [3, 4]})


if __name__ == "__main__":
    unittest.main()
