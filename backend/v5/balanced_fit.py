"""CPU-only challenger fit, outside the signal process, with chronological holdout."""
import json
import os
import sqlite3
import time
from contextlib import closing

import numpy as np
from . import ROOT, STEP, v6, v6_transformer


def fit(prices, cutoff):
    from sklearn.linear_model import LogisticRegression
    rows=[]
    for t in sorted(prices):
        if t+STEP>=cutoff or t+STEP not in prices:
            continue
        x=v6.tokens(prices,t)
        if x is not None:
            rows.append((x,int(prices[t+STEP]>prices[t])))
    n=len(rows)
    if n<1500:
        raise ValueError("Insufficient complete Coinbase windows")
    x=np.stack([r[0] for r in rows])
    y=np.array([r[1] for r in rows])
    a,b=int(n*.7),int(n*.85)
    train,cal,test=slice(0,a-17),slice(a,b-17),slice(b,n)
    if any(len(set(y[i]))<2 for i in (train,cal,test)):
        raise ValueError("Incomplete direction coverage")
    z=v6.design(x)
    mean=z[train].mean(0)
    scale=np.maximum(z[train].std(0),1e-5)
    m=LogisticRegression(C=.005,class_weight="balanced",max_iter=200).fit((z[train]-mean)/scale,y[train])
    v=dict(mean=mean.tolist(),scale=scale.tolist(),coef=m.coef_[0].tolist(),intercept=float(m.intercept_[0]))
    tr=v6_transformer.fit(x[train],y[train],x[cal],y[cal],epochs=5,balanced=True)
    def metrics(p):
        pred=p>=.5
        yy=y[test]
        return dict(n=len(yy),hits=int(sum(pred==yy)),up=int(sum(pred)),
                    balanced=float(np.mean([np.mean(pred[yy==i]==i) for i in (0,1)])),
                    brier=float(np.mean((p-yy)**2)))
    tests=dict(v6_bal=metrics(v6.sigmoid(m.decision_function((z[test]-mean)/scale))),
               transformer_bal=metrics(v6.sigmoid(v6_transformer.logits(tr["weights"],x[test])
                                            *tr["cal_coef"]+tr["cal_intercept"])))
    return dict(asof=cutoff,n=n,v6=v,transformer=tr,test=tests)


def main():
    if hasattr(os,"nice"):
        os.nice(5)
    t=int(time.time()//STEP)*STEP
    with closing(sqlite3.connect((ROOT/"journal.sqlite3").resolve().as_uri()+"?mode=ro",uri=True)) as db:
        prices=dict(db.execute("SELECT t+900,c FROM quarters WHERE t>=? AND t+900<? AND c>0 AND v>0",
                               (t-120*86400,t)))
    result=fit(prices,t)
    tmp=ROOT/"balanced.tmp"
    tmp.write_text(json.dumps(result,allow_nan=False))
    tmp.replace(ROOT/"balanced.json")


if __name__=="__main__":
    main()
