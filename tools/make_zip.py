#!/usr/bin/env python3
"""Build the upload: dist/sleigh-and-seek-bot.zip with bot.py at its root.

    python tools/make_zip.py

Upload it on the team page with language `python` and entry file `bot.py`.
"""
import os
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SOURCE = os.path.join(ROOT, "bot", "bot.py")
TARGET = os.path.join(ROOT, "dist", "sleigh-and-seek-bot.zip")


def main(argv=None):
    os.makedirs(os.path.dirname(TARGET), exist_ok=True)
    with zipfile.ZipFile(TARGET, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(SOURCE, "bot.py")
    return TARGET


if __name__ == "__main__":
    print(main(sys.argv[1:]))
