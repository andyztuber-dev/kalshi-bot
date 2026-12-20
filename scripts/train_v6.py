"""Train portable 15m attention price baseline from genuine Coinbase closes.
Chronological train/calibration/test; one-window embargo. No validation tuning."""
import csv,sys,json
from datetime import datetime,timezone
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler
from backend.v5.v6 import tokens,design,metrics,STEP

def main(path,out):
    prices={}; originals={}
    for row in csv.DictReader(open(path,encoding="utf-8-sig")):
        t=int(datetime.strptime(row["Inicio UTC"],"%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc).timestamp())
        ref=float(row["BTC-USD referencia"]); close=float(row["BTC-USD cierre"])
        prices[t]=ref;originals[t]=(close,float(row["Puntaje V5 (0 a 1, sin calibrar)"]),float(row["Puntaje Híbrido (0 a 1, sin calibrar)"]))
    data=[]
    for t,(close,v5,hybrid) in sorted(originals.items()):
        x=tokens(prices,t)
        if x is not None:data.append((t,design(x),int(close>prices[t]),v5,hybrid))
    n=len(data);s=int(n*.65); c=int(n*.8)
    train=data[:s-1];cal=data[s:c-1];test=data[c:]
    def xy(rs):return np.stack([r[1] for r in rs]),np.array([r[2] for r in rs])
    x,y=xy(train);sc=StandardScaler().fit(x)
    m=LogisticRegression(C=.02,max_iter=500).fit(sc.transform(x),y)
    xc,yc=xy(cal);z=m.decision_function(sc.transform(xc))
    calibrator=LogisticRegression(C=1).fit(z[:,None],yc)
    coef=m.coef_[0]*calibrator.coef_[0,0];intercept=float(m.intercept_[0]*calibrator.coef_[0,0]+calibrator.intercept_[0])
    xt,yt=xy(test);p=1/(1+np.exp(-(sc.transform(xt)@coef+intercept)))
    validation={"v6":metrics(yt,p),"v5":metrics(yt,[r[3] for r in test]),"hybrid":metrics(yt,[r[4] for r in test]),
        "neutral":metrics(yt,np.full(len(yt),.5)), "test_from":test[0][0],"test_to":test[-1][0]+STEP,
        "train_n":len(train),"calibration_n":len(cal)}
    seed=dict(asof=data[-1][0]+STEP,mean=sc.mean_.tolist(),scale=sc.scale_.tolist(),coef=coef.tolist(),
              intercept=intercept,validation=validation)
    open(out,"w").write(json.dumps(seed,allow_nan=False))
    print(json.dumps(validation))
if __name__=="__main__": main(*sys.argv[1:])
