"""Read-only Coinbase experiments. No connection to the trading engine."""
import os
from pathlib import Path

ROOT = Path(os.getenv("V5_HOME") or ("/data/coinbase-v5" if Path("/data").is_dir()
                                    else ".coinbase-v5"))
STEP = 900
GOAL = 500
BOOK_TARGET = 1000
