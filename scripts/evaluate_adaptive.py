"""Chronological replay using audited Coinbase scores and the seed's untouched holdout."""
import csv
from datetime import datetime,timezone
import json
import numpy as np
import sys
from collections import deque
from backend.v5 import adaptive,sequence

rows=[]
prices={}
for r in csv.DictReader(open(sys.argv[1],encoding="utf-8-sig")):
    t=int(datetime.fromisoformat(r["Inicio UTC"]).replace(tzinfo=timezone.utc).timestamp())
    ref=float(r["BTC-USD referencia"]); end=float(r["BTC-USD cierre"])
    for k,v in ((t,ref),(t+900,end)):
        if k in prices and prices[k]!=v:
            raise ValueError("inconsistent Coinbase prices")
        prices[k]=v
    rows.append((t,float(r["Puntaje V5 (0 a 1, sin calibrar)"]),
                 float(r["Puntaje Híbrido (0 a 1, sin calibrar)"]),int(end>ref)))
assert all(a[0]<b[0] for a,b in zip(rows,rows[1:]))
model=sequence.seed()
holdout=sequence.examples(prices,model["asof"])
first=holdout[int(.8*len(holdout))][0]
assert first>model["trained_until"]
history=deque()
daily={}
pending=None
results={k:[0,0,0.] for k in ("v5","hybrid","equal","tcn","lstm","adaptive","hybrid_adaptive")}
for t,v,h,y in rows:
    # Label at the boundary arrives after that boundary. Embargo one interval.
    if pending and pending[0]+900<t:
        history.append(pending)
        pending=None
    while history and history[0][0]<t-30*86400:history.popleft()
    raw={"v5":v,"hybrid":h}
    z=sequence.inputs(prices,t)
    ctx=z[1] if z else {}
    if t>=first and z:
        raw.update(sequence.predict(model["weights"],z[0]))
    hist=[(d,y0) for t0,d,y0 in history if t0+900<t]
    d=adaptive.compose(raw,ctx,None,hist)
    if pending:
        # Still unavailable for this call. Will become available on the next call.
        history.append(pending)
    pending=(t,d,y)
    if t>=first and z:
        scores=dict(raw,equal=(v+h)/2,adaptive=d["adaptive"],hybrid_adaptive=d["hybrid_adaptive"])
        for k,s in results.items():
            p=scores[k]
            s[0]+=1;s[1]+=int((p>=.5)==y);s[2]+=(p-y)**2
            if k!="v5":
                group=daily.setdefault(k,{})
                day=t//86400
                count,diff=group.get(day,(0,0))
                group[day]=(count+1,diff+int((p>=.5)==y)-int((v>=.5)==y))
print(json.dumps({k:dict(n=n,hits=h,accuracy=round(100*h/n,3),brier=round(b/n,6))
                  for k,(n,h,b) in results.items()},indent=2))

# Resample blocks of three consecutive UTC days to preserve short-range dependence.
for k,group in daily.items():
    a=np.array([group[d] for d in sorted(group)])
    rng=np.random.default_rng(108)
    idx=(rng.integers(len(a),size=(10000,int(np.ceil(len(a)/3)),1))+np.arange(3))%len(a)
    z=a[idx].sum(axis=(1,2))
    print(k,"paired difference in pp (approximate 95% block interval)",np.quantile(100*z[:,1]/z[:,0],[.025,.975]))
