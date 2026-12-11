import argparse
import json
import logging
import threading

from ..db import store
from . import runner

ap = argparse.ArgumentParser(prog="python -m aquasense.scheduler", description="Refresh watched sites.")
ap.add_argument("--once", action="store_true", help="one pass, then exit")
ap.add_argument("--interval", type=int, default=runner.INTERVAL_S, help="seconds between passes")
args = ap.parse_args()

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
store.init()
runner.seed_defaults()
if args.once:
    print(json.dumps(runner.refresh_all(), indent=2))
else:
    runner.run_forever(threading.Event(), args.interval)
