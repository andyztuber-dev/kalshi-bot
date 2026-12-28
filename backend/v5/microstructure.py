"""Additive, Coinbase-only 15-minute challenger. No order or selector interfaces."""
import json
import math
import time
from dataclasses import dataclass

from . import STEP

VERSION = "microstructure-v1"
DAY = 86400
MIN_SAMPLES = 240
PRICE_KEYS = ("v5", "cat", "tree_cat", "tree_light", "momentum", "regime")
V6_FEATURES = ("return_1", "return_3", "return_5", "return_15", "return_30",
               "volatility", "regime", "flow_60", "flow_300", "flow_900",
               "cvd_60", "cvd_300", "cvd_900", "microprice_bps", "spread_bps",
               "depth_imbalance", "mlofi_1", "mlofi_2", "mlofi_3", "absorption_proxy")
FLOW_KEYS = ("volume", "trades", "imbalance", "cvd")
COMPARATORS = ("v5","cat","mix","depth","hybrid","blend","xgb","pressure","three","four","five",
               "adaptive","hybrid_adaptive","tcn","lstm","flow","v6","transformer","transformer_bal",
               "v6_bal","regime_candidate","backup","original","weighted","historical","v7","v7_test")
FEATURE_NAMES = (tuple("price_" + k for k in PRICE_KEYS)
                 + ("trial_xgb", "trial_pressure", "trial_imbalance", "hybrid")
                 + tuple("v6_" + k for k in V6_FEATURES)
                 + tuple("flow_" + k for k in FLOW_KEYS)
                 + ("flow_present", "book_present", "minute_features_present"))

def finite(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)

def valid_prob(x):
    return finite(x) and 0 <= x <= 1

def opening(t, made, cutoff):
    return finite(made) and t <= made < t + 60 and made <= cutoff

def init(db):
    # All existing calls and selectors remain read-only to this engine.
    with db:
        db.executescript("""CREATE TABLE IF NOT EXISTS microstructure_calls(
            t INTEGER PRIMARY KEY CHECK(t%900=0),
            made REAL NOT NULL CHECK(made>=t AND made<t+60),
            reference REAL NOT NULL CHECK(reference>0),
            score REAL NOT NULL CHECK(score>=0 AND score<=1),
            data TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS microstructure_fit(
            id INTEGER PRIMARY KEY CHECK(id=1),
            report TEXT NOT NULL);""")

def raw_rows(db, start, end):
    return db.execute("""SELECT c.t,c.made,c.data,c.final,c.checked,
        v.made vm,v.reference vr,v.data vd,v.final vf,v.checked vc,
        a.made am,a.data ad,p.made pm,p.xgb,p.pressure,p.imbalance
        FROM calls c LEFT JOIN v6_calls v USING(t)
        LEFT JOIN adaptive_calls a USING(t)
        LEFT JOIN trial_calls p USING(t)
        WHERE c.t>=? AND c.t<? ORDER BY c.t""", (start,end)).fetchall()

def features(row, cutoff):
    """All inputs must come from the same frozen opening, never a later snapshot."""
    t = row["t"]
    if not opening(t, row["made"], cutoff):
        return None
    c = json.loads(row["data"])
    reference = c.get("reference")
    if not finite(reference) or reference <= 0 or not valid_prob(c.get("v5")):
        return None
    values = { "price_"+k:c.get(k) for k in PRICE_KEYS }
    if opening(t,row["pm"],cutoff):
        values.update(trial_xgb=row["xgb"],trial_pressure=row["pressure"],
                      trial_imbalance=row["imbalance"])
    v = {}
    if opening(t,row["vm"],cutoff) and row["vr"] == reference and row["vd"]:
        v = json.loads(row["vd"]).get("features",{})
        values.update({"v6_"+k:v.get(k) for k in V6_FEATURES})
    flow = {}
    if opening(t,row["am"],cutoff) and row["ad"]:
        a = json.loads(row["ad"])
        values["hybrid"] = a.get("raw",{}).get("hybrid")
        flow = a.get("flow") or {}
        values.update({"flow_"+k:flow.get(k) for k in FLOW_KEYS})
    real_flow = any(finite(v.get("flow_"+str(s))) for s in (60,300,900)) or (
        finite(flow.get("imbalance")) and finite(flow.get("volume")) and flow["volume"]>0)
    values.update(flow_present=int(real_flow),book_present=int(finite(v.get("mlofi_1"))),
                  minute_features_present=int(finite(v.get("volatility"))))
    # Missing data stays missing; the estimators learn explicit missingness indicators.
    x = [float(values[k]) if finite(values.get(k)) or isinstance(values.get(k), bool) else None
         for k in FEATURE_NAMES]
    return {"t":t,"reference":float(reference),"x":x,"base":float(c["v5"]),
            "flow":bool(real_flow),"book":bool(values["book_present"]),
            "volatility":v.get("volatility") if finite(v.get("volatility")) else None,
            "regime":v.get("regime") if finite(v.get("regime")) else c.get("regime")}

