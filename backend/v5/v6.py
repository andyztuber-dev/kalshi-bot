"""Coinbase V6: prospective fixed-window price attention and microstructure research.

Independent append-only journal. No broker, order or Kalshi inputs. An unvalidated
microstructure candidate cannot replace the price model. Missing inputs are explicit.
"""
import asyncio
import json
import math
import time
from collections import deque, Counter
from pathlib import Path

import numpy as np
from . import STEP, ROOT, journal, coinbase, v6_transformer
from backend.btcmarket import coinbase_windows as windows

SEED = Path(__file__).with_name("v6_seed.json")
MIN_TRAIN = 500
MIN_TEST = 150
LENGTH = 16

def sigmoid(x):
    return 1 / (1 + np.exp(-np.clip(x, -30, 30)))

def tokens(prices,t):
    try:
        p = np.array([prices[t-i*STEP] for i in range(LENGTH,-1,-1)],float)
    except KeyError:
        return None
    if not np.isfinite(p).all() or min(p)<=0:
        return None
    r=np.diff(np.log(p))
    vol=max(float(r.std()),.00005)
    return np.column_stack((np.clip(r/vol,-5,5),np.clip(r*1000,-5,5),
        np.clip(abs(r)/vol,0,5),np.linspace(-1,1,LENGTH)))

def design(x):
    # Multi-scale attention: content, recency, volatility, reversals. Fixed
    # attention kernels, learned readout; not a pretrained full Transformer.
    x=np.asarray(x,float)
    heads=np.stack([x[...,3]*k for k in (0,2,5)]+
        [x[...,2],-x[...,2],x[...,0],-x[...,0]],axis=-1)
    a=np.exp(heads-heads.max(axis=-2,keepdims=True))
    a/=a.sum(axis=-2,keepdims=True)
    pooled=np.einsum('...th,...tf->...hf',a,x[...,:3])
    return np.concatenate((pooled.reshape(*x.shape[:-2],-1),
        x[...,-4:,:3].reshape(*x.shape[:-2],-1)),axis=-1)

def score(model,x):
    return float(sigmoid((design(x)-np.asarray(model["mean"]))/np.asarray(model["scale"]) @
                         np.asarray(model["coef"])+model["intercept"]))

def regime_design(x):
    """Fixed, causal multi-scale returns and volatility interaction features."""
    r=np.asarray(x,float)[:,1]
    vol=max(float(r.std()),.05)
    returns=np.array([r[-n:].sum()/vol/np.sqrt(n) for n in (1,2,4,8,16)])
    regime=float(r[-4:].std()/vol)
    return np.r_[returns,regime,np.log1p(vol),returns*regime,
                 abs(returns[0]),np.sign(returns[0])*abs(returns[0])**.5]

def regime_score(model,x):
    features=regime_design(x)
    return float(sigmoid((features-np.asarray(model["mean"]))/np.asarray(model["scale"])
                         @np.asarray(model["coef"])+model["intercept"]))

def book_features(samples,t):
    rows=[(stamp,x) for stamp,recv,x in samples if t-150<=stamp<=recv<t]
    if len(rows)<12 or t-rows[-1][0]>12:
        return {}
    gaps=np.diff([stamp for stamp,_ in rows])
    if np.min(gaps)<=0 or np.max(gaps)>15:
        return {}
    x=np.stack([v for _,v in rows]).reshape(-1,10,4)
    a,va,b,vb=(x[:,:,i] for i in range(4))
    ofi=(np.where(b[1:]>=b[:-1],vb[1:],0)-np.where(b[1:]<=b[:-1],vb[:-1],0)
        -np.where(a[1:]<=a[:-1],va[1:],0)+np.where(a[1:]>=a[:-1],va[:-1],0))
    norm=(va+vb).mean(axis=0)*len(ofi)
    mid=(a[-1,0]+b[-1,0])/2
    micro=(a[-1,0]*vb[-1,0]+b[-1,0]*va[-1,0])/(vb[-1,0]+va[-1,0])
    return {**{f"mlofi_{i+1}":float(v) for i,v in enumerate(ofi.sum(axis=0)/norm)},
        "microprice_bps":float((micro/mid-1)*10000),
        "spread_bps":float((a[-1,0]-b[-1,0])/mid*10000),
        "depth_imbalance":float((vb[-1].sum()-va[-1].sum())/(vb[-1].sum()+va[-1].sum()))}

