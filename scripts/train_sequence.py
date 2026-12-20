"""Reproduce the seed from the previously audited Coinbase 90-day CSV."""
import csv
import json
import sys
from datetime import datetime,timezone
from backend.v5 import sequence

prices={}
for row in csv.DictReader(open(sys.argv[1],encoding="utf-8-sig")):
    t=int(datetime.fromisoformat(row["Inicio UTC"]).replace(tzinfo=timezone.utc).timestamp())
    for k,v in ((t,float(row["BTC-USD referencia"])),(t+900,float(row["BTC-USD cierre"]))):
        if k in prices and prices[k]!=v:
            raise ValueError("inconsistent Coinbase reference")
        prices[k]=v
result=sequence.fit(prices,max(prices))
print(result["samples"],result["validation"])
sequence.SEED.write_text(json.dumps(result,allow_nan=False,separators=(",",":"))+"\n")
