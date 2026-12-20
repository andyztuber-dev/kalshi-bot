"""Train on past 15m prices, calibration and final chronological test."""
import csv,sys,json
from datetime import datetime,timezone
import numpy as np
from backend.v5.v6 import tokens,metrics,STEP,score
from backend.v5.v6_transformer import fit,predict

def main(path,seed_path):
    prices={}; originals={}
    for row in csv.DictReader(open(path,encoding="utf-8-sig")):
        t=int(datetime.strptime(row["Inicio UTC"],"%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc).timestamp())
        prices[t]=float(row["BTC-USD referencia"])
        originals[t]=float(row["BTC-USD cierre"])
    rows=[]
    for t,close in sorted(originals.items()):
        x=tokens(prices,t)
        if x is not None:rows.append((t,x,int(close>prices[t])))
    n=len(rows);s=int(n*.65);c=int(n*.8)
    train,cal,test=rows[:s-1],rows[s:c-1],rows[c:]
    def xy(r):return np.stack([a[1] for a in r]),np.array([a[2] for a in r])
    model=fit(*xy(train),*xy(cal))
    seed=json.load(open(seed_path))
    # Choose the initial price model strictly on pre-test calibration windows.
    def compare(r):
        y=[a[2] for a in r];p=[predict(model,a[1]) for a in r];base=[score(seed,a[1]) for a in r]
        return {"transformer":metrics(y,p),"attention":metrics(y,base)}
    a=compare(cal);b=compare(test)
    # Price baseline selection, NOT promotion over existing engines.
    use=(a["transformer"]["brier"]<a["attention"]["brier"] and a["transformer"]["hits"]>=a["attention"]["hits"])
    seed.update(transformer=model,price_model="transformer" if use else "attention",
                transformer_validation={"calibration":a,"test":b,"selected":use})
    open(seed_path,"w").write(json.dumps(seed,allow_nan=False))
    print(json.dumps(seed["transformer_validation"]))
if __name__=="__main__":main(*sys.argv[1:])
