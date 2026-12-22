"""Read-only common-cohort audit. Never changes an issued signal or model."""
import json
import math
from datetime import datetime
from zoneinfo import ZoneInfo
from . import STEP

KEYS=("v5","hybrid","v6","transformer","tcn","lstm","adaptive","hybrid_adaptive")
OPTIONAL=("regime_candidate","cat","mix","xgb","pressure","depth","flow","blend")
VOTE_KEYS=KEYS+("blend","xgb","pressure","depth")
FEATURES=("flow_60","mlofi_1","regime","volatility")
WEAK_MARGIN=.03  # Descriptive band, not a filter or confidence guarantee.

def valid(p):
    return isinstance(p,(int,float)) and math.isfinite(p) and 0<=p<=1

def report(rows,keys=KEYS):
    out={"n":len(rows),"up":sum(r["y"] for r in rows),"models":{}}
    n=len(rows)
    out["majority_hits"]=max(out["up"],n-out["up"])
    for k in keys:
        hit=[int((r["scores"][k]>=.5)==r["y"]) for r in rows]
        weak=[i for i,r in enumerate(rows) if abs(r["scores"][k]-.5)<=WEAK_MARGIN]
        base=[int((r["scores"]["v6"]>=.5)==r["y"]) for r in rows]
        out["models"][k]={"hits":sum(hit),"brier":sum((r["scores"][k]-r["y"])**2 for r in rows)/n if n else None,
           "weak_n":len(weak),"weak_hits":sum(hit[i] for i in weak),
           "up_n":sum(r["scores"][k]>=.5 for r in rows),
           "up_hits":sum(h for r,h in zip(rows,hit) if r["scores"][k]>=.5),
           "better_than_v6":sum(a>b for a,b in zip(hit,base)),
           "worse_than_v6":sum(a<b for a,b in zip(hit,base))}
    return out

def hourly_votes(rows):
    """Classify the fixed Panel Pro vote majority by local opening hour."""
    tz=ZoneInfo("America/Chicago")
    def empty():
        return {"n":0,"hits":0,"errors":0,"ties":0,"v6_hits":0,"v5_hits":0,"models":{}}
    hours={}; total=empty()
    for r in rows:
        hour=datetime.fromtimestamp(r["t"],tz).strftime("%H")
        votes=[r["scores"][k]>=.5 for k in VOTE_KEYS if k in r["scores"]]
        up=sum(votes); down=len(votes)-up
        for item in (total,hours.setdefault(hour,empty())):
            item["n"]+=1
            for k,p in r["scores"].items():
                m=item["models"].setdefault(k,{"n":0,"hits":0})
                m["n"]+=1;m["hits"]+=int((p>=.5)==r["y"])
            item["v6_hits"]+=int((r["scores"]["v6"]>=.5)==r["y"])
            item["v5_hits"]+=int((r["scores"]["v5"]>=.5)==r["y"])
            if up==down:item["ties"]+=1
            elif (up>down)==bool(r["y"]):item["hits"]+=1
            else:item["errors"]+=1
    return {"timezone":tz.key,"first":min((r["t"] for r in rows),default=None),
            "last":max((r["t"] for r in rows),default=None),
            "total":total,"hours":dict(sorted(hours.items()))}

def hourly_individual(db,now):
    """Each engine's own settled, timestamped records from its installation."""
    tz=ZoneInfo("America/Chicago")
    models={}
    from .quality import verified
    fixes=verified(db,0,now,now)
    def add(t,y,scores):
        hour=datetime.fromtimestamp(t,tz).strftime("%H")
        for k,p in scores.items():
            if not valid(p):continue
            m=models.setdefault(k,{"n":0,"hits":0,"first":t,"last":t,"hours":{}})
            h=m["hours"].setdefault(hour,{"n":0,"hits":0})
            for item in (m,h):
                item["n"]+=1;item["hits"]+=int((p>=.5)==y)
            m["first"]=min(m["first"],t);m["last"]=max(m["last"],t)
    def opening(t,made):return made is not None and t<=made<t+60
    def settled(t,made,checked,reference,final):
        return (opening(t,made) and checked is not None and t+STEP<=checked<=now
                and isinstance(reference,(int,float)) and math.isfinite(reference) and reference>0
                and isinstance(final,(int,float)) and math.isfinite(final) and final>0)
    for r in db.execute("""SELECT c.*,a.made am,a.data ad,b.made bm,b.score blend,
                    p.made pm,p.xgb,p.pressure,p.combined_at,p.three,p.four,p.five
                FROM calls c LEFT JOIN adaptive_calls a USING(t)
                LEFT JOIN blend_calls b USING(t) LEFT JOIN trial_calls p USING(t)
                WHERE c.final IS NOT NULL AND c.checked<=? AND c.t+900<=?""",(now,now)):
        t=r["t"];c=json.loads(r["data"])
        if not settled(t,r["made"],r["checked"],c.get("reference"),r["final"]):continue
        scores={k:c.get(k) for k in ("v5","cat","mix","depth")}
        scores["hybrid"]=r["base"]
        if opening(t,r["bm"]):scores["blend"]=r["blend"]
        if opening(t,r["pm"]):scores.update(xgb=r["xgb"],pressure=r["pressure"])
        if opening(t,r["combined_at"]):scores.update({k:r[k] for k in ("three","four","five")})
        if opening(t,r["am"]) and r["ad"]:
            a=json.loads(r["ad"]);raw=a.get("raw",{})
            scores.update({k:a.get(k) for k in ("adaptive","hybrid_adaptive")})
            scores.update({k:raw.get(k) for k in ("tcn","lstm","flow")})
        add(t,int(fixes.get(t,r["final"])>c["reference"]),scores)
    for r in db.execute("SELECT * FROM v6_calls WHERE final IS NOT NULL AND checked<=? AND t+900<=?",(now,now)):
        t=r["t"]
        if not settled(t,r["made"],r["checked"],r["reference"],r["final"]):continue
        v=json.loads(r["data"])
        add(t,int(fixes.get(t,r["final"])>r["reference"]),{"v6":v.get("score"),"transformer":v.get("transformer_score"),
             "regime_candidate":v.get("regime_score")})
    for r in db.execute("SELECT * FROM recovery_calls WHERE final IS NOT NULL AND checked<=? AND t+900<=?",(now,now)):
        t=r["t"];c=json.loads(r["data"])
        if not settled(t,r["made"],r["checked"],c.get("reference"),r["final"]):continue
        direction=c.get("direction")
        if direction in ("SUBE","BAJA"):add(t,int(r["final"]>c["reference"]),{"backup":int(direction=="SUBE")})
    return {"timezone":tz.key,"models":models,"cohort":"individual; dates and denominators differ"}

