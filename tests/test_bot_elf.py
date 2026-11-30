import contextlib
import io
import unittest

from helpers import grid, make_spec, path
import bot as botmod
from sim.bots import GreedyBot, StarterBot
from sim.engine import Half
from sim.mapgen import generate_map
from sim.play import play_half


def elf_side(spec, loadout, elf_starts, goblin_starts, roadblocks=None, tiles=None):
    h = Half(spec)
    assert h.apply_loadout({"loadout": loadout})
    assert h.apply_slow_tiles({"tiles": tiles or []})
    assert h.apply_goblin_setup({"starts": goblin_starts, "roadblocks": roadblocks or []}) == (True, True)
    assert h.apply_elf_starts({"starts": elf_starts})
    b = botmod.Bot()
    b.handle({"type": "init", "static": h.static_for("elf")})
    return h, b


def moves(b, h):
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        reply = b.handle({"type": "obs", "obs": h.obs_for("elf")})
    assert "decision failed" not in err.getvalue(), err.getvalue()
    return reply["moves"]


def wait(h, goblin_moves):
    h.step(None, {"type": "action", "tick": h.tick, "moves": goblin_moves})


class LegalCheck:
    """Wraps a bot and records any move outside legal_targets."""

    def __init__(self, bot):
        self.bot = bot
        self.illegal = []

    def handle(self, msg):
        reply = self.bot.handle(msg)
        if msg.get("type") == "obs":
            for unit, move in zip(msg["obs"]["my"], reply["moves"]):
                if move is not None and move not in unit["legal_targets"]:
                    self.illegal.append((msg["obs"]["tick"], unit["idx"], move))
        return reply


