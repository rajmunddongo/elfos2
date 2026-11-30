import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import helpers  # Adds the repository root to sys.path.
from test_replay import small_replay
from tools.bench_replays import main, one_half, select_maps, summarize


def export(game_id, version=3, role="elf", opponent="smart", weight=3):
    game = small_replay()
    game.update(id=game_id, elf=f"DROP-TABLE@{version}" if role == "elf" else opponent,
                goblin=opponent if role == "elf" else f"DROP-TABLE@{version}",
                delivered=99, ticks=4, forfeit=None)
    game["graph"]["0"]["1"] = game["graph"]["1"]["0"] = weight
    return game


class ReplayBenchTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)

    def write(self, game):
        (self.path / (game["id"] + ".json")).write_text(json.dumps(game))

    def test_newest_numeric_version_is_selected_before_map_deduplication(self):
        self.write(export("g001", version=3))
        self.write(export("g002", version=10))
        self.write(export("g003", version=9))
        version, maps = select_maps(self.path)
        self.assertEqual(version, "DROP-TABLE@10")
        self.assertEqual([m["source_id"] for m in maps], ["g002"])

    def test_effective_graph_source_is_fixed_and_role_filter_selects_the_other_half(self):
        self.write(export("g001", role="elf", weight=3))
        self.write(export("g002", role="goblin", weight=8))
        _, maps = select_maps(self.path)
        self.assertEqual(len(maps), 1)
        self.assertEqual(maps[0]["source_id"], "g001")
        _, maps = select_maps(self.path, source_role="goblin")
        self.assertEqual(maps[0]["source_id"], "g002")

    def test_explicit_version_and_source_opponent_filter(self):
        self.write(export("g001", version=2, opponent="reference"))
        self.write(export("g002", version=3, opponent="smart"))
        version, maps = select_maps(self.path, version=2, source_opponent="reference")
        self.assertEqual(version, "DROP-TABLE@2")
        self.assertEqual(maps[0]["source_id"], "g001")
        with self.assertRaisesRegex(ValueError, "source filters"):
            select_maps(self.path, source_opponent="heuristic")

    def test_missing_team_or_version_is_reported(self):
        self.write(export("g001"))
        with self.assertRaisesRegex(ValueError, "no replay exports for team"):
            select_maps(self.path, team="another-team")
        with self.assertRaisesRegex(ValueError, "DROP-TABLE@8"):
            select_maps(self.path, version=8)

    def test_local_halves_keep_recorded_scores_separate_and_assign_roles(self):
        self.write(export("g001"))
        _, maps = select_maps(self.path)
        for role in ("elf", "goblin"):
            with self.subTest(role=role):
                result = one_half((maps[0], "starter", "greedy", "greedy", role, False))
                self.assertIsNone(result["result"]["forfeit"])
                self.assertEqual(result["source"]["recorded"]["delivered"], 99)
                self.assertLessEqual(result["result"]["delivered"], 2)
                self.assertEqual(result["elf_bot"], "starter" if role == "elf" else "greedy")
                self.assertEqual(result["goblin_bot"], "greedy" if role == "elf" else "starter")

    def test_first_process_is_closed_if_second_bot_fails_to_start(self):
        self.write(export("g001"))
        _, maps = select_maps(self.path)
        closed = []

        class Bot:
            def close(self):
                closed.append(True)

        def factory(name, proc):
            if name == "bad":
                raise RuntimeError("could not start")
            return Bot

        with patch("tools.bench_replays.load_bot", side_effect=factory):
            with self.assertRaisesRegex(RuntimeError, "could not start"):
                one_half((maps[0], "good", "bad", "bad", "elf", True))
        self.assertEqual(closed, [True])

    def test_summary_averages_each_map_equally_and_reverses_goblin_gain(self):
        rows = []
        for role in ("elf", "goblin"):
            for candidate, fractions in (("old", [0.5, 0.0]), ("new", [1.0, 0.5])):
                for fraction in fractions:
                    rows.append({"candidate": candidate, "role": role, "opponent": "greedy",
                                 "kind": "walls", "delivery_fraction": fraction,
                                 "result": {"forfeit": None},
                                 "timing": {"elf": None, "goblin": None}})
        summary = summarize(rows, ["old", "new"], ["greedy"], ["elf", "goblin"])
        new = {s["role"]: s for s in summary if s["candidate"] == "new" and s["kind"] == "all"}
        self.assertEqual(new["elf"]["delivery_fraction"], 0.75)
        self.assertEqual(new["elf"]["improvement_pp"], 50.0)
        self.assertEqual(new["goblin"]["improvement_pp"], -50.0)

    def test_json_report_identifies_local_simulation(self):
        self.write(export("g001"))
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            report = main([str(self.path), "starter", "greedy", "--opponents", "baseline",
                           "--role", "elf", "--jobs", "1", "--json"])
        self.assertEqual(json.loads(output.getvalue()), json.loads(json.dumps(report)))
        self.assertEqual(report["mode"], "local_simulation_on_replay_maps")
        self.assertEqual(len(report["rows"]), 2)
        self.assertIn("not new official scores", report["limitations"])

    def test_subprocess_mode_rejects_ignored_constant_overrides(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as error:
                main([str(self.path), "mine:LAMBDA=0.8", "--proc"])
        self.assertEqual(error.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