def flow_features(payload,t,reference,now):
    try:
        if journal.check_base(payload,t,reference) is None or payload["generated_at"]>now:
            return {}
        result={}
        for s in (60,300,900):
            row=payload["research_flow"][str(s)]
            if not row: continue
            cvd,vol=float(row["cvd"]),float(row["volume"])
            if vol>0 and abs(cvd)<=vol and math.isfinite(vol) and math.isfinite(cvd):
                result[f"cvd_{s}"]=cvd
                result[f"flow_{s}"]=cvd/vol
        return result
    except (KeyError,TypeError,ValueError):
        return {}

def minute_features(rows,t):
    good=windows.clean(rows,t-241*60,t,60)
    if windows.streak(good,t)<60:
        return {}
    p=np.array([r[4] for r in good],float)
    r=np.diff(np.log(p))
    f={f"return_{n}":float(np.log(p[-1]/p[-n-1])*10000) for n in (1,3,5,15,30)}
    f["volatility"]=float(r[-15:].std()*10000)
    f["regime"]=float(r[-15:].std()/max(r[-59:].std(),1e-6))
    return f

def init(db):
    db.executescript("""CREATE TABLE IF NOT EXISTS v6_calls(
        t INTEGER PRIMARY KEY CHECK(t%900=0),
        made REAL NOT NULL CHECK(made>=t AND made<t+60),
        reference REAL NOT NULL CHECK(reference>0), data TEXT NOT NULL,
        final REAL, checked REAL);
        CREATE TABLE IF NOT EXISTS v6_aux(
        t INTEGER NOT NULL REFERENCES v6_calls(t), horizon INTEGER NOT NULL,
        final REAL NOT NULL, checked REAL NOT NULL, PRIMARY KEY(t,horizon));""")

def save(db,t,made,reference,data):
    if not t<=made<t+60 or not math.isfinite(reference) or reference<=0:
        return False
    with db:
        r=db.execute("INSERT OR IGNORE INTO v6_calls(t,made,reference,data) VALUES(?,?,?,?)",
                     (t,made,reference,json.dumps(data,allow_nan=False)))
    return r.rowcount==1

def metrics(y,p):
    y,p=np.asarray(y),np.asarray(p)
    return dict(n=len(y),hits=int(((p>=.5)==y).sum()),brier=float(np.mean((p-y)**2)))

def fit_micro(rows,cutoff):
    # Expanding prospective cohort, chronological holdout, purge boundary, no
    # fabricated features. Missing feature indicators learn only from past rows.
    from sklearn.linear_model import LogisticRegression
    if len(rows)<MIN_TRAIN+MIN_TEST:
        return None
    split=max(MIN_TRAIN,int(len(rows)*.75))
    if len(rows)-split<MIN_TEST:
        return None
    start=rows[split][0]
    train=[r for r in rows[:split] if r[0]+STEP<start and r[1]<start]
    test=rows[split:]
    if len(train)<MIN_TRAIN-2:
        return None
    count=Counter(k for _,_,d,_ in train for k in d["features"])
    keys=sorted(k for k,n in count.items() if n>=100 and not k.startswith(("kraken_","binance_us_")))
    if not keys:return None
    def mat(rs):
        return np.array([[d["price_score"]]+[d["features"].get(k,np.nan) for k in keys] for _,_,d,_ in rs])
    x=mat(train); y=np.array([r[3] for r in train])
    if len(set(y))<2:return None
    mean=np.nanmedian(x,axis=0); scale=np.nanstd(x,axis=0); scale=np.maximum(scale,1e-6)
    def transform(a):
        missing=~np.isfinite(a)
        return np.concatenate((np.clip((np.where(missing,mean,a)-mean)/scale,-8,8),missing[:,1:]),axis=1)
    m=LogisticRegression(C=.02,max_iter=300).fit(transform(x),y)
    p=m.predict_proba(transform(mat(test)))[:,1]; yt=[r[3] for r in test]
    base=metrics(yt,[r[2]["price_score"] for r in test]); cand=metrics(yt,p)
    promoted=cand["hits"]>base["hits"] and cand["brier"]<min(base["brier"],.25)
    return dict(asof=cutoff,keys=keys,mean=mean.tolist(),scale=scale.tolist(),coef=m.coef_[0].tolist(),
                intercept=float(m.intercept_[0]),validation={"price":base,"candidate":cand,"passed":promoted})

