"""Bounded XAU-only fitting process. Uses only observed gold references."""
import json
import sys
import traceback

import numpy as np
STEP=900
LENGTH=16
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


def network():
    from torch import nn
    import torch
    class Encoder(nn.Module):
        def __init__(self):
            super().__init__()
            self.embed=nn.Linear(4,8)
            self.q=nn.Linear(8,8);self.k=nn.Linear(8,8);self.v=nn.Linear(8,8)
            self.proj=nn.Linear(8,8)
            self.n1=nn.LayerNorm(8);self.n2=nn.LayerNorm(8)
            self.ff1=nn.Linear(8,16);self.ff2=nn.Linear(16,8)
            self.out=nn.Linear(8,1)
        def forward(self,x):
            z=self.embed(x)
            a=torch.softmax(self.q(z)@self.k(z).transpose(-1,-2)/8**.5,dim=-1)
            h=self.n1(z+self.proj(a@self.v(z)))
            h=self.n2(h+self.ff2(torch.relu(self.ff1(h))))
            return self.out(h[:,-1]).flatten()
    return Encoder()

def train(prices, t):
    from sklearn.linear_model import LogisticRegression
    rows = examples(prices, t)[-40000:]
    current = inputs(prices, t)
    if len(rows) < 64 or current is None:
        return {}
    y = np.array([int(r[2]) for r in rows])
    if len(set(y)) < 2:
        return {}
    seq = np.stack([r[1] for r in rows]+[current[0]])
    r = seq[:,:,1]
    stats = np.column_stack([f(r[:,-n:],axis=1) for n in (1,2,4,8,16)
                             for f in (np.mean,np.std,np.max,np.min)])
    # Attention over prior returns, using similarity to the latest move.
    weights = np.exp(-np.square(r-r[:,-1:]))
    design = np.column_stack([stats,(weights*r).sum(1)/weights.sum(1),r])
    result = {}
    def run(key, model, x, mask=None):
        fit = np.ones(len(y),dtype=bool) if mask is None else mask
        if fit.sum() >= 24 and len(set(y[fit])) == 2:
            model.fit(x[:-1][fit],y[fit])
            result[key] = float(model.predict_proba(x[-1:])[0,1])
    for key, balance in [('v6',None),('v6_bal','balanced')]:
        run(key, LogisticRegression(C=.08,class_weight=balance),design)
    high = r[:,-4:].std(1)>r.std(1)
    run('regime_candidate',LogisticRegression(C=.05),design,high[:-1]==high[-1])
    run('backup',LogisticRegression(C=.1),stats)
    for key,days in [('month',30),('year',365)]:
        if min(prices)<=t-days*86400:
            run(key,LogisticRegression(C=.1),stats,np.array([a>=t-days*86400 for a,_,_ in rows]))
    if 'year' in result and 'month' in result:
        result['mix']=(result['month']+result['year'])/2
    for key in ('month','year'):
        result.pop(key,None)
    for key in ('cat','xgb','v5'):
        try:
            if key=='cat':
                from catboost import CatBoostClassifier
                model=CatBoostClassifier(iterations=32,depth=3,verbose=False,thread_count=1,allow_writing_files=False)
            elif key=='xgb':
                from xgboost import XGBClassifier
                model=XGBClassifier(n_estimators=32,max_depth=3,n_jobs=1,learning_rate=.05)
            else:
                from lightgbm import LGBMClassifier
                model=LGBMClassifier(n_estimators=32,max_depth=3,num_leaves=7,n_jobs=1,verbosity=-1)
            run(key,model,stats)
        except Exception:
            traceback.print_exc()
    print(json.dumps(result,allow_nan=False),flush=True)
    if len(y)<128:
        return result
    import torch
    from torch import nn
    torch.set_num_threads(1)
    torch.manual_seed(43)
    seq=seq[-1025:]
    y=y[-1024:]
    if len(set(y))<2: return result
    z=torch.tensor(np.concatenate([seq,np.sign(seq[:,:,1:2])],axis=2),dtype=torch.float32)
    target=torch.tensor(y,dtype=torch.float32)
    class Last(nn.Module):
        def forward(self,x):
            return x[0][:,-1]
    for key in ('tcn','lstm','transformer','transformer_bal'):
        x=z
        if key=='tcn':
            x=z.transpose(1,2)
            net=nn.Sequential(nn.Conv1d(4,8,3),nn.ReLU(),nn.Conv1d(8,8,3,dilation=2),
                              nn.ReLU(),nn.AdaptiveAvgPool1d(1),nn.Flatten(),nn.Linear(8,1))
        elif key=='lstm':
            net=nn.Sequential(nn.LSTM(4,8,batch_first=True),Last(),nn.Linear(8,1))
        else:
            net=network()
        opt=torch.optim.AdamW(net.parameters(),lr=.007)
        weight=(1-target).sum()/target.sum() if key.endswith('_bal') else None
        for _ in range(6):
            for ids in torch.randperm(len(y)).split(128):
                opt.zero_grad()
                loss=nn.functional.binary_cross_entropy_with_logits(net(x[ids]).flatten(),target[ids],pos_weight=weight)
                loss.backward()
                opt.step()
        with torch.no_grad():
            result[key]=float(net(x[-1:]).sigmoid().item())
    return result

if __name__=='__main__':
    prices,t=json.load(sys.stdin)
    print(json.dumps(train(dict(prices),t),allow_nan=False))
