"""Offline LSTM, Transformer and DeepLOB-inspired comparisons using real depth.
Never execute on the dashboard server. No live model promotion.
"""
import argparse
import json
import math
from pathlib import Path
from datetime import datetime, timezone
import numpy as np
import pandas as pd

from backend.btcmarket.research_model import split_contracts, metrics, net_cost_test

LEVELS=10
STEPS=12

def encode_levels(yes_asks, no_asks):
    """10 levels of each side, price and log(size); missing levels are rejected."""
    def side(raw):
        if len(raw)<LEVELS:
            return None
        levels=np.array(raw[:LEVELS],dtype="float64")
        if levels.shape!=(LEVELS,2) or not np.isfinite(levels).all() or not ((levels[:,0]>0)&(levels[:,0]<1)&(levels[:,1]>0)).all():
            return None
        levels[:,1]=np.log1p(levels[:,1])
        return levels.reshape(-1)
    a,b=side(yes_asks),side(no_asks)
    return np.concatenate((a,b)).astype(np.float32) if a is not None and b is not None else None

def make_sequence(snapshots,cut):
    """Exactly 12 five-second samples ending at the decision; only causal data."""
    snapshots=sorted(((t,x) for t,x in snapshots if t<=cut),key=lambda pair:pair[0])
    out=[]
    for t in range(int(cut)-55,int(cut)+1,5):
        eligible=[(ts,x) for ts,x in snapshots if t-5<ts<=t]
        if not eligible:
            return None
        x=eligible[-1][1]
        if x is None:
            return None
        out.append(x)
    return np.stack(out)

def read_sequences(rows):
    from sqlalchemy import select
    from backend.models.database import SessionLocal,KxBtcOrderbookSnapshot as Book
    result, tensors=[],[]
    with SessionLocal() as db:
        for row in rows.to_dict("records"):
            cut=row["timestamp"]
            dt=lambda t:datetime.fromtimestamp(t,timezone.utc).replace(tzinfo=None)
            snapshots=db.execute(select(Book).where(Book.ticker==row["ticker"],Book.timestamp>dt(cut-60),
                Book.timestamp<=dt(cut)).order_by(Book.timestamp)).scalars()
            encoded=[]
            for s in snapshots:
                try:
                    x=encode_levels(json.loads(s.yes_asks_json),json.loads(s.no_asks_json))
                    encoded.append((s.timestamp.replace(tzinfo=timezone.utc).timestamp(),x))
                except (TypeError,ValueError):
                    continue
            seq=make_sequence(encoded,cut)
            if seq is not None:
                result.append(row);tensors.append(seq)
    return pd.DataFrame(result),np.stack(tensors) if tensors else np.empty((0,STEPS,LEVELS*4))

def candidates(torch, steps=STEPS, width=40, depth=True):
    nn=torch.nn
    class LSTM(nn.Module):
        def __init__(self):
            super().__init__();self.lstm=nn.LSTM(width,32,batch_first=True);self.head=nn.Linear(32,1)
        def forward(self,x):
            return self.head(self.lstm(x)[0][:,-1]).squeeze(-1)
    class Transformer(nn.Module):
        def __init__(self):
            super().__init__();self.project=nn.Linear(width,32);self.pos=nn.Parameter(torch.zeros(1,steps,32))
            self.encoder=nn.TransformerEncoder(nn.TransformerEncoderLayer(32,4,64,batch_first=True),2);self.head=nn.Linear(32,1)
        def forward(self,x):
            return self.head(self.encoder(self.project(x)+self.pos)[:,-1]).squeeze(-1)
    class DeepLOBInspired(nn.Module):
        # Convolutions across adjacent price/size levels; temporal LSTM.
        # Adapted to the binary contract's complementary depth, not an exact DeepLOB reproduction.
        def __init__(self):
            super().__init__();self.conv=nn.Sequential(nn.Conv1d(1,8,2,stride=2),nn.ReLU(),nn.Conv1d(8,16,5),nn.ReLU(),nn.AdaptiveAvgPool1d(4))
            self.lstm=nn.LSTM(64,32,batch_first=True);self.head=nn.Linear(32,1)
        def forward(self,x):
            b,t,f=x.shape;y=self.conv(x.reshape(b*t,1,f)).reshape(b,t,64)
            return self.head(self.lstm(y)[0][:,-1]).squeeze(-1)
    result={"LSTM":LSTM,"Transformer":Transformer}
    if depth:
        result["DeepLOB_inspired"]=DeepLOBInspired
    return result