def micro_score(model,base,f):
    if not model or not model["validation"]["passed"]:
        return base
    x=np.array([base]+[f.get(k,np.nan) for k in model["keys"]]); missing=~np.isfinite(x)
    mean=np.asarray(model["mean"]);scale=np.asarray(model["scale"])
    x=np.concatenate((np.clip((np.where(missing,mean,x)-mean)/scale,-8,8),missing[1:]))
    return float(sigmoid(x@model["coef"]+model["intercept"]))

def fit_joint(rows,cutoff):
    """Shared hidden layer learns 1/3/5/15-minute targets with complete real closes."""
    from sklearn.neural_network import MLPClassifier
    if len(rows)<MIN_TRAIN+MIN_TEST:return None
    split=max(MIN_TRAIN,int(len(rows)*.75))
    if len(rows)-split<MIN_TEST:return None
    first=rows[split][0]
    train=[r for r in rows[:split] if r[0]+STEP<first and r[1]<first]
    test=rows[split:]
    if len(train)<MIN_TRAIN-2:return None
    counts=Counter(k for _,_,d,_ in train for k in d["features"])
    keys=sorted(k for k,n in counts.items() if n>=100 and not k.startswith(("kraken_","binance_us_")))
    if not keys:return None
    def matrix(rs):
        return np.asarray([[d["price_score"]]+[d["features"].get(k,np.nan) for k in keys] for _,_,d,_ in rs])
    x=matrix(train);y=np.asarray([r[3] for r in train])
    if any(len(set(y[:,j]))<2 for j in range(4)):return None
    mean=np.nanmedian(x,axis=0);scale=np.maximum(np.nanstd(x,axis=0),1e-6)
    def transform(a):
        miss=~np.isfinite(a)
        return np.concatenate((np.clip((np.where(miss,mean,a)-mean)/scale,-8,8),miss[:,1:]),axis=1)
    model=MLPClassifier(hidden_layer_sizes=(12,),activation="tanh",alpha=1.,
        max_iter=200,random_state=42,learning_rate_init=.002).fit(transform(x),y)
    probs=model.predict_proba(transform(matrix(test)))
    truth=np.asarray([r[3] for r in test]);base=metrics(truth[:,3],[r[2]["price_score"] for r in test])
    outputs={str(h):metrics(truth[:,i],probs[:,i]) for i,h in enumerate((1,3,5,15))}
    passed=outputs["15"]["hits"]>base["hits"] and outputs["15"]["brier"]<min(base["brier"],.25)
    return dict(asof=cutoff,keys=keys,mean=mean.tolist(),scale=scale.tolist(),
        weights=[a.tolist() for a in model.coefs_],bias=[a.tolist() for a in model.intercepts_],
        validation=dict(price=base,heads=outputs,passed=passed))

def joint_predict(model,base,features):
    if not model:return None
    x=np.array([base]+[features.get(k,np.nan) for k in model["keys"]]);miss=~np.isfinite(x)
    mean=np.asarray(model["mean"]);scale=np.asarray(model["scale"])
    x=np.concatenate((np.clip((np.where(miss,mean,x)-mean)/scale,-8,8),miss[1:]))
    h=np.tanh(x@np.asarray(model["weights"][0])+model["bias"][0])
    p=sigmoid(h@np.asarray(model["weights"][1])+model["bias"][1])
    return {str(k):float(v) for k,v in zip((1,3,5,15),p)}

