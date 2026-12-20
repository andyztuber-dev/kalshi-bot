"""Train a fixed research challenger; do not promote from retrospective results."""
import csv, json, sys
from datetime import datetime, timezone
from pathlib import Path
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler
from backend.v5 import v6

def main(source, target):
    seed=json.loads(Path(target).read_text())
    prices={}; rows=[]
    for r in csv.DictReader(open(source,encoding='utf-8-sig')):
        t=int(datetime.fromisoformat(r['Inicio UTC']).replace(tzinfo=timezone.utc).timestamp())
        ref=float(r['BTC-USD referencia']); close=float(r['BTC-USD cierre'])
        if t in prices or (rows and t<=rows[-1][0]):raise ValueError('unordered or repeated interval')
        if not all(np.isfinite([ref,close])) or min(ref,close)<=0:raise ValueError('invalid prices')
        prices[t]=ref; rows.append((t,int(close>ref)))
    data=[(t,x,y) for t,y in rows if (x:=v6.tokens(prices,t)) is not None]
    n=len(data);s=int(.65*n);c=int(.8*n)
    train,cal,test=data[:s-1],data[s:c-1],data[c:]
    assert train[-1][0]+900<cal[0][0] and cal[-1][0]+900<test[0][0]
    assert test[0][0]==seed['validation']['test_from'] and test[-1][0]+900==seed['asof']
    def xy(rs):
        return np.stack([v6.regime_design(x) for _,x,_ in rs]),np.array([y for _,_,y in rs])
    x,y=xy(train); scaler=StandardScaler().fit(x)
    model=LogisticRegression(C=.02,max_iter=500).fit(scaler.transform(x),y)
    xc,yc=xy(cal)
    calibrator=LogisticRegression(C=1).fit(model.decision_function(scaler.transform(xc))[:,None],yc)
    candidate=dict(asof=seed['asof'],mean=scaler.mean_.tolist(),scale=scaler.scale_.tolist(),
        coef=(model.coef_[0]*calibrator.coef_[0,0]).tolist(),
        intercept=float(model.intercept_[0]*calibrator.coef_[0,0]+calibrator.intercept_[0]))
    validation={}
    for name,rs in [('calibration',cal),('test',test)]:
        _,y=xy(rs)
        validation[name]={'candidate':v6.metrics(y,[v6.regime_score(candidate,x) for _,x,_ in rs]),
                          'v6':v6.metrics(y,[v6.score(seed,x) for _,x,_ in rs])}
    candidate['validation']=dict(**validation, research_only=True)
    seed['regime_candidate']=candidate
    Path(target).write_text(json.dumps(seed,allow_nan=False))
    print(json.dumps(validation))
if __name__=='__main__':main(*sys.argv[1:])
