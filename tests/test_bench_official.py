import contextlib
import hashlib
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from helpers import ROOT
from tools import bench_official as bench


def row(candidate, role, seed, delivered, gifts=10, faults=None, score=None):
    return {"candidate": candidate, "opponent": "random", "role": role, "seed": seed,
            "kind": "walls", "n_gifts": gifts, "t_max": 100,
            "delivery_fraction": delivered / gifts, "unresolved_gifts": 0,
            "timing": {}, "result": {"delivered": delivered,
            "score": delivered if score is None else score, "ticks": 20,
            "forfeit": None, **({"faults": faults} if faults else {})}}


class OfficialSummaryTest(unittest.TestCase):
    def test_completion_progress_uses_stderr_every_twelve_halves_and_at_the_end(self):
        progress, output = io.StringIO(), io.StringIO()
        rows = list(range(25))
        with contextlib.redirect_stderr(progress), contextlib.redirect_stdout(output):
            self.assertEqual(bench.collect_rows(iter(rows), len(rows)), rows)
        lines = progress.getvalue().splitlines()
        self.assertEqual(len(lines), 3)
        self.assertIn("completed 12/25 halves", lines[0])
        self.assertIn("completed 24/25 halves", lines[1])
        self.assertIn("completed 25/25 halves", lines[2])
        self.assertEqual(output.getvalue(), "")

    def test_map_equal_averages_and_goblin_improvement_sign(self):
        rows = []
        for role in ("elf", "goblin"):
            rows.extend([row("old", role, 0, 50, 100), row("old", role, 1, 0, 2),
                         row("new", role, 0, 100, 100), row("new", role, 1, 1, 2)])
        summary = bench.summarize(rows, ["old", "new"], ["random"], ["elf", "goblin"])
        results = {r["role"]: r for r in summary if r["candidate"] == "new" and r["kind"] == "all"}
        self.assertEqual(results["elf"]["delivery_fraction"], 0.75)
        self.assertEqual(results["elf"]["improvement_pp"], 50.0)
        self.assertEqual(results["goblin"]["improvement_pp"], -50.0)

    def test_faults_for_both_sides_and_unresolved_gifts_are_preserved(self):
        rows = [row("old", "elf", 0, 1, faults={"elf": {"late": 2, "draft": ["loadout: late"]},
                                                   "goblin": {"illegal": 1}}),
                row("old", "elf", 1, 2, faults={"elf": {"late": 3, "draft": ["starts: illegal"]}})]
        rows[1]["result"]["forfeit"] = "elf"
        rows[1]["unresolved_gifts"] = 4
        rows[0]["result"]["ticks"] = 100
        result = bench.summarize(rows, ["old"], ["random"], ["elf"])[0]
        self.assertEqual(result["faults"]["elf"]["late"], 5)
        self.assertEqual(result["faults"]["elf"]["draft"], ["loadout: late", "starts: illegal"])
        self.assertEqual(result["faults"]["goblin"], {"illegal": 1})
        self.assertEqual(result["forfeits"], 1)
        self.assertEqual(result["candidate_forfeits"], 1)
        self.assertEqual(result["unresolved_gifts"], 4)
        self.assertEqual(result["night_limit_halves"], 1)

    def test_game_points_use_official_scores_and_only_complete_pairs(self):
        rows = [row("old", "elf", 0, 3, score=9), row("old", "goblin", 0, 4),
                row("old", "elf", 1, 5), row("old", "goblin", 1, 5),
                row("old", "elf", 2, 1), row("old", "goblin", 2, 3),
                row("old", "elf", 3, 10)]
        games, summaries = bench.game_summaries(rows, ["old"], ["random"])
        self.assertEqual(len(games), 3)
        result = summaries[0]
        self.assertEqual((result["wins"], result["draws"], result["losses"]), (1, 1, 1))
        self.assertEqual(result["points"], 0.5)
        self.assertAlmostEqual(result["margin"], 0.1)

    def test_fixed_seeds_validation_and_balanced_random_combinations(self):
        combos = tuple((kind, elves) for elves in range(1, 5) for kind in ("grid", "walls", "spatial"))
        maps = SimpleNamespace(COMBOS=combos, league_seed=lambda c, rng: rng.randrange(1000000) * 12 + combos.index(c))
        kit = {"harness.maps": maps}
        self.assertEqual(bench.resolve_seeds("2,5-7", kit), [2, 5, 6, 7])
        seeds = bench.resolve_seeds("random:24", kit)
        self.assertEqual([s % 12 for s in seeds], list(range(12)) * 2)
        seeds = bench.resolve_seeds("random:3", kit, "walls", 3)
        self.assertEqual([combos[s % 12] for s in seeds], [("walls", 3)] * 3)
        for text in ("0,0", "4-1", "random:0"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                bench.resolve_seeds(text, kit)
        with self.assertRaisesRegex(ValueError, "fixed seeds"):
            bench.resolve_seeds("1", kit, kind="walls")

    def test_parallel_subprocess_runs_are_refused_before_starting_bots(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
            bench.main(["not-a-bot.py", "--jobs", "2"])
        self.assertEqual(caught.exception.code, 2)


@unittest.skipUnless((bench.DEFAULT_KIT / "game/engine.py").is_file(), "official player kit not installed")
class OfficialIntegrationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.kit = bench.load_kit(bench.DEFAULT_KIT)
        cls.config = cls.kit["game.config"].GameConfig(
            graph_kind="grid", n_nodes=8, n_elves=1, n_goblins=1, n_gifts=2,
            n_roadblocks=0, n_slow_tiles=1, slow_tiles_when="loadout", t_max=30, seed=0)
        graph = {i: {} for i in range(8)}
        for i in range(7):
            graph[i][i + 1] = graph[i + 1][i] = 1
        cls.scenario = cls.kit["game.graph_gen"].Scenario(
            graph=graph, gift_dests={0: 6, 1: 7}, elf_starts=[0], goblin_starts=[2])
        cls.bot = str(Path(ROOT) / "bot/bot.py")

    def test_real_runner_and_handle_adapter_agree_on_small_half(self):
        results = []
        for in_process in (False, True):
            result = bench.run_half(bench.DEFAULT_KIT, self.config, self.scenario,
                                    self.bot, "random", "random", "elf", in_process)
            results.append(result)
            self.assertIsNone(result["result"]["forfeit"])
            self.assertNotIn("faults", result["result"])
            self.assertEqual(result["unresolved_gifts"], 0)
            self.assertEqual(result["timing"]["elf"]["timeout_enforced"], not in_process)
            self.assertGreater(result["timing"]["elf"]["obs_count"], 0)
            self.assertIn("choose_loadout", result["timing"]["elf"]["draft_ms"])
            self.assertIn("place_slow_tiles", result["timing"]["elf"]["draft_ms"])
        self.assertEqual(results[0]["result"], results[1]["result"])
        # The repeated halves do not modify the scenario shared by all candidates.
        self.assertEqual(self.scenario.graph[0][1], 1)
        self.assertEqual(self.scenario.elf_starts, [0])

    def test_handle_adapter_receives_string_json_keys_and_rejects_missing_tick(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "broken.py"
            path.write_text(
                "class Bot:\n"
                "    def handle(self, msg):\n"
                "        if msg['type'] == 'init': return {'type': 'ready', 'name': 'broken'}\n"
                "        if msg['type'] == 'obs':\n"
                "            assert '0' in msg['obs']['carrying']\n"
                "            return {'type': 'action', 'moves': [None]}\n")
            policy = bench.HandlePolicy(path, "elf", self.kit)
            policy.reset({"my_units": [0]})
            with self.assertRaises(self.kit["protocol.game_loop"].Forfeit):
                policy.act({"tick": 0, "carrying": {0: [0]}})
            self.assertIn("without its tick", policy.forfeited)

    def test_reusing_a_bot_path_does_not_keep_an_older_source_module(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "candidate.py"
            path.write_text("class Bot: version = 1")
            first = bench._bot_module(path)
            path.write_text("class Bot: version = 2")
            second = bench._bot_module(path)
            self.assertEqual(first.Bot.version, 1)
            self.assertEqual(second.Bot.version, 2)
            self.assertIsNot(first, second)

    def test_replay_log_contains_official_frames_and_result(self):
        with tempfile.TemporaryDirectory() as directory:
            result = bench.run_half(bench.DEFAULT_KIT, self.config, self.scenario, self.bot,
                                    "random", "random", "goblin", True, directory)
            log = json.loads(Path(result["log"]).read_text())
            self.assertEqual(log["result"], result["result"])
            self.assertEqual(log["seed"], self.config.seed)
            self.assertEqual(log["goblin"], self.bot)
            self.assertIn("moves", log["frames"][1])
            self.assertEqual(log["frames"][-1]["score"], result["result"]["delivered"])

    def test_report_saves_resolved_seeds_and_engine_identity(self):
        output = io.StringIO()
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "report.json"
            bench._MAPS.clear()
            try:
                with patch.object(self.kit["harness.maps"], "league_config", return_value=self.config), \
                     patch.object(self.kit["game.graph_gen"], "generate_scenario", return_value=self.scenario), \
                     contextlib.redirect_stdout(output), contextlib.redirect_stderr(io.StringIO()):
                    report = bench.main([self.bot, "--role", "elf", "--opponents", "random",
                                         "--seeds", "0", "--in-process", "--output", str(target), "--json"])
            finally:
                bench._MAPS.clear()
            self.assertEqual(json.loads(target.read_text()), report)
        self.assertEqual(json.loads(output.getvalue()), report)
        self.assertEqual(report["seeds"], [0])
        self.assertEqual(report["mode"], "official_engine_in_process_screening")
        self.assertIn("game/engine.py", report["kit_sha256"])
        self.assertEqual(report["bot_sha256"][str(Path(self.bot).resolve())],
                         hashlib.sha256(Path(self.bot).read_bytes()).hexdigest())
        self.assertIn("does not enforce deadlines", report["limitations"])

    def test_bot_hash_is_captured_before_the_first_game(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "candidate.py"
            source = b"class Bot: version = 1"
            path.write_bytes(source)

            def play(job):
                path.write_bytes(b"class Bot: version = 2")
                return row(str(path), "elf", 0, 1)

            with patch.object(bench, "one_half", side_effect=play), \
                 contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                report = bench.main([str(path), "--role", "elf", "--opponents", "random",
                                     "--seeds", "0", "--in-process", "--json"])
            self.assertEqual(report["bot_sha256"][str(path.resolve())], hashlib.sha256(source).hexdigest())
            self.assertNotEqual(path.read_bytes(), source)


if __name__ == "__main__":
    unittest.main()