class ElfMoveTest(unittest.TestCase):
    def test_recovers_from_waiting_when_every_long_route_looks_unsafe(self):
        # Like g006135: a safe pocket, long exits, and goblins beyond them. The old
        # route estimate returned stay for the rest of the night despite carried gifts.
        spec = make_spec([(0, 1, 16), (1, 2, 1), (2, 3, 1)], {0: 2, 1: 3},
                         n_goblins=2, elf_starts=[0], goblin_starts=[2, 3], t_max=2000)
        h, b = elf_side(spec, {"0": [0, 1]}, [0], [2, 3])
        self.assertEqual(moves(b, h), [None])
        obs = h.obs_for("elf")
        obs["tick"] = 1000
        reply = b.handle({"type": "obs", "obs": obs})
        self.assertEqual(reply["moves"], [1])

    def test_recovery_keeps_one_destination_until_carrying_changes(self):
        spec = make_spec(grid(7, 3), {0: 6, 1: 14}, elf_starts=[10], goblin_starts=[0], t_max=2000)
        h, b = elf_side(spec, {"0": [0, 1]}, [10], [0])
        moves(b, h)
        obs = h.obs_for("elf")
        obs["tick"] = 1000
        b.handle({"type": "obs", "obs": obs})
        target = b.elf_progress[0][2]
        self.assertIsNotNone(target)
        # At a new position another house is closer; recovery still shortens its
        # route to the committed destination rather than reversing direction.
        obs["tick"] += 1
        obs["my"][0]["node"] = 1 if target == 14 else 15
        pos = obs["my"][0]["node"]
        obs["my"][0]["legal_targets"] = [v for v, _ in b.adjE[pos]]
        reply = b.handle({"type": "obs", "obs": obs})
        self.assertEqual(b.elf_progress[0][2], target)
        self.assertLess(b.DE[target][reply["moves"][0]], b.DE[target][pos])
        obs["carrying"]["0"] = []
        obs["tick"] += 1
        b.handle({"type": "obs", "obs": obs})
        self.assertIsNone(b.elf_progress[0][2])

    def test_walks_to_its_destination_when_nobody_is_near(self):
        spec = make_spec(path(12), {0: 9}, elf_starts=[5], goblin_starts=[0], t_max=60)
        h, b = elf_side(spec, {"0": [0]}, [5], [0])
        self.assertEqual(moves(b, h), [6])

    def test_out_of_time_recovery_keeps_its_committed_destination(self):
        spec = make_spec(path(12), {0: 1, 1: 10}, elf_starts=[5], goblin_starts=[0], t_max=2000)
        h, b = elf_side(spec, {"0": [0, 1]}, [5], [0])
        moves(b, h)
        b.elf_progress[0][2] = 10
        budget = botmod.TICK_BUDGET
        botmod.TICK_BUDGET = 0.0
        try:
            self.assertEqual(moves(b, h), [6])  # nearest house is left; committed one is right
        finally:
            botmod.TICK_BUDGET = budget

    def test_takes_the_uncontested_destination_over_a_nearer_contested_one(self):
        # gift 0 at node 3 is two steps away but a goblin stands next to it; gift 1 at node 9 is free
        spec = make_spec(path(12), {0: 3, 1: 9}, elf_starts=[5], goblin_starts=[2], t_max=60)
        h, b = elf_side(spec, {"0": [0, 1]}, [5], [2])
        self.assertEqual(moves(b, h), [6])

    def test_goes_round_the_side_no_goblin_can_reach(self):
        # 5x5 grid, elf in the middle (12), gifts left (10) and right (14), goblin above the left one
        spec = make_spec(grid(5, 5), {0: 10, 1: 14}, elf_starts=[12], goblin_starts=[5], t_max=60)
        h, b = elf_side(spec, {"0": [0, 1]}, [12], [5])
        self.assertEqual(moves(b, h), [13])

    def test_keeps_moving_with_a_goblin_two_ticks_behind(self):
        spec = make_spec(path(12), {0: 10}, elf_starts=[5], goblin_starts=[3], t_max=60)
        h, b = elf_side(spec, {"0": [0]}, [5], [3])
        self.assertEqual(moves(b, h), [6])        # standing still would be a catch in two ticks

    def test_does_not_enter_a_road_a_goblin_is_walking_toward_it(self):
        # 0 -1- 1 -4- 2 -1- 3: the only way to the gift is the long road, and a goblin is on it
        spec = make_spec([(0, 1, 1), (1, 2, 4), (2, 3, 1)], {0: 3}, elf_starts=[1],
                         goblin_starts=[2], t_max=60)
        h, b = elf_side(spec, {"0": [0]}, [1], [2])
        wait(h, [1])                              # the goblin starts down the long road
        self.assertEqual(h.obs_for("elf")["goblins"][0]["transit"]["to"], 1)
        self.assertNotEqual(moves(b, h), [2])

    def test_does_not_commit_to_a_long_road_goblins_reach_first_while_a_safe_gift_exists(self):
        # from node 0: gift 0 behind an 8-tick road (0-1), two goblins waiting two steps beyond it;
        # gift 1 three 1-tick steps the other way
        edges = [(0, 1, 8), (1, 2, 1), (2, 3, 1), (0, 4, 1), (4, 5, 1), (5, 6, 1)]
        spec = make_spec(edges, {0: 1, 1: 6}, n_goblins=2, elf_starts=[0], goblin_starts=[3, 3], t_max=80)
        h, b = elf_side(spec, {"0": [0, 1]}, [0], [3, 3])
        self.assertEqual(moves(b, h), [4])

    def test_an_elf_with_nothing_to_carry_returns_a_legal_move(self):       # Review Focus 3
        spec = make_spec(grid(4, 4), {0: 15}, n_elves=2, elf_starts=[0, 5], goblin_starts=[10], t_max=60)
        h, b = elf_side(spec, {"0": [0], "1": []}, [0, 5], [10])
        out = moves(b, h)
        legal = h.obs_for("elf")["my"][1]["legal_targets"]
        self.assertTrue(out[1] is None or out[1] in legal)

    def test_out_of_time_an_elf_just_steps_toward_its_nearest_house(self):
        # as in the contested test above the careful choice is 6; without time it is the nearest house
        spec = make_spec(path(12), {0: 3, 1: 9}, elf_starts=[5], goblin_starts=[2], t_max=60)
        h, b = elf_side(spec, {"0": [0, 1]}, [5], [2])
        self.assertEqual(moves(b, h), [6])
        budget = botmod.TICK_BUDGET
        botmod.TICK_BUDGET = 0.0
        try:
            self.assertEqual(moves(b, h), [4])
        finally:
            botmod.TICK_BUDGET = budget

    def test_an_elf_on_a_road_gets_no_move(self):
        spec = make_spec([(0, 1, 3), (1, 2, 1)], {0: 2}, elf_starts=[0], goblin_starts=[2], t_max=60)
        h, b = elf_side(spec, {"0": [0]}, [0], [2])
        h.step({"type": "action", "tick": 0, "moves": [1]}, None)
        self.assertEqual(moves(b, h), [None])

    def test_first_obs_builds_the_maps_when_the_draft_was_missed(self):
        spec = make_spec(grid(4, 1), {0: 3}, elf_starts=[0], goblin_starts=[3], slow_ticks=8, t_max=60)
        h, b = elf_side(spec, {"0": [0]}, [0], [3], tiles=[1])
        moves(b, h)
        self.assertEqual(b.DG[0][2], 16)          # the slow tile came from the obs


class ElfHalfTest(unittest.TestCase):
    def test_delivers_everything_when_the_goblins_never_come(self):
        # node 36 has no roads at all: the goblin on it can never leave
        spec = make_spec(grid(6, 6), {0: 3, 1: 14, 2: 20, 3: 29, 4: 33, 5: 7}, elf_starts=[0],
                         goblin_starts=[36], t_max=200, n_nodes=37)
        res = play_half(spec, botmod.Bot(), StarterBot())
        self.assertEqual(res["delivered"], 6)
        self.assertLess(res["ticks"], 60)

    def test_every_move_is_legal_and_nothing_fails_over_full_halves(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            for seed in (0, 2, 5, 7, 8, 11):
                elf = LegalCheck(botmod.Bot())
                res = play_half(generate_map(seed, n_nodes=400), elf, GreedyBot())
                self.assertEqual(elf.illegal, [], seed)
                self.assertIsNone(res["forfeit"])
        self.assertNotIn("decision failed", err.getvalue())

    def test_delivers_more_than_the_greedy_elf_against_chasing_goblins(self):
        mine = greedy = 0
        for seed in (0, 4, 8):
            spec = generate_map(seed, n_nodes=400)
            mine += play_half(spec, botmod.Bot(), GreedyBot())["delivered"]
            greedy += play_half(spec, GreedyBot(), GreedyBot())["delivered"]
        self.assertGreater(mine, greedy)


if __name__ == "__main__":
    unittest.main()
