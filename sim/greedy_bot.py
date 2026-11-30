"""Run the local chasing/nearest-gift opponent over the official JSON protocol."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from sim.bots import GreedyBot

Bot = GreedyBot


if __name__ == "__main__":
    bot = Bot()
    for line in sys.stdin:
        message = json.loads(line)
        reply = bot.handle(message)
        if reply is not None:
            print(json.dumps(reply), flush=True)
        if message.get("type") == "game_over":
            break
