"""Prospective 70/20/10 hourly engine selection. Analysis only; no orders."""
import json
from datetime import datetime
from zoneinfo import ZoneInfo
from . import STEP, paired_audit, hour_selector

WEIGHTS=(.70,.20,.10)
MIN_HOUR=4
MIN_GLOBAL=20
PRIOR=8  # Stabilize small hourly samples toward same-engine global performance.

def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS weighted_hour_calls(
       t INTEGER PRIMARY KEY CHECK(t%900=0), made REAL NOT NULL CHECK(made>=t AND made<t+60),
       reference REAL NOT NULL CHECK(reference>0), model TEXT NOT NULL,
       score REAL NOT NULL CHECK(score BETWEEN 0 AND 1), evidence TEXT NOT NULL)""")
    db.commit()

def select(scores,audit,hour):
    history=audit["hourly_votes"]
    total=history["total"]; n=total["n"]
    local=history["hours"].get(hour,{"n":0,"models":{}}); hn=local["n"]
    recent=sorted(audit["latest"],key=lambda r:r["start"],reverse=True)[:20]
    ranks={}
    if n>=MIN_GLOBAL and len(recent)>=20:
        for k in hour_selector.CANDIDATES:
            if not paired_audit.valid(scores.get(k)):continue
            a=total["models"].get(k,{}); h=local["models"].get(k,{})
            # Compare identical closed windows. Never promote an incomplete cohort.
            if a.get("n")!=n or (hn and h.get("n")!=hn) or not all(paired_audit.valid(r["scores"].get(k)) for r in recent):continue
            global_rate=(a["hits"]+10)/(n+20)
            hourly=(h.get("hits",0)+PRIOR*global_rate)/(hn+PRIOR) if hn>=MIN_HOUR else global_rate
            hits=[int((r["scores"][k]>=.5)==r["actual"]) for r in recent]
            r20=sum(hits)/20; r4=sum(hits[:4])/4
            weighted=WEIGHTS[0]*hourly+WEIGHTS[1]*r20+WEIGHTS[2]*r4
            ranks[k]={"estimate":weighted,"hour_rate":hourly,"recent20":r20,"recent4":r4,"global_rate":global_rate,
                      "hour_hits":h.get("hits",0),"hour_n":hn,"recent20_n":20,"recent4_n":4}
    key=max(ranks,key=lambda k:(ranks[k]["estimate"],k=="v6",k)) if ranks else "v6"
    return key,{"hour":hour,"global_n":n,"hour_n":hn,"mode":("weighted_hour" if hn>=MIN_HOUR else "weighted_global") if ranks else "fallback_v6",
                "weights":{"hour":.7,"recent20":.2,"recent4":.1},"ranks":ranks,"research_only":True}

def open_call(db,now,clock=None,prepared=None):
    t=int(now//STEP)*STEP
    if not hour_selector.ready(db,t,now):return False
    if db.execute("SELECT 1 FROM weighted_hour_calls WHERE t=?",(t,)).fetchone():return False
    opening=hour_selector.opening_scores(db,t,now)
    if opening is None:return False
    ref,scores=opening
    # All accumulated matched settlements known before the current quarter.
    audit=(prepared if prepared is not None else paired_audit.summarize(db,t,window_days=None))
    hour=datetime.fromtimestamp(t,ZoneInfo("America/Chicago")).strftime("%H")
    blocked=hour_selector.one_sided(audit)
    scores={k:v for k,v in scores.items() if k not in blocked or k=="v6"}
    key,evidence=select(scores,audit,hour)
    made=clock() if clock else now
    if not now<=made<t+60:return False
    with db:
        r=db.execute("INSERT OR IGNORE INTO weighted_hour_calls VALUES(?,?,?,?,?,?)",
            (t,made,ref,key,scores[key],json.dumps(evidence,allow_nan=False)))
    return r.rowcount==1

def summary(db,now):
    from .quality import verified
    fixes=verified(db,0,now,now)
    result=hour_selector.summary(db,now,table="weighted_hour_calls")
    # Compare original and weighted signals on the exact same settled intervals.
    n=hits=old_hits=0
    for r in db.execute("""SELECT v.t,w.score ws,h.score hs,v.final,v.reference
        FROM weighted_hour_calls w JOIN hour_selector_calls h USING(t) JOIN v6_calls v USING(t)
        WHERE w.reference=v.reference AND h.reference=v.reference
        AND w.made<=? AND h.made<=? AND v.checked<=? AND v.checked>=v.t+900 AND v.final IS NOT NULL""",(now,now,now)):
        y=int(fixes.get(r["t"],r["final"])>r["reference"]); n+=1
        hits+=int((r["ws"]>=.5)==y);old_hits+=int((r["hs"]>=.5)==y)
    result["paired_original"]={"n":n,"weighted_hits":hits,"original_hits":old_hits}
    return result