def actual(row, now, fixes):
    """Use the existing exact-close journal; refuse unresolved conflicting closes."""
    t = row["t"]
    if not (finite(row["final"]) and row["final"]>0 and finite(row["checked"])
            and t+STEP<=row["checked"]<=now):
        return None
    if (finite(row["vf"]) and finite(row["vc"]) and t+STEP<=row["vc"]<=now
            and row["vf"]!=row["final"] and t not in fixes):
        return None
    return fixes.get(t,row["final"])

def training_rows(db, cutoff):
    from .quality import verified
    start = cutoff-30*DAY
    fixes = verified(db,start,cutoff,cutoff)
    from .history_panel import windows
    old=windows(db,start//STEP*STEP,cutoff,cutoff,True,include_reference=True)
    revisions = dict(db.execute("SELECT t,checked FROM close_review WHERE t>=? AND checked<=?",(start,cutoff))) if fixes else {}
    out = []
    for row in raw_rows(db,start,cutoff-STEP+1):
        t = row["t"]
        f = features(row,min(t+59.999,cutoff))
        final = actual(row,cutoff,fixes)
        if f is None or final is None:
            continue
        y=int(final>f["reference"])
        comparisons={k:s["probability"] for k,s in old.get(t,{}).items()
                     if s["actual"]==y and s["reference"]==f["reference"]}
        out.append(dict(f,y=y,checked=max(row["checked"],revisions.get(t,0)),comparisons=comparisons))
    return out

def metric(y,p):
    import numpy as np
    y,p=np.asarray(y),np.asarray(p,dtype=float)
    if not len(y):
        return {"n":0,"hits":0,"accuracy":None,"brier":None}
    hits=int(((p>=.5)==y).sum())
    return {"n":len(y),"hits":hits,"accuracy":hits/len(y),"brier":float(((p-y)**2).mean())}

def paired_metrics(part, probabilities):
    out={}
    for k in COMPARATORS:
        ids=[i for i,r in enumerate(part) if valid_prob(r.get("comparisons",{}).get(k))]
        y=[part[i]["y"] for i in ids]
        a=metric(y,[probabilities[i] for i in ids]);b=metric(y,[part[i]["comparisons"][k] for i in ids])
        out[k]={"n":a["n"],"challenger_hits":a["hits"],"motor_hits":b["hits"],
                "challenger_brier":a["brier"],"motor_brier":b["brier"]}
    return out

def partitions(rows):
    """Chronological 60/20/20; purge labels unavailable at the next split."""
    rows=sorted(rows,key=lambda r:r["t"])
    if len(rows)<MIN_SAMPLES or len({r["t"] for r in rows})!=len(rows):
        raise ValueError("insufficient unique settled openings")
    a,b=int(len(rows)*.6),int(len(rows)*.8)
    train=[r for r in rows[:a] if r["checked"]<=rows[a]["t"] and r["t"]+STEP<=rows[a]["t"]]
    val=[r for r in rows[a:b] if r["checked"]<=rows[b]["t"] and r["t"]+STEP<=rows[b]["t"]]
    test=rows[b:]
    if min(len(train),len(val),len(test))<30 or any(len({r["y"] for r in part})!=2 for part in (train,val,test)):
        raise ValueError("insufficient chronological coverage")
    return train,val,test

def matrix(rows):
    import numpy as np
    return np.array([[np.nan if v is None else v for v in r["x"]] for r in rows],dtype=float)

@dataclass
class Fitted:
    asof:int
    cat:object
    logistic:object
    weight:float
    report:dict

    def predict(self,row):
        a=matrix([row])
        pc=float(self.cat.predict_proba(a)[0,1])
        pl=float(self.logistic.predict_proba(a)[0,1])
        return self.weight*pc+(1-self.weight)*pl,pc,pl

def fit(rows,cutoff):
    import numpy as np
    from catboost import CatBoostClassifier
    from sklearn.impute import SimpleImputer
    from sklearn.preprocessing import StandardScaler
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    train,val,test=partitions(rows)
    x,y=matrix(train),[r["y"] for r in train]
    # Fixed, conservative hyperparameters; validation only determines blend.
    cat=CatBoostClassifier(iterations=100,depth=3,learning_rate=.035,
                           l2_leaf_reg=15,thread_count=1,verbose=False,
                           random_seed=23,allow_writing_files=False)
    log=make_pipeline(SimpleImputer(strategy="median",add_indicator=True,keep_empty_features=True),
                      StandardScaler(),LogisticRegression(C=.03,max_iter=1000))
    cat.fit(x,y);log.fit(x,y)
    def components(part):
        xx=matrix(part)
        return cat.predict_proba(xx)[:,1],log.predict_proba(xx)[:,1],np.asarray([r["y"] for r in part])
    pc,pl,yv=components(val)
    # Select the blend on validation, never test or current outcomes.
    weights=(.25,.5,.75)
    weight=min(weights,key=lambda w: (float(np.mean((w*pc+(1-w)*pl-yv)**2)),abs(w-.5)))
    def report(part):
        pc,pl,y=components(part)
        combined=weight*pc+(1-weight)*pl
        return {"challenger":metric(y,combined),
                "pairs":paired_metrics(part,combined),
                "catboost":metric(y,pc),"logistic":metric(y,pl),
                "v5_same_openings":metric(y,[r["base"] for r in part]),
                "flow_available":sum(r["flow"] for r in part),
                "book_available":sum(r["book"] for r in part),
                "first":part[0]["t"],"last":part[-1]["t"]}
    evidence={"status":"ready","version":VERSION,"asof":cutoff,"n":len(rows),
              "train_n":len(train),"train_flow":sum(r["flow"] for r in train),
              "train_book":sum(r["book"] for r in train),
              "validation":report(val),"test":report(test),
              "catboost_weight":weight,"logistic_weight":1-weight,
              "note":"Retrospective chronological test; not a prospective result or trading return."}
    return Fitted(cutoff,cat,log,weight,evidence)

def fit_report(db,report):
    with db:
        db.execute("INSERT INTO microstructure_fit VALUES(1,?) ON CONFLICT(id) DO UPDATE SET report=excluded.report",
                   (json.dumps(report,allow_nan=False),))

def save(db,t,made,fitted,row,score,pc,pl):
    if not opening(t,made,made) or row["t"]!=t or not fitted.asof<=t<=fitted.asof+2*DAY:
        return False
    if not all(valid_prob(p) for p in (score,pc,pl)):
        return False
    source=db.execute("SELECT made,data,final FROM calls WHERE t=?",(t,)).fetchone()
    if (not source or not opening(t,source["made"],made) or source["final"] is not None
            or json.loads(source["data"]).get("reference")!=row["reference"]):
        return False
    with db:
        r=db.execute("INSERT OR IGNORE INTO microstructure_calls VALUES(?,?,?,?,?)",
                     (t,made,row["reference"],score,json.dumps({"version":VERSION,"asof":fitted.asof,
                      "catboost":pc,"logistic":pl,"flow":row["flow"],"book":row["book"],
                      "regime":row["regime"],"volatility":row["volatility"]},allow_nan=False)))
        return r.rowcount==1

class Experiment:
    def __init__(self, db):
        self.db=db
        self.model=None
        self.attempted=0
        init(db)

    async def train(self):
        import asyncio
        now=time.time()
        # Never compete with the fixed-open workers around the issue deadline.
        if not 90<=now%STEP<=650:
            return 30
        if self.model and now-self.model.asof<DAY:
            return 600
        if now-self.attempted<1800:
            return 120
        self.attempted=now
        cutoff=int(now//STEP)*STEP
        rows=training_rows(self.db,cutoff)
        if len(rows)<MIN_SAMPLES:
            fit_report(self.db,{"status":"collecting","version":VERSION,"n":len(rows),"minimum":MIN_SAMPLES})
            return 900
        try:
            fitted=await asyncio.to_thread(fit,rows,cutoff)
        except ValueError as exc:
            fit_report(self.db,{"status":"collecting","version":VERSION,"n":len(rows),"minimum":MIN_SAMPLES,
                               "reason":str(exc)})
            return 900
        self.model=fitted
        fit_report(self.db,fitted.report)
        return 600

    async def open(self):
        import asyncio
        now=time.time()
        t=int(now//STEP)*STEP
        model=self.model
        if not model or not model.asof<=t<=model.asof+2*DAY or now>=t+60:
            return 5
        if self.db.execute("SELECT 1 FROM microstructure_calls WHERE t=?",(t,)).fetchone():
            return 5
        # Wait briefly for already-frozen microstructure inputs; never wait beyond opening minute.
        if now<t+25:
            return 2
        rows=raw_rows(self.db,t,t+STEP)
        if not rows:
            return 2
        f=features(rows[0],now)
        if f is None or (now<t+48 and not (f["flow"] and f["volatility"] is not None)):
            return 2
        p,pc,pl=await asyncio.to_thread(model.predict,f)
        save(self.db,t,time.time(),model,f,p,pc,pl)
        return 5

def report(db,now):
    from .history_panel import windows
    from .quality import verified
    end=int(now//STEP)*STEP+STEP
    start=end-30*DAY
    fitrow=db.execute("SELECT report FROM microstructure_fit WHERE id=1").fetchone()
    fitted=json.loads(fitrow[0]) if fitrow else {"status":"starting","version":VERSION}
    predictions=db.execute("SELECT * FROM microstructure_calls WHERE t>=? AND t<? ORDER BY t DESC",(start,end)).fetchall()
    if predictions:
        start=min(r["t"] for r in predictions)
    old=windows(db,start,end,now,True,include_reference=True) if predictions else {}
    fixes=verified(db,start,end,now)
    sources={r["t"]:r for r in raw_rows(db,start,end)} if predictions else {}
    y=[];p=[];components={"catboost":[],"logistic":[]};pairs={};recent=[];live=None
    for r in predictions:
        t=r["t"];d=json.loads(r["data"]);source=sources.get(t)
        final=actual(source,now,fixes) if source else None
        truth=int(final>r["reference"]) if final is not None else None
        if truth is not None:
            y.append(truth);p.append(r["score"])
            for k in components:components[k].append(d[k])
            for name,s in old.get(t,{}).items():
                if s.get("actual")!=truth or s.get("reference")!=r["reference"]:
                    continue
                pair=pairs.setdefault(name,{"n":0,"challenger_hits":0,"motor_hits":0,
                                            "challenger_brier":0.0,"motor_brier":0.0})
                pair["n"]+=1
                pair["challenger_hits"]+=int((r["score"]>=.5)==truth)
                pair["motor_hits"]+=int(s["signal"]==truth)
                pair["challenger_brier"]+=(r["score"]-truth)**2
                pair["motor_brier"]+=(s["probability"]-truth)**2
        item={"start":t,"end":t+STEP,"made":r["made"],"reference":r["reference"],
              "score":r["score"],"actual":truth,"flow":d["flow"],"book":d["book"],
              "regime":d.get("regime"),"volatility":d.get("volatility")}
        if len(recent)<24:recent.append(item)
        if t<=now<t+STEP and r["made"]<=now:live=item
    for pair in pairs.values():
        for k in ("challenger_brier","motor_brier"):pair[k]/=pair["n"]
    for k in COMPARATORS:
        pairs.setdefault(k,{"n":0,"challenger_hits":0,"motor_hits":0,"challenger_brier":None,"motor_brier":None})
    return {"status":"ok","version":VERSION,"simulation":True,"server_at":now,
            "fit":fitted,"live":live,"stats":metric(y,p),
            "components":{k:metric(y,v) for k,v in components.items()},
            "pairs":pairs,"history":recent,"recorded":len(predictions),
            "pending":sum(1 for r in predictions if r["t"]+STEP>now),
            "unconfirmed":len(predictions)-len(y)-sum(1 for r in predictions if r["t"]+STEP>now),
            "note":"Pairwise same Coinbase opening, reference and outcome; no Kalshi input. No promotion or order placement."}
