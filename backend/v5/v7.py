"""Prospective Coinbase selector. No backfill, orders or edits to earlier signals."""
import json
import sqlite3
from datetime import datetime
from zoneinfo import ZoneInfo

from . import STEP, hour_selector, paired_audit

ZONE = ZoneInfo("America/Chicago")
WEIGHTS = (.35, .25, .20, .10, .10)
ALT_WEIGHTS = (.20,.20,.15,.30,.15)
NAMES = ("original", "weighted", "historical", "v7")


def init(db):
    # The production journal is in WAL mode. Take a consistent one-time snapshot.
    path = db.execute("PRAGMA database_list").fetchone()[2]
    if path and not db.execute("SELECT 1 FROM sqlite_master WHERE name='v7_calls'").fetchone():
        from pathlib import Path
        target = Path(path + ".pre-v7")
        if not target.exists():
            tmp = Path(str(target) + ".tmp")
            dest = sqlite3.connect(tmp)
            try:
                db.backup(dest)
                if dest.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                    raise ValueError("Invalid pre-V7 backup")
            finally:
                dest.close()
            tmp.replace(target)
    db.execute("""CREATE TABLE IF NOT EXISTS v7_calls(
        t INTEGER PRIMARY KEY CHECK(t%900=0), made REAL NOT NULL CHECK(made>=t AND made<t+60),
        reference REAL NOT NULL CHECK(reference>0), model TEXT NOT NULL,
        score REAL NOT NULL CHECK(score BETWEEN 0 AND 1), evidence TEXT NOT NULL)""")
    db.commit()


def hour(t):
    return datetime.fromtimestamp(t, ZONE).strftime("%H")


def balanced(samples):
    return sum((sum((p >= .5) == y for p, y in samples if y == label)+2) /
               (sum(y == label for _, y in samples)+4) for label in (0, 1)) / 2


def adjust(p, delta):
    return min(1., max(0., p + delta))


def calibration(samples):
    # Oldest 2/3 only for fitting. Check both directions and Brier on later data.
    if len(samples) < 60:
        return 0., False
    cut = len(samples)//3
    test, train = samples[:cut], samples[cut:]
    groups = [[p for p,y in train if y == i] for i in (0,1)]
    if min(map(len,groups)) < 10 or min(sum(y==i for _,y in test) for i in (0,1)) < 5:
        return 0., False
    low, high = [sum(g)/len(g) for g in groups]
    delta = max(-.05,min(.05,.5-(low+high)/2))
    shifted = [(adjust(p,delta),y) for p,y in test]
    def loss(a):
        return sum((p-y)**2 for p,y in a)
    passed = high > low and balanced(shifted)>balanced(test) and loss(shifted)<loss(test)
    return delta, passed


def select(scores, rows, t, context):
    local = hour(t)
    ranks, shadow = {}, {}
    for row in rows:
        row["local"] = hour(row["t"])
    for k,p in scores.items():
        if not paired_audit.valid(p):
            continue
        cohort = [r for r in rows if k in r["scores"]]
        n = len(cohort)
        if n < 20:
            continue
        samples = [(r["scores"][k],r["y"]) for r in cohort]
        if k in ("transformer","v6"):
            delta, passed = calibration(samples)
            shadow[k] = dict(raw=p, adjusted=adjust(p,delta), delta=delta, validated=passed,
                             up=sum(v>=.5 for v,_ in samples), n=n)
        def hit(r):
            return int((r["scores"][k]>=.5)==r["y"])
        prior = (sum(map(hit,cohort))+10)/(n+20)
        def smooth(rs):
            return (sum(map(hit,rs))+8*prior)/(len(rs)+8)
        same = [r for r in cohort if r["local"]==local]
        similar = [r for r in cohort if context.get("trend") not in (None,"unknown")
                   and context.get("regime") not in (None,"unknown")
                   and (r["regime"],r["trend"])==(context["regime"],context["trend"])]
        factors = [smooth(same),smooth(similar),sum(map(hit,cohort[:20]))/20,
                   balanced(samples),1-sum((v-y)**2 for v,y in samples)/n]
        # A constant direction is retained for auditing but cannot win by class imbalance.
        if len({v>=.5 for v,_ in samples[:60]})<2:
            continue
        ranks[k] = dict(estimate=sum(a*b for a,b in zip(WEIGHTS,factors)), factors=factors,
                        n=n, hour_n=len(same), similar_n=len(similar))
    key = max(ranks,key=lambda k:(ranks[k]["estimate"],ranks[k]["n"],k=="v6",k)) if ranks else "v6"
    trial = shadow.get(key,{})
    score = trial["adjusted"] if trial.get("validated") else scores[key]
    return key,score,dict(mode="adaptive" if ranks else "fallback_v6",hour=local,
        global_n=len(rows),hour_n=ranks.get(key,{}).get("hour_n",0),context=context,
        weights=WEIGHTS,ranks=ranks,shadow=shadow,research_only=True)