class Experiment:
    def __init__(self,db,source,books):
        self.db,self.source,self.books=db,source,books
        self.seed=json.loads(SEED.read_text())
        self.market={k:deque(maxlen=12) for k in ("kraken","binance_us")}
        self.model=None
        try:self.model=json.loads((ROOT/"v6_micro.json").read_text())
        except (OSError,ValueError):pass
        self.joint=None
        try:self.joint=json.loads((ROOT/"v6_joint.json").read_text())
        except (OSError,ValueError):pass
        self.next_train=0
        self.balanced=None

    async def collect(self):
        now=time.time(); until=STEP-now%STEP
        if until>150:return until-150
        # Separate client; does not use the existing engines' Coinbase slots.
        async def get(name,url,parse):
            try:
                import httpx
                async with httpx.AsyncClient(timeout=2.) as c:
                    r=await c.get(url);r.raise_for_status()
                    p=float(parse(r.json())); received=time.time()
                    if math.isfinite(p) and p>0:self.market[name].append((received,p))
            except Exception:pass
        await asyncio.gather(
            get("kraken","https://api.kraken.com/0/public/Ticker?pair=XBTUSD",
                lambda d:next(iter(d["result"].values()))["c"][0]),
            get("binance_us","https://api.binance.us/api/v3/ticker/price?symbol=BTCUSD",lambda d:d["price"]))
        return 15

    def cross(self,t,reference):
        f={}
        for k,samples in self.market.items():
            rows=[(ts,p) for ts,p in samples if t-150<=ts<t]
            if rows and t-rows[-1][0]<=25:
                f[k+"_basis_bps"]=float((rows[-1][1]/reference-1)*10000)
                if len(rows)>1:f[k+"_return_bps"]=float(np.log(rows[-1][1]/rows[0][1])*10000)
        return f

    async def open(self,cache):
        now=time.time();t=int(now//STEP)*STEP
        if now<t+2:return t+2-now
        if now>=t+58 or self.db.execute("SELECT 1 FROM v6_calls WHERE t=?",(t,)).fetchone():
            return max(1,t+STEP+2-now)
        if self.seed["asof"]>t:return 60
        main=self.db.execute("SELECT data FROM calls WHERE t=?",(t,)).fetchone()
        if now<t+25 and not main:
            return .25
        if cache and cache[0]==t:
            recent=cache[1]
        else:
            async with coinbase.client() as c:
                recent,_=await windows.minutes(c,t,241,count=300)
        recent=windows.clean(recent,t-300*60,t,60)
        if not recent or recent[-1][0]!=t-60:return 3
        ref=float(recent[-1][4])
        if main:
            ref=float(json.loads(main["data"])["reference"])
        prices={r[0]+60:r[4] for r in recent if (r[0]+60)%STEP==0}
        prices[t]=ref
        x=tokens(prices,t)
        if x is None:
            async with coinbase.client() as c:
                quarters=await windows.candles(c,t-17*STEP,t,STEP)
            prices.update({r[0]+STEP:r[4] for r in quarters if r[0]+STEP<t})
            prices[t]=ref
        x=tokens(prices,t)
        if x is None:return 3
        attention=score(self.seed,x)
        transformer=v6_transformer.predict(self.seed["transformer"],x) if self.seed.get("transformer") else None
        base=transformer if transformer is not None and self.seed.get("price_model")=="transformer" else attention
        f=minute_features(recent,t)
        if transformer is not None:f["transformer_score"]=transformer
        f.update(book_features(self.books,t));f.update(self.cross(t,ref))
        try:
            payload=await asyncio.wait_for(asyncio.to_thread(journal.read_base,self.source,t),timeout=3)
            if isinstance(payload,str):payload=json.loads(payload)
            f.update(flow_features(payload,t,ref,time.time()))
        except Exception:pass
        if "flow_60" in f and "return_1" in f:
            # Absorption proxy, not a measurement of undisplayed liquidity.
            f["absorption_proxy"]=f["flow_60"]/(1+abs(f["return_1"]))
        model=self.model if self.model and self.model["asof"]<=t else None
        p=micro_score(model,base,f)
        data=dict(score=p,price_score=base,attention_score=attention,transformer_score=transformer,features=f,
                  mode="micro" if model and model["validation"]["passed"] else "price_"+self.seed.get("price_model","attention"))
        if self.joint and self.joint["asof"]<=t:
            data["joint_scores"]=joint_predict(self.joint,base,f)
        # Research challenger only. Never changes the issued V6 prediction.
        challenger=self.seed.get("regime_candidate")
        if challenger and challenger["asof"]<=t:
            data["regime_score"]=regime_score(challenger,x)
        candidate=self.balanced
        if candidate and candidate["asof"]<=t:
            try:
                scores=dict(v6_bal=float(score(candidate["v6"],x)),
                            transformer_bal=v6_transformer.predict(candidate["transformer"],x))
                if all(math.isfinite(p) and 0<=p<=1 for p in scores.values()):
                    data.update(scores,balanced_asof=candidate["asof"])
            except (KeyError,ValueError,TypeError):
                self.balanced=None
        save(self.db,t,time.time(),ref,data)
        return 3

    async def settle(self):
        now=time.time()
        # First use exact existing Coinbase closes, without modifying their journal.
        with self.db:
            self.db.execute("""UPDATE v6_calls SET final=(SELECT final FROM calls WHERE calls.t=v6_calls.t),
                 checked=(SELECT checked FROM calls WHERE calls.t=v6_calls.t)
                 WHERE final IS NULL AND EXISTS(SELECT 1 FROM calls WHERE calls.t=v6_calls.t
                 AND calls.final IS NOT NULL AND calls.checked<=?)""",(now,))
        # Collect intermediate horizon outcomes from closed minute candles in one query.
        rows=self.db.execute("""SELECT t,reference FROM v6_calls WHERE t+60<=? AND
           (final IS NULL OR (SELECT count(*) FROM v6_aux WHERE v6_aux.t=v6_calls.t)<3)
           ORDER BY t DESC LIMIT 4""",(now-8,)).fetchall()
        for row in rows:
            t=row["t"];end=min(t+STEP,int((now-8)//60)*60)
            if end<=t:continue
            try:
                candles=await asyncio.wait_for(asyncio.to_thread(journal.read_candles,self.source,t,end),timeout=3)
                prices={r[0]+60:r[4] for r in windows.clean(candles,t,end,60)}
                if end==t+STEP and t+STEP not in prices and now%STEP>90:
                    async with coinbase.client() as c:
                        closed,_=await windows.minutes(c,end,15)
                    prices.update({r[0]+60:r[4] for r in closed if t<=r[0]<end})
                with self.db:
                    for h in (1,3,5):
                        if t+h*60 in prices:self.db.execute("INSERT OR IGNORE INTO v6_aux VALUES(?,?,?,?)",(t,h,prices[t+h*60],time.time()))
                    if t+STEP in prices and not self.db.execute("SELECT 1 FROM calls WHERE t=?",(t,)).fetchone():self.db.execute("UPDATE v6_calls SET final=?,checked=? WHERE t=? AND final IS NULL",(prices[t+STEP],time.time() ,t))
            except Exception:pass
        return 20

    async def train(self):
        now=time.time()
        if now<self.next_train:return 120
        if not 180<=now%STEP<=500:return 60
        rows=[(r["t"],r["checked"],json.loads(r["data"]),int(r["final"]>r["reference"]))
              for r in self.db.execute("SELECT * FROM v6_calls WHERE t+900<=? AND checked<=? AND final IS NOT NULL ORDER BY t",(now,now))]
        self.next_train=now+86400
        if len(rows)<MIN_TRAIN+MIN_TEST:return 300
        candidate=await asyncio.to_thread(fit_micro,rows,now)
        if candidate:
            temp=ROOT/"v6_micro.tmp";temp.write_text(json.dumps(candidate,allow_nan=False));temp.replace(ROOT/"v6_micro.json");self.model=candidate
        # Independent joint research model; no promotion of its 15m output until
        # future live evidence confirms the held-out improvement.
        aux=[]
        for r in self.db.execute("""SELECT c.*,a.final p1,b.final p3,d.final p5,
             max(c.checked,a.checked,b.checked,d.checked) AS known
             FROM v6_calls c JOIN v6_aux a ON a.t=c.t AND a.horizon=1
             JOIN v6_aux b ON b.t=c.t AND b.horizon=3
             JOIN v6_aux d ON d.t=c.t AND d.horizon=5
             WHERE c.t+900<=? AND c.checked<=? AND a.checked<=? AND b.checked<=? AND d.checked<=?
             ORDER BY c.t""",(now,now,now,now,now)):
            if r["final"] is not None:
                aux.append((r["t"],r["known"],json.loads(r["data"]),
                    [int(r[k]>r["reference"]) for k in ("p1","p3","p5","final")]))
        joint=await asyncio.to_thread(fit_joint,aux,now)
        if joint:
            temp=ROOT/"v6_joint.tmp";temp.write_text(json.dumps(joint,allow_nan=False));temp.replace(ROOT/"v6_joint.json");self.joint=joint
        return 300

    def summary(self,now):
        from .quality import verified
        fixes=verified(self.db,0,now,now)
        ys=[];ps=[];base=[];ty=[];tp=[];ry=[];rp=[];rb=[];v5=[];hybrid=[];pairs=[];recent=[];live=None;coverage={};aux={}
        for r in self.db.execute("""SELECT v.*,c.data AS old,c.base AS hybrid,c.final AS old_final,c.checked AS old_checked FROM v6_calls v
              LEFT JOIN calls c USING(t) WHERE v.made<=? ORDER BY v.t DESC""",(now,)):
            d=json.loads(r["data"]);t=r["t"]
            actual=int(fixes.get(r["t"],r["final"])>r["reference"]) if r["final"] is not None and r["checked"]<=now and t+STEP<=now else None
            for k in d["features"]:coverage[k]=coverage.get(k,0)+1
            if actual is not None:
                ys.append(actual);ps.append(d["score"]);base.append(d["price_score"])
                if d.get("transformer_score") is not None:ty.append(actual);tp.append(d["transformer_score"])
                if d.get("regime_score") is not None:
                    ry.append(actual);rp.append(d["regime_score"]);rb.append(d["score"])
                if r["old"]:
                    old=json.loads(r["old"])
                    if (old["reference"]==r["reference"] and r["hybrid"] is not None
                            and (r["old_final"]==r["final"] or (t in fixes and r["old_final"] is not None)) and r["old_checked"] is not None
                            and t+STEP<=r["old_checked"]<=now):
                        pairs.append((actual,d["score"]));v5.append(old["v5"]);hybrid.append(r["hybrid"])
            if len(recent)<20:
                item=dict(start=t,end=t+STEP,made=r["made"],reference=r["reference"],actual=actual,**d)
                recent.append(item)
                if t<=now<t+STEP:live=item
        stats=metrics(ys,ps) if ys else dict(n=0,hits=0,brier=None)
        comparison=None
        if pairs:
            y,p=zip(*pairs);comparison={"v6":metrics(y,p),"v5":metrics(y,v5),"hybrid":metrics(y,hybrid)}
        for row in self.db.execute("SELECT horizon,count(*) AS n FROM v6_aux GROUP BY horizon"):aux[str(row["horizon"])]=row["n"]
        return dict(live=live,latest=recent,stats=stats,comparison=comparison,coverage=coverage,
            auxiliary_labels=aux,seed_validation=self.seed["validation"],
            transformer_stats=metrics(ty,tp) if ty else dict(n=0,hits=0,brier=None),
            regime_research={"candidate":metrics(ry,rp),"v6":metrics(ry,rb)} if ry else {"candidate":{"n":0,"hits":0,"brier":None},"v6":{"n":0,"hits":0,"brier":None}},
            regime_validation=(self.seed.get("regime_candidate") or {}).get("validation"),
            transformer_validation=self.seed.get("transformer_validation"),micro_validation=self.model["validation"] if self.model else None,
            joint_validation=self.joint["validation"] if self.joint else None,
            min_micro=MIN_TRAIN+MIN_TEST,promotion="research_only")