def evaluate_sequences(rows,x,depth=True):
    if len(rows)<300 or rows.ticker.nunique()<300:
        return {"status":"insufficient_observed_depth" if depth else "insufficient_candle_sequences","contracts":int(rows.ticker.nunique()) if "ticker" in rows else 0}
    import torch
    torch.set_num_threads(1)
    split=split_contracts(rows); report={}
    for minute in sorted(rows.minute.unique()):
        ids=[np.flatnonzero((rows.minute==minute)&rows.ticker.isin(t)) for t in split]
        if min(map(len,ids))<30 or len(ids[0])<100:
            continue
        tr,va,te=ids
        # Normalization learned from training only.
        mean=x[tr].mean(axis=(0,1));std=np.maximum(x[tr].std(axis=(0,1)),1e-5)
        xx=torch.tensor((x-mean)/std,dtype=torch.float32)
        yy=torch.tensor(rows.target.to_numpy(),dtype=torch.float32)
        pval={"MarketReference":rows.iloc[va].midpoint.to_numpy()}
        ptest={"MarketReference":rows.iloc[te].midpoint.to_numpy()}
        for name, cls in candidates(torch,steps=x.shape[1],width=x.shape[2],depth=depth).items():
            torch.manual_seed(42);model=cls();optimizer=torch.optim.Adam(model.parameters(),lr=.001)
            for epoch in range(12):
                model.train()
                for batch in torch.tensor(tr)[torch.randperm(len(tr))].split(64):
                    optimizer.zero_grad();loss=torch.nn.functional.binary_cross_entropy_with_logits(model(xx[batch]),yy[batch]);loss.backward();optimizer.step()
            model.eval()
            with torch.no_grad():
                pval[name]=torch.sigmoid(model(xx[va])).numpy()
                ptest[name]=torch.sigmoid(model(xx[te])).numpy()
        vm={k:metrics(rows.iloc[va].target,p) for k,p in pval.items()}
        tm={k:{**metrics(rows.iloc[te].target,p),"cost_stress":net_cost_test(rows.iloc[te],p,.02)} for k,p in ptest.items()}
        report[str(minute)]={"validation":vm,"test":tm,"selected_on_validation":min(vm,key=lambda k:vm[k]["brier"])}
    return {"status":"research_only","contracts":int(rows.ticker.nunique()),"minutes":report,"simulation":True,"input":"observed_depth" if depth else "closed_candle_checkpoints","deepLOB_requires_depth":not depth}

def candle_sequences(rows, minute):
    """Real archived 1/5/10-minute checkpoints; no later checkpoint enters any sequence."""
    from backend.btcmarket.research_dataset import FEATURES,MINUTES
    required=[m for m in MINUTES if m<=minute]
    result=[]; tensors=[]
    for _, group in rows.groupby("ticker"):
        sample=group[group.minute.isin(required)].sort_values("minute")
        if list(sample.minute)!=required:
            continue
        arr=sample[list(FEATURES)].to_numpy(dtype=np.float32)
        if not np.isfinite(arr).all():continue
        result.append(sample.iloc[-1].to_dict());tensors.append(arr)
    return pd.DataFrame(result),np.stack(tensors) if tensors else np.empty((0,len(required),len(FEATURES)))

def evaluate_candles(rows):
    result={}
    for minute in (5,10):
        sample,x=candle_sequences(rows,minute)
        report=evaluate_sequences(sample,x,depth=False)
        result[str(minute)]=report
    return {"status":"research_only","source":"Kalshi historical completed candle checkpoints, not depth",
            "contracts":int(rows.ticker.nunique()),"reports":result,"simulation":True,
            "note":"Sparse true 1/5/10 minute sequences; no claimed intrasecond predictive performance. DeepLOB requires separate historical depth."}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--cache",required=True);p.add_argument("--report",required=True);p.add_argument("--candle-checkpoints",action="store_true",help="LSTM and Transformer on real 1/5/10-minute sequences; excludes DeepLOB")
    args=p.parse_args()
    entries=[json.loads(line) for line in Path(args.cache).read_text().splitlines()]
    rows=pd.DataFrame([r for e in entries for r in e["rows"]]).drop_duplicates(["ticker","minute"])
    if args.candle_checkpoints:
        result=evaluate_candles(rows)
    else:
        rows,x=read_sequences(rows)
        result=evaluate_sequences(rows,x)
    Path(args.report).write_text(json.dumps(result,indent=2,allow_nan=False))
    print(result["status"])
if __name__=="__main__":main()