def open_call(db,now,clock=None,prepared=None):
    t = int(now//STEP)*STEP
    if not hour_selector.ready(db,t,now) or db.execute("SELECT 1 FROM v7_calls WHERE t=?",(t,)).fetchone():
        return False
    opening = hour_selector.opening_scores(db,t,now)
    if not opening:
        return False
    ref,scores = opening
    ctx = {}
    current = db.execute("""SELECT c.data,a.data FROM calls c LEFT JOIN adaptive_calls a
        ON a.t=c.t AND a.made<=? WHERE c.t=? AND c.made<=?""",(now,t,now)).fetchone()
    if current:
        data = json.loads(current[0])
        if data["reference"] != ref:
            return False
        scores.update(cat=data.get("cat"),mix=data.get("mix"))
        if current[1]:
            a = json.loads(current[1])
            ctx = a.get("context",{})
            scores["flow"] = a.get("raw",{}).get("flow")
    rows,_ = (prepared if prepared is not None else paired_audit.matched(db,t,None))
    key,p,evidence = select(scores,rows,t,ctx)
    # Paired prospective comparison. No hindsight optimization or live promotion.
    ranks=evidence["ranks"]
    if ranks:
        def estimate(k):
            r=ranks[k]
            factors=list(r["factors"])
            for idx,n in [(0,r["hour_n"]),(1,r["similar_n"])]:
                factors[idx]=.5+(factors[idx]-.5)*n/(n+16)
            return sum(a*b for a,b in zip(ALT_WEIGHTS,factors))
        alt=max(ranks,key=lambda k:(estimate(k),ranks[k]["n"],k))
        trial=evidence["shadow"].get(alt,{})
        altp=trial["adjusted"] if trial.get("validated") else scores[alt]
        evidence["alternative"]=dict(model=alt,score=altp,weights=ALT_WEIGHTS)
    made = clock() if clock else now
    if not now<=made<t+60:
        return False
    with db:
        return db.execute("INSERT OR IGNORE INTO v7_calls VALUES(?,?,?,?,?,?)",
            (t,made,ref,key,p,json.dumps(evidence,allow_nan=False))).rowcount==1


def summary(db,now):
    from .quality import verified
    fixes=verified(db,0,now,now)
    out = hour_selector.summary(db,now,"v7_calls")
    first = db.execute("SELECT min(t) FROM v7_calls").fetchone()[0]
    counts = dict.fromkeys((*NAMES,"n"),0)
    trial = counts.copy()
    shadow = {}
    for r in db.execute("""SELECT z.t,z.evidence,z.score v7,h.score original,w.score weighted,
        x.score historical,v.final,v.reference FROM v7_calls z JOIN v6_calls v USING(t)
        LEFT JOIN hour_selector_calls h ON h.t=z.t AND h.reference=z.reference AND h.made<=?
        LEFT JOIN weighted_hour_calls w ON w.t=z.t AND w.reference=z.reference AND w.made<=?
        LEFT JOIN historical_hour_calls x ON x.t=z.t AND x.reference=z.reference AND x.made<=?
        WHERE z.reference=v.reference AND z.made<=? AND v.final IS NOT NULL
        AND v.checked BETWEEN v.t+900 AND ?""",(now,)*5):
        up = fixes.get(r["t"],r["final"])>r["reference"]
        for k,s in json.loads(r["evidence"])["shadow"].items():
            b = shadow.setdefault(k,dict(n=0,raw=0,adjusted=0))
            b["n"] += 1
            for attr in ("raw","adjusted"):
                b[attr] += int((s[attr]>=.5)==up)
        if any(r[k] is None for k in NAMES):
            continue
        for group in ([counts,trial] if r["t"]<first+30*86400 else [counts]):
            group["n"] += 1
            for k in NAMES:
                group[k] += int((r[k]>=.5)==up)
    out.update(common=counts,first=first,trial30=trial,shadow=shadow)
    return out
