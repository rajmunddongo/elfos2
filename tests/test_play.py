import os
import sys
import unittest

from helpers import ROOT, make_spec, path
from sim.bots import GreedyBot, RandomBot, StarterBot
from sim.mapgen import generate_map
from sim.play import ProcBot, load_bot, play_game, play_half

STARTER = os.path.join(ROOT, "sim", "starter_bot.py")


class NoTickBot(StarterBot):
    def handle(self, msg):
        reply = super().handle(msg)
        if reply and reply.get("type") == "action":
            del reply["tick"]
        return reply


class StaleTickBot(GreedyBot):
    def handle(self, msg):
        reply = super().handle(msg)
        if reply and reply.get("type") == "action":
            reply["tick"] -= 1
        return reply


class PlayHalfTest(unittest.TestCase):
    def test_two_starter_bots_finish_a_half(self):
        spec = generate_map(0, n_nodes=400)
        res = play_half(spec, StarterBot(), StarterBot())
        self.assertLessEqual(res["delivered"] + res["destroyed"], res["n_gifts"])
        self.assertLessEqual(res["ticks"], spec.t_max)
        self.assertIsNone(res["forfeit"])

    def test_greedy_elves_deliver_more_than_starter_elves(self):
        spec = generate_map(0, n_nodes=400)
        greedy = play_half(spec, GreedyBot(), StarterBot())
        starter = play_half(spec, StarterBot(), StarterBot())
        self.assertGreater(greedy["delivered"], starter["delivered"])

    def test_greedy_goblins_stop_more_than_starter_goblins(self):
        spec = generate_map(0, n_nodes=400)
        chased = play_half(spec, GreedyBot(), GreedyBot())
        free = play_half(spec, GreedyBot(), StarterBot())
        self.assertLess(chased["delivered"], free["delivered"])

    def test_random_bot_plays_legally(self):
        spec = generate_map(3, n_nodes=400)
        res = play_half(spec, RandomBot(1), RandomBot(2), max_ticks=200)
        self.assertIsNone(res["forfeit"])

    def test_an_action_without_its_tick_forfeits(self):
        spec = make_spec(path(6), {0: 5, 1: 0}, elf_starts=[2], goblin_starts=[4], t_max=30)
        res = play_half(spec, NoTickBot(), StarterBot())
        self.assertEqual(res["forfeit"], "elf")
        res = play_half(spec, StarterBot(), NoTickBot())
        self.assertEqual(res["forfeit"], "goblin")
        self.assertEqual(res["score"], 2)

    def test_an_action_for_an_earlier_tick_is_skipped(self):
        spec = make_spec(path(6), {0: 5}, elf_starts=[2], goblin_starts=[0], t_max=12)
        res = play_half(spec, StaleTickBot(), StarterBot())
        self.assertEqual(res["delivered"], 0)        # its elf never moved
        self.assertIsNone(res["forfeit"])

    def test_a_game_is_two_halves_with_sides_swapped(self):
        spec = generate_map(0, n_nodes=400)
        res = play_game(spec, GreedyBot, StarterBot)
        self.assertEqual(res["n_gifts"], spec.n_gifts)
        self.assertGreater(res["a"], res["b"])


class ProcBotTest(unittest.TestCase):
    def test_the_official_starter_plays_a_half_over_the_protocol(self):
        spec = generate_map(0, n_nodes=400)
        elf = ProcBot([sys.executable, STARTER])
        gob = ProcBot([sys.executable, STARTER])
        try:
            res = play_half(spec, elf, gob, max_ticks=120)
        finally:
            elf.close()
            gob.close()
        self.assertIsNone(res["forfeit"])
        self.assertEqual((elf.late_ticks, gob.late_ticks), (0, 0))
        self.assertGreater(elf.max_tick_ms, 0.0)

    def test_load_bot_by_name_and_by_path(self):
        self.assertIsInstance(load_bot("greedy")(), GreedyBot)
        bot = load_bot(STARTER, proc=True)()
        try:
            self.assertIsInstance(bot, ProcBot)
        finally:
            bot.close()


if __name__ == "__main__":
    unittest.main()
