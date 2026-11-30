import os
import sys
import tempfile
import unittest
import zipfile

from helpers import ROOT
from sim.mapgen import generate_map
from sim.play import ProcBot, play_half

sys.path.insert(0, os.path.join(ROOT, "tools"))
import make_zip  # noqa: E402


class ZipTest(unittest.TestCase):
    def test_the_upload_holds_only_bot_py_and_it_plays(self):
        path = make_zip.main([])
        self.assertEqual(path, os.path.join(ROOT, "dist", "sleigh-and-seek-bot.zip"))
        with zipfile.ZipFile(path) as z:
            self.assertEqual(z.namelist(), ["bot.py"])
            with tempfile.TemporaryDirectory() as tmp:
                z.extractall(tmp)
                bot = os.path.join(tmp, "bot.py")
                elf, gob = ProcBot([sys.executable, bot]), ProcBot([sys.executable, bot])
                try:
                    res = play_half(generate_map(2, n_nodes=400), elf, gob, max_ticks=60)
                finally:
                    elf.close()
                    gob.close()
        self.assertIsNone(res["forfeit"])
        self.assertEqual((elf.late_ticks, gob.late_ticks), (0, 0))
        self.assertLess(os.path.getsize(path), 10 * 1024 * 1024)


if __name__ == "__main__":
    unittest.main()
