import time
import unittest

from helpers import make_spec, path
import bot as botmod
from sim.engine import Half


class TimedTourTest(unittest.TestCase):
    def setUp(self):
        # From node 2, visiting the nearest gift first gives 3->5->0 in
        # eight ticks. Visiting 0->3->5 instead delivers all three in seven.
        spec = make_spec(path(7), {0: 0, 1: 3, 2: 5}, elf_starts=[2],
                         goblin_starts=[4], t_max=7)
        self.bot = botmod.Bot()
        self.bot.handle({"type": "init", "static": Half(spec).static_for("elf")})
        self.bot._set_slow([])
        self.bot._set_blocked([])
        self.bot.DG.work(time.perf_counter() + 1)
        self.bot.gamma = 0.95
        self.bot.loss = [0.0, 1.0, 2.0, 3.0]
        self.bot.place = {0: 0, 3: 1, 5: 2}
        self.bot.started = time.perf_counter()

    def plan(self, dests=None):
        return self.bot._elf_timed_tour(
            2, [0, 3, 5] if dests is None else dests, [], [], 0, 0.6, 3)

    def test_farther_first_gift_rescues_the_only_timely_complete_tour(self):
        value, first = self.plan()
        self.assertEqual(first, 0)
        self.assertAlmostEqual(value, 0.95**2 + 0.95**5 + 0.95**7)

    def test_existing_feasible_route_keeps_its_decision(self):
        self.bot.t_max = 8
        self.assertIsNone(self.plan())

    def test_no_complete_tour_can_fit_leaves_existing_risk_policy_in_charge(self):
        self.bot.t_max = 6
        self.assertIsNone(self.plan())

    def test_exhausted_move_budget_abandons_the_search(self):
        self.bot.started = time.perf_counter() - botmod.TICK_BUDGET - 1
        self.assertIsNone(self.plan())

    def test_large_or_duplicate_loadouts_do_not_enter_permutation_search(self):
        self.assertIsNone(self.plan(list(range(7))))
        self.assertIsNone(self.plan([0, 3, 3]))
        self.assertIsNone(self.plan([3]))

    def test_supplied_tour_evaluates_destinations_beyond_normal_chain_limit(self):
        # The normal five-house horizon must not truncate a six-house timed tour.
        self.bot.t_max = 30
        self.bot.loss = [float(i) for i in range(7)]
        self.bot.place = {d: d for d in range(6)}
        value = self.bot._chain(6, 5, list(range(6)), [], 0, 0.6,
                                threats=[], tour=tuple(range(5, -1, -1)))
        self.assertAlmostEqual(value, sum(0.95**i for i in range(1, 7)))


if __name__ == "__main__":
    unittest.main()
