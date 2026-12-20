"""Causal 15-minute TCN/LSTM experiments. NumPy inference; Torch only for fitting."""
import json
import math
from pathlib import Path

import numpy as np

from . import STEP

LENGTH=16
SEED=Path(__file__).with_name("sequence_seed.json")


def inputs(prices,t):
    try:
        p=np.array([prices[t-i*STEP] for i in range(LENGTH,-1,-1)],dtype=float)
    except KeyError:
        return None
    if not np.isfinite(p).all() or np.min(p)<=0:
        return None
    r=np.diff(np.log(p))
    slow=max(float(np.std(r)),.00005)
    fast=max(float(np.std(r[-4:])),.00005)
    x=np.column_stack((np.clip(r/slow,-5,5),np.clip(r*1000,-5,5),
                       np.clip(np.abs(r)/slow,0,5)))
    context=dict(volatility=slow,vol_ratio=fast/slow,
                 regime="alta" if fast/slow>1.25 else "baja" if fast/slow<.75 else "normal",
                 trend="alcista" if r.sum()>slow else "bajista" if r.sum()<-slow else "lateral")
    return x,context


def examples(prices,cut):
    rows=[]
    for t in sorted(prices):
        if t+STEP>cut or t+STEP not in prices:
            continue
        v=inputs(prices,t)
        if v is not None:
            rows.append((t,v[0],float(prices[t+STEP]>prices[t])))
    return rows


def sigmoid(x):
    return 1/(1+np.exp(-np.clip(x,-30,30)))


def predict(weights,x):
    w={k:np.asarray(v,dtype=float) for k,v in weights["tcn"].items()}
    h=x.T
    for name,dilation in (("a",1),("b",2)):
        layer=w[name+".weight"]; bias=w[name+".bias"]
        out=np.zeros((len(bias),h.shape[1]))+bias[:,None]
        for i in range(3):
            shift=dilation*(2-i)
            if shift:
                out[:,shift:]+=layer[:,:,i]@h[:,:-shift]
            else:
                out+=layer[:,:,i]@h
        h=np.maximum(out,0)
    tcn=float(sigmoid((w["out.weight"]@h[:,-1]+w["out.bias"])[0]))
    w={k:np.asarray(v,dtype=float) for k,v in weights["lstm"].items()}
    h=np.zeros(8); c=h.copy()
    for v in x:
        gates=w["r.weight_ih_l0"]@v+w["r.weight_hh_l0"]@h+w["r.bias_ih_l0"]+w["r.bias_hh_l0"]
        i,f,g,o=np.split(gates,4)
        c=sigmoid(f)*c+sigmoid(i)*np.tanh(g)
        h=sigmoid(o)*np.tanh(c)
    lstm=float(sigmoid((w["out.weight"]@h+w["out.bias"])[0]))
    return dict(tcn=tcn,lstm=lstm)


def fit(prices,cut,epochs=5):
    import torch
    from torch import nn
    from torch.nn import functional as F
    torch.set_num_threads(1)
    rows=examples(prices,cut)
    if len(rows)<1200:
        raise ValueError("insufficient consecutive quarter-hour training data")
    times=np.array([r[0] for r in rows])
    x=torch.tensor(np.stack([r[1] for r in rows]),dtype=torch.float32)
    y=torch.tensor([r[2] for r in rows],dtype=torch.float32)
    split=int(len(rows)*.8)
    # Labels strictly known before the first validation interval starts.
    n=int(np.searchsorted(times,times[split]-STEP,side="left"))
    if y[:n].unique().numel()!=2:
        raise ValueError("single training class")
    class TCN(nn.Module):
        def __init__(self):
            super().__init__()
            self.a=nn.Conv1d(3,8,3)
            self.b=nn.Conv1d(8,8,3,dilation=2)
            self.out=nn.Linear(8,1)
        def forward(self,z):
            h=F.relu(self.a(F.pad(z.transpose(1,2),(2,0))))
            h=F.relu(self.b(F.pad(h,(4,0))))
            return self.out(h[:,:,-1]).flatten()
    class LSTM(nn.Module):
        def __init__(self):
            super().__init__()
            self.r=nn.LSTM(3,8,batch_first=True)
            self.out=nn.Linear(8,1)
        def forward(self,z):
            return self.out(self.r(z)[0][:,-1]).flatten()
    report={}; weights={}
    for name,cls in (("tcn",TCN),("lstm",LSTM)):
        torch.manual_seed(108)
        net=cls()
        opt=torch.optim.AdamW(net.parameters(),lr=.003,weight_decay=.03)
        loss=nn.BCEWithLogitsLoss()
        def learn(size):
            net.train()
            for _ in range(epochs):
                for batch in torch.randperm(size).split(128):
                    opt.zero_grad()
                    err=loss(net(x[batch]),y[batch])
                    err.backward()
                    opt.step()
        learn(n)
        net.eval()
        with torch.no_grad():
            p=torch.sigmoid(net(x[split:]))
            report[name]=dict(n=len(p),hits=int(((p>=.5)==y[split:]).sum()),
                              brier=float(((p-y[split:])**2).mean()),
                              neutral=float(((y[:n].mean()-y[split:])**2).mean()))
        # Leave the evaluated parameters frozen. Retrain in a later chronological run.
        weights[name]={k:v.detach().cpu().tolist() for k,v in net.state_dict().items()}
        if not math.isfinite(report[name]["brier"]):
            raise ValueError("invalid neural fit")
    # Verify exported NumPy inference against torch on the final held-out row.
    probe=predict(weights,x[-1].numpy())
    with torch.no_grad():
        assert abs(probe["lstm"]-float(torch.sigmoid(net(x[-1:]))[0]))<1e-5
    return dict(asof=cut,weights=weights,validation=report,samples=len(rows),trained_until=int(times[n-1])+STEP)


def seed():
    return json.loads(SEED.read_text())


def retain_unless_better(prior,candidate,prices):
    """Compare the previous frozen network on the new untouched validation block.
    The experimental candidate can replace a network only if both metrics improve.
    """
    rows=examples(prices,candidate["asof"])
    test=rows[int(.8*len(rows)):]
    if not test or max(prior["trained_until"],prior["asof"])>=test[0][0]:
        return prior
    expected=np.array([row[2] for row in test])
    results=[predict(prior["weights"],row[1]) for row in test]
    retained=False
    for name in ("tcn","lstm"):
        p=np.array([r[name] for r in results])
        old=dict(n=len(p),hits=int(((p>=.5)==expected).sum()),brier=float(((p-expected)**2).mean()))
        new=candidate["validation"][name]
        accepted=new["hits"]>old["hits"] and new["brier"]<old["brier"]
        if not accepted:
            candidate["weights"][name]=prior["weights"][name]
            candidate["validation"][name]={**old,"neutral":new["neutral"],"candidate":new,"replaced":False}
            retained=True
        else:
            new.update(previous=old,replaced=True)
    # A conservative common latest training timestamp protects both network versions.
    candidate["trained_until"]=max(prior["trained_until"],candidate["trained_until"])
    candidate["retained_any"]=retained
    return candidate