def matched(db,now,window_days=30):
    from .quality import verified
    fixes=verified(db,now-window_days*86400 if window_days is not None else 0,now,now)
    rows=[]; excluded={"unsettled":0,"reference_or_close_mismatch":0,"missing_scores":0,"timing":0}
    for r in db.execute("""SELECT v.t,v.made vm,v.reference,v.final vf,v.checked vc,v.data vd,
                c.made cm,c.data cd,c.base,c.final cf,c.checked cc,a.made am,a.data ad,b.score blend,b.made bm
            FROM v6_calls v JOIN calls c USING(t) JOIN adaptive_calls a USING(t)
            LEFT JOIN blend_calls b USING(t)
            WHERE v.t>=? AND v.t+900<=? ORDER BY v.t DESC""",(now-window_days*86400 if window_days is not None else 0,now)):
        t=r["t"]
        if any(r[k] is None for k in ("vf","vc","cf","cc")) or max(r["vc"],r["cc"])>now:
            excluded["unsettled"]+=1;continue
        if not (all(t<=r[k]<t+60 for k in ("vm","cm","am")) and min(r["vc"],r["cc"])>=t+STEP):
            excluded["timing"]+=1;continue
        v,c,a=(json.loads(r[k]) for k in ("vd","cd","ad"))
        if c.get("reference")!=r["reference"] or (r["cf"]!=r["vf"] and t not in fixes):
            excluded["reference_or_close_mismatch"]+=1;continue
        raw=a.get("raw",{})
        scores={"v5":c.get("v5"),"hybrid":r["base"],"v6":v.get("score"),
                "transformer":v.get("transformer_score"),"tcn":raw.get("tcn"),"lstm":raw.get("lstm"),
                "adaptive":a.get("adaptive"),"hybrid_adaptive":a.get("hybrid_adaptive")}
        if not all(valid(p) for p in scores.values()):
            excluded["missing_scores"]+=1;continue
        extra={"regime_candidate":v.get("regime_score"),"cat":c.get("cat"),"mix":c.get("mix"),
               "xgb":raw.get("xgb"),"pressure":raw.get("pressure"),"depth":raw.get("depth"),
               "flow":raw.get("flow"),"blend":r["blend"] if r["bm"] is not None and t<=r["bm"]<t+60 else None}
        scores.update({k:p for k,p in extra.items() if valid(p)})
        rows.append({"t":t,"y":int(fixes.get(t,r["vf"])>r["reference"]),"scores":scores,
                     "trend":a.get("context",{}).get("trend","unknown"),"regime":a.get("context",{}).get("regime","unknown"),"features":v.get("features",{})})
    return rows,excluded

def summarize(db,now,window_days=30):
    rows,excluded=matched(db,now,window_days)
    from .quality import verified
    fixes=verified(db,0,now,now)
    comparisons=db.execute("""SELECT c.t,json_extract(c.data,'$.reference') IS NOT v.reference,
            c.final!=v.final FROM calls c JOIN v6_calls v USING(t) JOIN adaptive_calls a USING(t)
            WHERE c.t>=? AND c.t+900<=? AND c.final IS NOT NULL AND v.final IS NOT NULL
            AND max(c.checked,v.checked)<=?""",(now-window_days*86400 if window_days is not None else 0,now,now)).fetchall()
    differences=(sum(r[1] for r in comparisons),sum(r[2] for r in comparisons))
    pending=sum(r[2] for r in comparisons if r[0] not in fixes)
    challenger=[r for r in rows if "regime_candidate" in r["scores"]]
    recent=rows[:20]
    return {"window_days":window_days,"asof":now,"weak_margin":WEAK_MARGIN,"excluded":excluded,
            "mismatches":{"reference":differences[0] or 0,"close":differences[1] or 0,"pending_close":pending},
            "all":report(rows),"last20":report(recent),"hourly_votes":hourly_votes(rows),"hourly_individual":hourly_individual(db,now),
            "regime_candidate":report(challenger,("v6","regime_candidate")),
            "optional_pairs":{k:report([r for r in rows if k in r["scores"]],("v6",k)) for k in OPTIONAL},
            "regimes":{k:report([r for r in rows if r["regime"]==k]) for k in sorted(set(r["regime"] for r in rows))},
            "feature_coverage":{k:sum(k in r["features"] for r in rows) for k in FEATURES},
            "latest":[{"start":r["t"],"actual":r["y"],"scores":r["scores"],"regime":r["regime"]} for r in recent],
            "promotion":"none","note":"Coinbase only; matched fixed calls, not Kalshi profit or causal feature importance."}
