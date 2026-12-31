"""Live-only Chicago hourly leader. No recency or global adjustment."""
import json
from datetime import datetime
from zoneinfo import ZoneInfo

from . import STEP, paired_audit, hour_selector


def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS historical_hour_calls(
        t INTEGER PRIMARY KEY CHECK(t%900=0),
        made REAL NOT NULL CHECK(made>=t AND made<t+60),
        reference REAL NOT NULL CHECK(reference>0), model TEXT NOT NULL,
        score REAL NOT NULL CHECK(score BETWEEN 0 AND 1), evidence TEXT NOT NULL)""")
    db.commit()


def ranking(models, hour):
    rows = []
    for key, model in models.items():
        row = model["hours"].get(hour)
        if row and row["n"] >= 4:
            rows.append((key, row["hits"], row["n"]))
    return sorted(rows, key=lambda x: (-x[1]/x[2], -x[2], x[0]))


def current(db, t, now):
    opening = hour_selector.opening_scores(db, t, now)
    if not opening:
        return None
    ref, scores = opening
    c = db.execute("SELECT * FROM calls WHERE t=? AND made<=?", (t, now)).fetchone()
    if c:
        data = json.loads(c["data"])
        if data.get("reference") == ref:
            scores.update(cat=data.get("cat"), mix=data.get("mix"), hybrid=c["base"])
            a = db.execute("SELECT data FROM adaptive_calls WHERE t=? AND made<=?", (t, now)).fetchone()
            if a:
                raw = json.loads(a["data"]).get("raw", {})
                scores["flow"] = raw.get("flow")
                if scores["hybrid"] is None:
                    scores["hybrid"] = raw.get("hybrid")
            p = db.execute("SELECT * FROM trial_calls WHERE t=? AND made<=?", (t, now)).fetchone()
            if p:
                scores.update(xgb=p["xgb"], pressure=p["pressure"])
                if p["combined_at"] is not None and p["combined_at"] <= now:
                    scores.update({key:p[key] for key in ("three","four","five")})
    else:
        b = db.execute("SELECT data FROM recovery_calls WHERE t=? AND made<=?", (t, now)).fetchone()
        if b:
            data = json.loads(b["data"])
            if data.get("reference") == ref and data.get("direction") in ("SUBE","BAJA"):
                scores["backup"] = int(data["direction"] == "SUBE")
    return ref, scores


def open_call(db,now,clock=None,prepared=None):
    t = int(now//STEP)*STEP
    if not hour_selector.ready(db,t,now):
        return False
    if db.execute("SELECT 1 FROM historical_hour_calls WHERE t=?", (t,)).fetchone():
        return False
    opening = current(db, t, now)
    if not opening:
        return False
    ref, scores = opening
    hour = datetime.fromtimestamp(t, ZoneInfo("America/Chicago")).strftime("%H")
    ranks = ranking((prepared if prepared is not None else paired_audit.hourly_individual(db, t)["models"]), hour)
    for idx, (key, hits, n) in enumerate(ranks):
        if not paired_audit.valid(scores.get(key)):
            continue
        # Give the leader time to publish before taking the next eligible signal.
        if idx and now < t+50:
            return False
        evidence = dict(hour=hour, hour_n=n, hour_hits=hits, rank=idx+1,
                        leader=ranks[0][0], mode="all_days", research_only=True)
        made = clock() if clock else now
        if not now <= made < t+60:
            return False
        with db:
            row = db.execute("INSERT OR IGNORE INTO historical_hour_calls VALUES(?,?,?,?,?,?)",
                             (t,made,ref,key,scores[key],json.dumps(evidence,allow_nan=False)))
        return row.rowcount == 1
    return False


def summary(db, now):
    from .quality import verified
    fixes=verified(db,0,now,now)
    result = hour_selector.summary(db, now, table="historical_hour_calls")
    counts = dict(n=0, original=0, weighted=0, historical=0)
    for r in db.execute("""SELECT v.t,h.score original,w.score weighted,x.score historical,v.final,v.reference
        FROM historical_hour_calls x JOIN weighted_hour_calls w USING(t)
        JOIN hour_selector_calls h USING(t) JOIN v6_calls v USING(t)
        WHERE h.reference=v.reference AND w.reference=v.reference AND x.reference=v.reference
        AND v.final IS NOT NULL AND v.checked BETWEEN v.t+900 AND ?
        AND max(h.made,w.made,x.made)<=?""", (now,now)):
        up = fixes.get(r["t"],r["final"]) > r["reference"]
        counts["n"] += 1
        for k in ("original","weighted","historical"):
            counts[k] += int((r[k]>=.5)==up)
    result["common"] = counts
    return result
