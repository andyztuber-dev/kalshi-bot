"""Prospective hourly model selection; experimental, fixed signals, no orders."""
import json
import math
from datetime import datetime
from zoneinfo import ZoneInfo
from . import STEP, paired_audit

CANDIDATES=paired_audit.VOTE_KEYS+("regime_candidate",)
MIN_GLOBAL=20
MIN_HOUR=4
PRIOR_STRENGTH=24

def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS hour_selector_calls(
       t INTEGER PRIMARY KEY CHECK(t%900=0), made REAL NOT NULL CHECK(made>=t AND made<t+60),
       reference REAL NOT NULL CHECK(reference>0), model TEXT NOT NULL,
       score REAL NOT NULL CHECK(score BETWEEN 0 AND 1), evidence TEXT NOT NULL)""")
    db.commit()

def one_sided(audit):
    recent=audit["latest"][:20]
    if len(recent)<20:
        return set()
    return {k for k in CANDIDATES if all(paired_audit.valid(r["scores"].get(k)) for r in recent)
            and len({r["scores"][k]>=.5 for r in recent})==1}

def select(scores,history,hour):
    """Use only identically matched settled historical windows, with shrinkage."""
    all_stats=history["total"]; hour_stats=history["hours"].get(hour,{"n":0,"models":{}})
    n=all_stats["n"];hn=hour_stats["n"]
    ranks=[]
    if n>=MIN_GLOBAL:
        for k in CANDIDATES:
            if not paired_audit.valid(scores.get(k)):continue
            a=all_stats["models"].get(k,{});h=hour_stats["models"].get(k,{})
            # Do not rank scores using unequal historical samples.
            if a.get("n")!=n or (hn>=MIN_HOUR and h.get("n")!=hn):continue
            global_rate=(a["hits"]+10)/(n+20)
            local_rate=(h["hits"]+PRIOR_STRENGTH*global_rate)/(hn+PRIOR_STRENGTH) if hn>=MIN_HOUR else global_rate
            ranks.append((local_rate,k,global_rate))
    # Fallback is the currently displayed V6, not an assumed winning strategy.
    if ranks:
        ranks.sort(key=lambda r:(r[0],r[1]=="v6",r[1]),reverse=True)
        _,key,_=ranks[0]
    else:key="v6"
    return key,{"hour":hour,"global_n":n,"hour_n":hn,"mode":"hour_shrunk" if ranks and hn>=MIN_HOUR else "global_shrunk" if ranks else "fallback_v6",
                "ranks":{k:{"estimate":p,"global_rate":g} for p,k,g in ranks},"research_only":True}

def opening_scores(db,t,now):
    """Immutable, same-reference live inputs shared by independent selectors."""
    v=db.execute("SELECT * FROM v6_calls WHERE t=? AND made<=?",(t,now)).fetchone()
    if not v:return None
    d=json.loads(v["data"]);ref=v["reference"]
    scores={"v6":d.get("score"),"transformer":d.get("transformer_score"),"regime_candidate":d.get("regime_score")}
    if not paired_audit.valid(scores["v6"]):return None
    c=db.execute("""SELECT c.*,a.data ad,a.made am,b.score blend,b.made bm
         FROM calls c LEFT JOIN adaptive_calls a USING(t) LEFT JOIN blend_calls b USING(t)
         WHERE c.t=? AND c.made<=?""",(t,now)).fetchone()
    if c:
        old=json.loads(c["data"])
        if old.get("reference")==ref:
            scores.update(v5=old.get("v5"),depth=old.get("depth"))
            if c["am"] is not None and c["am"]<=now and c["ad"]:
                a=json.loads(c["ad"]);raw=a.get("raw",{})
                scores.update({k:raw.get(k) for k in ("hybrid","tcn","lstm","xgb","pressure")})
                scores.update({k:a.get(k) for k in ("adaptive","hybrid_adaptive")})
            if c["bm"] is not None and c["bm"]<=now:scores["blend"]=c["blend"]
    return ref,scores

def ready(db,t,now):
    # Early publication only when the full normal cohort is already fixed.
    if not t <= now < t+60:
        return False
    if now >= t+35:
        return True
    return db.execute("""SELECT 1 FROM calls c JOIN v6_calls v USING(t)
        JOIN adaptive_calls a USING(t) JOIN blend_calls b USING(t)
        WHERE c.t=? AND c.base IS NOT NULL AND max(c.made,v.made,a.made,b.made)<=?
        AND v.reference=json_extract(c.data,'$.reference')
        AND json_extract(a.data,'$.raw.hybrid') IS NOT NULL
        AND json_extract(a.data,'$.raw.tcn') IS NOT NULL
        AND json_extract(a.data,'$.raw.lstm') IS NOT NULL
        AND json_extract(a.data,'$.raw.xgb') IS NOT NULL
        AND json_extract(a.data,'$.raw.pressure') IS NOT NULL""",(t,now)).fetchone() is not None

def open_call(db,now,clock=None,prepared=None):
    t=int(now//STEP)*STEP
    if not ready(db,t,now):return False
    if db.execute("SELECT 1 FROM hour_selector_calls WHERE t=?",(t,)).fetchone():return False
    opening=opening_scores(db,t,now)
    if opening is None:return False
    ref,scores=opening
    # Only results known at the opening, never the current or future close.
    audit=(prepared if prepared is not None else paired_audit.summarize(db,t))
    history=audit["hourly_votes"]
    blocked=one_sided(audit)
    scores={k:v for k,v in scores.items() if k not in blocked or k=="v6"}
    hour=datetime.fromtimestamp(t,ZoneInfo("America/Chicago")).strftime("%H")
    key,evidence=select(scores,history,hour)
    made=clock() if clock else now
    if not now<=made<t+60:return False
    with db:
        r=db.execute("INSERT OR IGNORE INTO hour_selector_calls VALUES(?,?,?,?,?,?)",
            (t,made,ref,key,scores[key],json.dumps(evidence,allow_nan=False)))
    return r.rowcount==1

def summary(db,now,table="hour_selector_calls"):
    from .quality import verified
    fixes=verified(db,0,now,now)
    if table not in ("hour_selector_calls","weighted_hour_calls","historical_hour_calls","v7_calls"):raise ValueError("unknown selector journal")
    latest=[];n=hits=base_hits=0;loss=base_loss=0.;live=None;chosen={}
    for r in db.execute(f"""SELECT h.*,v.final,v.checked,v.reference vr,v.data vd
            FROM {table} h JOIN v6_calls v USING(t) WHERE h.made<=? ORDER BY h.t DESC""",(now,)):
        t=r["t"];p=r["score"];base=json.loads(r["vd"]).get("score")
        actual=None
        if (r["reference"]==r["vr"] and r["final"] is not None and r["checked"] is not None
            and t+STEP<=r["checked"]<=now and paired_audit.valid(base)):
            actual=int(fixes.get(r["t"],r["final"])>r["reference"]);n+=1
            hits+=int((p>=.5)==actual);base_hits+=int((base>=.5)==actual)
            loss+=(p-actual)**2;base_loss+=(base-actual)**2
            s=chosen.setdefault(r["model"],{"n":0,"hits":0});s["n"]+=1;s["hits"]+=int((p>=.5)==actual)
        item={"start":t,"end":t+STEP,"made":r["made"],"reference":r["reference"],"model":r["model"],
              "score":p,"actual":actual,"evidence":json.loads(r["evidence"])}
        if len(latest)<20:latest.append(item)
        if t<=now<t+STEP:live=item
    return {"live":live,"latest":latest,"stats":{"n":n,"hits":hits,"brier":loss/n if n else None},
        "baseline_v6":{"n":n,"hits":base_hits,"brier":base_loss/n if n else None},"selected_models":chosen,
        "promotion":"research_only"}
