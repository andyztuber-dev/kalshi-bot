"""Additive prospective research journal. No broker or contract data."""
import json
import math


from . import STEP

KEYS=("v5","hybrid","xgb","pressure","depth","tcn","lstm","flow")
MIN_CAL=100
MIN_FLOW=100


def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS adaptive_calls(
        t INTEGER PRIMARY KEY REFERENCES calls(t), made REAL NOT NULL CHECK(made>=t AND made<t+60),
        data TEXT NOT NULL)""")


def valid(p):
    return isinstance(p,(int,float)) and math.isfinite(p) and 0<=p<=1


def band(p):
    return min(9,int(p*10))


def flow_bin(value):
    return min(4,int((value+1)*2.5))


def read_flow(payload):
    # Only the published hybrid's pre-boundary, trade-ID-checked Coinbase data.
    try:
        row=payload["research_flow"]["60"]
        imbalance=float(row["imbalance"])
        volume=float(row["volume"])
        count=int(row["trades"])
        if math.isfinite(float(row["cvd"])) and -1<=imbalance<=1 and math.isfinite(volume) and volume>0 and count>0:
            return dict(imbalance=imbalance,volume=volume,trades=count,cvd=float(row["cvd"]))
    except (KeyError,TypeError,ValueError,OverflowError):
        pass
    return None


def previous(db,t):
    # Only prices whose real publication/check was known before this opening.
    rows=[]
    for r in db.execute("""SELECT a.data,c.final,c.data AS original FROM adaptive_calls a
            JOIN calls c USING(t) WHERE c.t+900<=? AND c.checked<=? AND c.final IS NOT NULL
            AND c.t>=? ORDER BY c.t DESC LIMIT 3000""",(t,t,t-30*86400)):
        d=json.loads(r["data"])
        rows.append((d,int(r["final"]>json.loads(r["original"])["reference"])))
    return rows


def compose(raw,context,flow,history):
    """Weights shrink toward equal weights; calibration learns only settled forecasts."""
    raw={k:float(p) for k,p in raw.items() if k in KEYS and valid(p)}
    flow_rows=[(d["flow"]["imbalance"],y) for d,y in history if d.get("flow")]
    if flow and len(flow_rows)>=MIN_FLOW:
        bin_id=flow_bin(flow["imbalance"])
        selected=[y for v,y in flow_rows if flow_bin(v)==bin_id]
        if len(selected)>=15:
            raw["flow"]=(sum(selected)+20)/(len(selected)+40)
    if not raw:
        return None
    calibrated={}; weights={}
    for k,p in raw.items():
        past=[(d["raw"][k],y,d.get("context",{})) for d,y in history if k in d["raw"]]
        group=[(v,y) for v,y,c in past if c.get("regime")==context.get("regime")]
        subset=group if len(group)>=40 else [(v,y) for v,y,_ in past]
        loss=(sum((v-y)**2 for v,y in subset)+50*.25)/(len(subset)+50)
        weights[k]=math.exp(-8*(loss-.25))
        samples=[y for v,y,_ in past if band(v)==band(p)]
        # Conservative beta shrinkage around the raw score. No unsupported certainty.
        calibrated[k]=(sum(samples)+60*p)/(len(samples)+60) if len(past)>=MIN_CAL else p
    denom=sum(weights.values())
    weights={k:v/denom for k,v in weights.items()}
    consensus=sum(weights[k]*calibrated[k] for k in raw)
    pair={k:weights[k] for k in ("v5","hybrid") if k in weights}
    hybrid=sum(pair[k]*calibrated[k] for k in pair)/sum(pair.values()) if pair else consensus
    return dict(raw=raw,weights=weights,calibrated=calibrated,adaptive=consensus,
                hybrid_adaptive=hybrid,context=context,flow=flow,learning_n=len(history),
                flow_n=len(flow_rows))


def save(db,t,now,raw,context,flow,clock=None):
    if not t<=now<t+60:
        return False
    row=db.execute("SELECT made,data,final FROM calls WHERE t=?",(t,)).fetchone()
    if not row or row["made"]>now or row["final"] is not None:
        return False
    result=compose(raw,context,flow,previous(db,t))
    if not result:
        return False
    made=clock() if clock else now
    if not now<=made<t+60:
        return False
    with db:
        r=db.execute("INSERT OR IGNORE INTO adaptive_calls VALUES(?,?,?)",
                     (t,made,json.dumps(result,allow_nan=False)))
    return r.rowcount==1


def summarize(db,now):
    from .quality import verified
    fixes=verified(db,0,now,now)
    keys=("adaptive","hybrid_adaptive","tcn","lstm","flow")
    stats={k:dict(n=0,hits=0,v5_hits=0,brier=0.,v5_brier=0.) for k in keys}
    live=None; recent=[]; first=None; flow_count=0; pending=0; missing=0
    for row in db.execute("""SELECT a.*,c.final,c.data AS original,c.checked
             FROM adaptive_calls a JOIN calls c USING(t) WHERE a.made<=? ORDER BY a.t DESC""",(now,)):
        d=json.loads(row["data"])
        o=json.loads(row["original"])
        t=row["t"]; first=t
        flow_count+=int(bool(d.get("flow")))
        scores={k:d[k] for k in ("adaptive","hybrid_adaptive")}
        scores.update({k:d["raw"][k] for k in ("tcn","lstm","flow") if k in d["raw"]})
        actual=None if row["final"] is None or row["checked"] is None or row["checked"]>now else int(fixes.get(row["t"],row["final"])>o["reference"])
        if actual is not None:
            for k,p in scores.items():
                s=stats[k]; s["n"]+=1; s["hits"]+=int((p>=.5)==actual)
                s["v5_hits"]+=int((o["v5"]>=.5)==actual)
                s["brier"]+=(p-actual)**2; s["v5_brier"]+=(o["v5"]-actual)**2
        elif now<t+STEP+300:
            pending+=1
        else:
            missing+=1
        if len(recent)<20:
            item=dict(start=t,end=t+STEP,made=row["made"],reference=o["reference"],
                      scores=scores,components=d["raw"],weights=d["weights"],context=d["context"],flow=d["flow"],
                      learning_n=d["learning_n"],flow_n=d["flow_n"],actual=actual)
            recent.append(item)
            if t<=now<t+STEP and actual is None:
                live=item
    for s in stats.values():
        if s["n"]:
            s["brier"]/=s["n"]; s["v5_brier"]/=s["n"]
    return dict(stats=stats,live=live,latest=recent,first=first,flow_count=flow_count,
                pending=pending,missing=missing,promotion="research_only")
