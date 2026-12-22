"""Prospective updates of opening BTC scores at two fixed information cutoffs."""
import json
import math
import time
from statistics import NormalDist
from datetime import date
from . import STEP, paired_audit as audit, hour_selector, weighted_hour, historical_hour, v7
from .history_panel import local, midnight, DAY

NORMAL = NormalDist()
KEYS = dict(original="hour_selector",weighted="weighted_hour",historical="historical_hour",v7="v7")
def init(db):
    with db:
        db.execute("""CREATE TABLE IF NOT EXISTS delayed_calls(
            t INTEGER, delay INTEGER CHECK(delay IN (3,5)), made REAL, data TEXT,
            PRIMARY KEY(delay,t), CHECK(made>=t+delay*60 AND made<t+delay*60+45))""")
        db.execute("CREATE TABLE IF NOT EXISTS delayed_start(id INTEGER PRIMARY KEY, t INTEGER)")
        db.execute("INSERT OR IGNORE INTO delayed_start VALUES(1,?)",(int(time.time()//STEP)*STEP,))

def records(db,m,now,start=0,end=None):
    result=[]
    for r in db.execute("""SELECT d.*,c.final,c.checked,f.verified,f.checked fc,w.score initial
        FROM delayed_calls d LEFT JOIN calls c USING(t) LEFT JOIN close_review f USING(t)
        LEFT JOIN weighted_hour_calls w ON w.t=d.t AND w.made>=d.t AND w.made<d.t+60
        AND w.reference=json_extract(d.data,'$.ref')
        WHERE d.delay=? AND d.t>=? AND d.t<? AND d.made<=? ORDER BY d.t DESC""",
        (m,start,end or now,now)):
        t=r["t"]
        x=json.loads(r["data"])
        final=None
        if r["checked"] and t+STEP<=r["checked"]<=now:
            final=r["verified"] if r["fc"] and r["fc"]<=now else r["final"]
        x.update(t=t,made=r["made"],final=final,initial=r["initial"],
                 y=int(final>x["ref"]) if final else None)
        result.append(x)
    return result

def models(rows):
    out={}
    for r in rows:
        if r["y"] is None: continue
        t=r["t"]
        for k,p in r["scores"].items():
            a=out.setdefault(k,dict(n=0,hits=0,first=t,last=t,hours={}))
            a["first"]=min(a["first"],t)
            for obj in (a,a["hours"].setdefault(local(t).strftime("%H"),dict(n=0,hits=0))):
                obj["n"]+=1
                obj["hits"]+=int((p>=.5)==r["y"])
    return out

def choices(scores,rows,t,context):
    key=local(t).strftime("%H")
    common=[r for r in rows if "v5" in r["scores"] and "v6" in r["scores"]]
    votes=audit.hourly_votes(common)
    history=dict(hourly_votes=votes,latest=[dict(start=r["t"],scores=r["scores"],actual=r["y"]) for r in common[:20]])
    picks={}
    def add(k,name,ev,p=None):
        picks[k]=dict(model=name,score=scores[name] if p is None else p,evidence=ev)
    add("original",*hour_selector.select(scores,votes,key))
    add("weighted",*weighted_hour.select(scores,history,key))
    ranked=historical_hour.ranking(models(rows),key)
    for rank,(name,hits,n) in enumerate(ranked,1):
        if name in scores:
            add("historical",name,dict(rank=rank,hour_hits=hits,hour_n=n,leader=ranked[0][0]))
            break
    name,p,evidence=v7.select(scores,common,t,context)
    add("v7",name,evidence,p)
    ranks=evidence["ranks"]
    if ranks:
        ALT_WEIGHTS=v7.ALT_WEIGHTS
        def estimate(k):
            r=ranks[k]
            factors=list(r["factors"])
            for idx,n in [(0,r["hour_n"]),(1,r["similar_n"])]:
                factors[idx]=.5+(factors[idx]-.5)*n/(n+16)
            return sum(a*b for a,b in zip(ALT_WEIGHTS,factors))
        alt=max(ranks,key=lambda k:(estimate(k),ranks[k]["n"],k))
        trial=evidence["shadow"].get(alt,{})
        altp=trial["adjusted"] if trial.get("validated") else scores[alt]
        add("v7_test",alt,{},altp)
    return picks

def adjust(raw,bars,t,m,ref):
    # Condition a drift/diffusion approximation on the observed displacement.
    # Infer drift from each opening score, estimate per-minute scale on closed bars.
    end=t+60*m
    bars=[b for b in bars if b[0]<end][-61:]
    if len(bars)<61 or any(b[0]!=end-(61-i)*60 or b[4]<=0 or b[5]<=0 for i,b in enumerate(bars)):
        return {}
    returns=[math.log(y[4]/x[4]) for x,y in zip(bars,bars[1:])]
    sigma=math.sqrt(sum(v*v for v in returns)/60)
    if not sigma or ref<=0: return {}
    z=math.log(bars[-1][4]/ref)/(sigma*math.sqrt(15-m))
    def update(p):
        prior=NORMAL.inv_cdf(max(.001,min(.999,p)))
        return max(.001,min(.999,NORMAL.cdf(z+prior*math.sqrt((15-m)/15))))
    return {k:update(p) for k,p in raw.items() if audit.valid(p)}

async def tick(worker):
    db=worker.db
    if not getattr(worker,"delayed_ready",False):
        init(db)
        worker.delayed_ready=True
    now=time.time()
    t=int(now//STEP)*STEP
    for m in (3,5):
        cutoff=t+m*60
        if not cutoff+1<=now<cutoff+45: continue
        if db.execute("SELECT 1 FROM delayed_calls WHERE t=? AND delay=?",(t,m)).fetchone(): continue
        opening=hour_selector.opening_scores(db,t,cutoff)
        row=db.execute("""SELECT c.data,c.base,a.data ad,v.data vd,p.three,p.four,p.five,p.combined_at
            FROM calls c JOIN v6_calls v USING(t) LEFT JOIN adaptive_calls a ON a.t=c.t AND a.made<=?
            LEFT JOIN trial_calls p ON p.t=c.t AND p.made<=?
            WHERE c.t=? AND c.made<=? AND v.made<=?""",(cutoff,cutoff,t,cutoff,cutoff)).fetchone()
        if not opening or not row: return 3
        ref,raw=opening
        old=json.loads(row["data"])
        if old["reference"]!=ref: return 5
        a=json.loads(row["ad"] or "{}")
        v=json.loads(row["vd"])
        raw.update(cat=old.get("cat"),mix=old.get("mix"),flow=a.get("raw",{}).get("flow"),
                   transformer_bal=v.get("transformer_bal"),v6_bal=v.get("v6_bal"))
        if row["base"] is not None: raw["hybrid"]=row["base"]
        if row["combined_at"] and row["combined_at"]<=cutoff:
            raw.update({k:row[k] for k in ("three","four","five")})
        bars=await worker.observe(cutoff)
        scores=adjust(raw,bars,t,m,ref)
        if not scores: return 3
        ctx=a.get("context") or {}
        past=[r for r in records(db,m,time.time(),end=t) if r["y"] is not None]
        picks=choices(scores,past,t,ctx)
        leaders=None
        if not past or local(past[0]["t"]).date()!=local(t).date():
            leaders={}
            previous=models(records(db,m,midnight(local(t).date())))
            for h in range(24):
                key=f"{h:02}"
                ranked=historical_hour.ranking(previous,key)
                if ranked:
                    name,hits,n=ranked[0]
                    leaders[key]=dict(model=name,hits=hits,n=n)
        for pick in picks.values():
            pick["evidence"].pop("ranks",None)
        data=dict(leaders=leaders,scores=scores,picks=picks,ref=ref,observed=next(b[4] for b in bars if b[0]==cutoff-60),
                  context=ctx,flow=a.get("flow"),trend=ctx.get("trend"),regime=ctx.get("regime"))
        payload=json.dumps(data,allow_nan=False)
        made=time.time()
        if cutoff<=made<cutoff+45:
            with db:
                db.execute("INSERT OR IGNORE INTO delayed_calls VALUES(?,?,?,?)",(t,m,made,payload))
    return 1

def signals(r):
    out={k:dict(model=k,signal=int(p>=.5),actual=r["y"]) for k,p in r["scores"].items()}
    out.update({k:dict(model=p["model"],signal=int(p["score"]>=.5),actual=r["y"]) for k,p in r["picks"].items()})
    return out

def archive(db,m,now,start,end):
    by={r["t"]:signals(r) for r in records(db,m,now,start,end)}
    first=db.execute("SELECT t FROM delayed_start").fetchone()[0]
    return dict(delay=m,start=start,end=end,now=now,first=first,
                slots=[dict(t=t,signals=by.get(t,{})) for t in range(start,end,STEP)])

def daily(db,m,now,day,compare):
    rows=records(db,m,now)
    today=local(now).date().isoformat()
    days=sorted({today}|{local(r["t"]).date().isoformat() for r in rows},reverse=True)
    day=day or today
    if day not in days or (compare and compare not in days): raise ValueError()
    def summary(key):
        if not key: return None
        a=midnight(date.fromisoformat(key))
        b=midnight(date.fromisoformat(key)+DAY)
        group={r["t"]:r for r in rows if a<=r["t"]<b}
        leaders=next((r["leaders"] for r in reversed(list(group.values())) if r.get("leaders")), {})
        for name,item in leaders.items():
            item.update(expected=0,correct=0,closed=0)
            for t in range(a,b,STEP):
                if local(t).strftime("%H")!=name: continue
                item["expected"]+=1
                r=group.get(t)
                if r and r["y"] is not None and item["model"] in r["scores"]:
                    item["closed"]+=1
                    item["correct"]+=int((r["scores"][item["model"]]>=.5)==r["y"])
        return dict(day=key,leaders=leaders,reconstructed=False)
    h=int(now//3600)*3600
    return dict(now=now,days=days,selected=summary(day),
                comparison=summary(compare or next((k for k in days if k<day),None)),
                slots=archive(db,m,now,h-3600,h+3600)["slots"])

def status(db,m,now,heartbeat):
    rows=records(db,m,now)
    done=[r for r in rows if r["y"] is not None]
    stats=models(done)
    def direction(p): return "SUBE" if p>=.5 else "BAJA"
    def call(r):
        return dict(start=r["t"],end=r["t"]+STEP,made=r["made"],reference=r["ref"],
            directions={k:direction(p) for k,p in r["scores"].items()},final=r["final"],
            actual=direction(r["y"]) if r["y"] is not None else None)
    live=rows[0] if rows and rows[0]["t"]+STEP>now else None
    c=call(live) if live else None
    s=live["scores"] if live else {}
    out=dict(simulation=True,updated=heartbeat,server_at=now,status="ok" if 0<=now-heartbeat<20 else "stale",
        live=c,history=list(map(call,done[:20])),stats=stats,observed=live["observed"] if live else None,
        paired_audit=dict(hourly_individual=dict(models=stats,timezone="America/Chicago")),
        adaptive=dict(live=dict(c,components=s,scores=s,context=live["context"],flow=live["flow"]) if c else None,stats=stats),
        v6=dict(live=dict(c,score=s["v6"],transformer_score=s.get("transformer"),v6_bal=s.get("v6_bal"),
            transformer_bal=s.get("transformer_bal"),regime_score=s.get("regime_candidate")) if c else None),
        trials=dict(live=dict(c,combined_at=c["made"]) if c else None),
        blend=dict(live=dict(c,direction=direction(s["blend"])) if "blend" in s else None,**stats.get("blend",dict(n=0,hits=0))))
    def counts(keys,subset):
        shared=[r for r in subset if all(k in r["picks"] for k in keys)]
        return dict(n=len(shared),**{k:sum((r["picks"][k]["score"]>=.5)==r["y"] for r in shared) for k in keys})
    for k,name in KEYS.items():
        pick=live["picks"].get(k) if live else None
        a=counts([k],done)
        out[name]=dict(live=dict(c,**pick) if pick else None,stats=dict(n=a["n"],hits=a[k]))
    pair=counts(["original","weighted"],done)
    out["weighted_hour"]["paired_original"]=dict(n=pair["n"],weighted_hits=pair["weighted"],original_hits=pair["original"])
    out["historical_hour"]["common"]=counts(list(KEYS)[:3],done)
    shadow={}
    for r in done:
        for k,item in r["picks"]["v7"]["evidence"]["shadow"].items():
            z=shadow.setdefault(k,dict(n=0,raw=0,adjusted=0))
            z["n"]+=1
            for attr in ("raw","adjusted"): z[attr]+=int((item[attr]>=.5)==r["y"])
    out["v7"].update(common=counts(KEYS,done),shadow=shadow,
        trial30=counts(KEYS,[r for r in done if r["t"]<rows[-1]["t"]+30*86400]))
    other={r["t"]:r for r in records(db,8-m,now) if r["y"] is not None}
    comparison=dict(n=0,pro=0,m3=0,m5=0)
    for r in done:
        x=other.get(r["t"])
        if not x or x["ref"]!=r["ref"] or r["initial"] is None: continue
        comparison["n"]+=1
        comparison["pro"]+=int((r["initial"]>=.5)==r["y"])
        for delay,row in [(m,r),(8-m,x)]:
            comparison["m"+str(delay)]+=int((row["picks"]["weighted"]["score"]>=.5)==r["y"])
    out["comparison"]=comparison
    return out
