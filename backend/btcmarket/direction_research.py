"""Chronological offline BTC-USD direction benchmark: full 900s from candle close.
No order execution; the selected research candidate is not automatically promoted.
"""
import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.metrics import accuracy_score, brier_score_loss, log_loss
from xgboost import XGBClassifier
from lightgbm import LGBMClassifier

from backend.btcmarket.hybrid_model import build_features

def dataset(candles):
    core, target=build_features(candles)
    raw=pd.DataFrame(candles).drop_duplicates("time").set_index("time").reindex(core.index)
    price=raw.close.where(raw.close>0)
    ret=np.log(price).diff()
    extras=pd.DataFrame(index=core.index)
    for w in (3,10,30,60):
        extras[f"return_{w}"]=np.log(price/price.shift(w))
        extras[f"volatility_{w}"]=ret.rolling(w).std()
        extras[f"volume_{w}"]=raw.volume.rolling(w).mean()
    extras["vol_ratio"]=extras.volatility_10/extras.volatility_60.where(extras.volatility_60>0)
    extras["volume_ratio_extra"]=extras.volume_3/extras.volume_60.where(extras.volume_60>0)
    extras["body"]=(raw.close-raw.open)/price
    extras["close_position"]=(raw.close-raw.low)/(raw.high-raw.low).where(raw.high>raw.low)
    extras["range30"]=(raw.high.rolling(30).max()-raw.low.rolling(30).min())/price
    extras["hour_sin"]=np.sin((core.index%86400)/86400*2*np.pi)
    extras["hour_cos"]=np.cos((core.index%86400)/86400*2*np.pi)
    return core.join(extras).assign(target=target).replace([np.inf,-np.inf],np.nan).dropna(),list(core.columns)

def partitions(data):
    # Label time = observation + 900. Enforce actual timestamp separation.
    a,b,c=[int(data.index[int(len(data)*f)]) for f in (.60,.75,.85)]
    return (data[data.index+900<a],data[(data.index>=a)&(data.index+900<b)],
            data[(data.index>=b)&(data.index+900<c)],data[data.index>=c])

def metric(y,p):
    p=np.clip(np.asarray(p),1e-6,1-1e-6)
    return {"samples":len(y),"accuracy":None if np.all(p==.5) else float(accuracy_score(y,p>=.5)),
            "brier":float(brier_score_loss(y,p)),"log_loss":float(log_loss(y,p,labels=[0,1]))}

def calibrated(p_cal,y_cal,p):
    def logits(x):
        x=np.clip(np.asarray(x),1e-5,1-1e-5)
        return np.log(x/(1-x)).reshape(-1,1)
    model=LogisticRegression(C=1).fit(logits(p_cal),y_cal)
    return model.predict_proba(logits(p))[:,1]

def evaluate(candles):
    ordered=sorted({r["time"]:r for r in candles}.values(),key=lambda r:r["time"])
    data,core=dataset(ordered)
    train,cal,valid,test=partitions(data)
    if min(len(train),len(cal),len(valid),len(test))<250 or any(x.target.nunique()!=2 for x in (train,cal,valid,test)):
        raise ValueError("Insufficient complete chronological observations")
    # Comparisons use exactly the same sample, including missing-candle exclusions.
    y=train.target.astype(int);yc=cal.target.astype(int)
    features=[k for k in data.columns if k!="target"]
    def modelset():
        return {
            "XGBoost":XGBClassifier(n_estimators=200,max_depth=3,learning_rate=.03,n_jobs=1,random_state=42),
            "LightGBM":LGBMClassifier(n_estimators=200,num_leaves=15,learning_rate=.03,n_jobs=1,verbosity=-1,random_state=42),
            "Logistic":make_pipeline(StandardScaler(),LogisticRegression(max_iter=2000)),
        }
    pv={"Neutral_50":np.full(len(valid),.5),"Historical_rate":np.full(len(valid),float(y.mean()))}
    pt={"Neutral_50":np.full(len(test),.5),"Historical_rate":np.full(len(test),float(y.mean()))}
    # Old ensemble uses current model's core features and inverse validation losses.
    old=[]
    for name,m in modelset().items():
        m.fit(train[core],y)
        pcal=m.predict_proba(cal[core])[:,1]
        old.append((1/max(.001,log_loss(yc,pcal,labels=[0,1])),m))
    w=sum(x[0] for x in old)
    for frame,d in ((valid,pv),(test,pt)):
        d["Current_ensemble"]=sum(weight*m.predict_proba(frame[core])[:,1] for weight,m in old)/w
    enhanced=[]
    for name,m in modelset().items():
        m.fit(train[features],y)
        pcal=m.predict_proba(cal[features])[:,1]
        key=name+"_calibrated"
        pv[key]=calibrated(pcal,yc,m.predict_proba(valid[features])[:,1])
        pt[key]=calibrated(pcal,yc,m.predict_proba(test[features])[:,1])
        enhanced.append(key)
    pv["Calibrated_ensemble"]=np.mean([pv[k] for k in enhanced],axis=0)
    pt["Calibrated_ensemble"]=np.mean([pt[k] for k in enhanced],axis=0)
    # Evaluate selection on fixed non-overlapping horizons; all rolling minutes are descriptive.
    vmask=(valid.index+60)%900==0
    tmask=(test.index+60)%900==0
    vmetrics={k:metric(valid.target[vmask],p[vmask]) for k,p in pv.items()}
    selected=min(vmetrics,key=lambda k:vmetrics[k]["brier"])
    test_metrics={k:metric(test.target[tmask],p[tmask]) for k,p in pt.items()}
    all_metrics={k:metric(test.target,p) for k,p in pt.items()}
    return {"status":"research_only","simulation":True,"target":"BTC-USD direction from completed candle to close 900 seconds later",
            "generated_at":datetime.now(timezone.utc).isoformat(),"raw_candles":len(ordered),
            "first_candle":int(ordered[0]["time"]),"last_candle":int(ordered[-1]["time"]),
            "train":len(train),"calibration":len(cal),"selection":int(vmask.sum()),"test":int(tmask.sum()),
            "test_rolling":len(test),"selected_on_validation":selected,
            "validation_metrics":vmetrics,"test_metrics":test_metrics,"rolling_test_metrics":all_metrics,
            "test_beats_neutral":test_metrics[selected]["brier"]<.25,
            "test_beats_current":test_metrics[selected]["brier"]<test_metrics["Current_ensemble"]["brier"],
            "production_model_unchanged":True,
            "caution":"Retrospective, not independent prospective performance. Even nonoverlapping windows may be serially correlated."}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache",required=True);p.add_argument("--report",required=True)
    args=p.parse_args()
    rows=[]
    for line in Path(args.cache).read_text().splitlines():
        try:rows.append(json.loads(line))
        except ValueError:continue
    report=evaluate(rows)
    Path(args.report).write_text(json.dumps(report,indent=2,allow_nan=False))
    print(report["raw_candles"],report["test"],report["selected_on_validation"])
if __name__=="__main__":main()
