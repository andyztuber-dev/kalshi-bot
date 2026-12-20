"""Periodic low-priority research fit on the same Coinbase closed candle store."""
import json
import os
import time
from sqlalchemy import create_engine
from backend.btcmarket import coinbase_windows as windows
from . import ROOT,STEP,journal,sequence


def main():
    if hasattr(os,"nice"):
        os.nice(8)
    now=int(time.time()//STEP)*STEP
    source=create_engine(os.environ.get("DATABASE_URL") or "sqlite:///./tradingbot.db")
    try:
        rows=journal.read_candles(source,now-30*86400,now)
    finally:
        source.dispose()
    valid=windows.clean(rows,now-30*86400,now,60)
    # Sampling uses only the exact minute ending at each quarter-hour.
    refs={int(r[0])+60:r[4] for r in valid if (int(r[0])+60)%STEP==0}
    fitted=sequence.fit(refs,now)
    try:
        prior=json.loads((ROOT/"sequence.json").read_text())
    except (OSError,ValueError):
        prior=sequence.seed()
    fitted=sequence.retain_unless_better(prior,fitted,refs)
    if fitted["asof"]<now:
        raise ValueError("no chronologically independent model comparison")
    path=ROOT/"sequence.tmp"
    path.write_text(json.dumps(fitted,allow_nan=False))
    path.replace(ROOT/"sequence.json")


if __name__=="__main__":
    main()
