"""Chicago archives. Open the signal journal strictly read-only."""
import json
import sqlite3
from contextlib import closing
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from . import quality, STEP, historical_hour, paired_audit

TZ = ZoneInfo("America/Chicago")
DAY = timedelta(days=1)
SELECTORS = dict(original="hour_selector_calls", weighted="weighted_hour_calls",
                 historical="historical_hour_calls", v7="v7_calls")


def local(t):
    return datetime.fromtimestamp(t, TZ)


def midnight(day):
    return int(datetime.combine(day, datetime.min.time(), TZ).timestamp())


def reader(path):
    db = sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True, timeout=3)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA query_only=ON")
    db.execute("BEGIN")
    return db


def freeze(root, now):
    """Separate file and connection; existing selections are never recomputed."""
    today = local(now).date()
    with closing(reader(root/"journal.sqlite3")) as src, closing(
            sqlite3.connect(root/"hourly-archive.sqlite3",timeout=5)) as dst:
        dst.execute("""CREATE TABLE IF NOT EXISTS daily(
            day TEXT PRIMARY KEY, saved REAL NOT NULL, leaders TEXT NOT NULL)""")
        first = src.execute("SELECT first FROM experiment").fetchone()[0]
        saved = {r[0] for r in dst.execute("SELECT day FROM daily")}
        day = local(first).date()
        while day <= today:
            if day.isoformat() not in saved:
                models = paired_audit.hourly_individual(src,midnight(day))["models"]
                leaders = {}
                for h in range(24):
                    key = f"{h:02}"
                    ranked = historical_hour.ranking(models,key)
                    if ranked:
                        model,hits,n = ranked[0]
                        leaders[key] = dict(model=model,hits=hits,n=n)
                with dst:
                    dst.execute("INSERT OR IGNORE INTO daily VALUES(?,?,?)",
                                (day.isoformat(),now,json.dumps(leaders)))
            day += DAY
    return max(2,midnight(today+DAY)-now)


def windows(db,start,end,now,selectors=False,include_reference=False):
    slots = {t:{} for t in range(start,end,STEP)}
    fixes=quality.verified(db,start,end,now)
    def put(r,ref,scores,made,key=None):
        t = r["t"]
        if not (made is not None and t<=made<t+60 and made<=now and ref and ref>0):
            return
        actual = None
        if r["final"] and r["final"]>0 and r["checked"] is not None and t+STEP<=r["checked"]<=now:
            actual = int(fixes.get(t,r["final"])>ref)
        for model,p in scores.items():
            if paired_audit.valid(p):
                slots[t][key or model] = dict(model=model,signal=int(p>=.5),actual=actual)
                if include_reference:
                    slots[t][key or model].update(reference=ref, probability=float(p), made=made)

    for r in db.execute("""SELECT c.t,c.made,c.data,c.base,c.final,c.checked,
            a.data ad,a.made am,b.score blend,b.made bm,p.made pm,p.xgb,p.pressure,
            p.combined_at,p.three,p.four,p.five FROM calls c LEFT JOIN adaptive_calls a USING(t)
            LEFT JOIN blend_calls b USING(t) LEFT JOIN trial_calls p USING(t)
            WHERE c.t>=? AND c.t<?""",(start,end)):
        data = json.loads(r["data"])
        ref = data.get("reference")
        put(r,ref,{k:data.get(k) for k in ("v5","cat","mix","depth")},r["made"])
        put(r,ref,{"hybrid":r["base"]},r["made"])
        put(r,ref,{"blend":r["blend"]},r["bm"])
        put(r,ref,{k:r[k] for k in ("xgb","pressure")},r["pm"])
        put(r,ref,{k:r[k] for k in ("three","four","five")},r["combined_at"])
        if r["ad"]:
            a = json.loads(r["ad"])
            scores = {k:a.get(k) for k in ("adaptive","hybrid_adaptive")}
            scores.update({k:a.get("raw",{}).get(k) for k in ("tcn","lstm","flow")})
            put(r,ref,scores,r["am"])
    for r in db.execute("SELECT * FROM v6_calls WHERE t>=? AND t<?",(start,end)):
        d = json.loads(r["data"])
        put(r,r["reference"],dict(v6=d.get("score"),transformer=d.get("transformer_score"),
            transformer_bal=d.get("transformer_bal"),v6_bal=d.get("v6_bal"),
            regime_candidate=d.get("regime_score")),r["made"])
    for r in db.execute("SELECT * FROM recovery_calls WHERE t>=? AND t<?",(start,end)):
        d = json.loads(r["data"])
        if d.get("direction") in ("SUBE","BAJA"):
            put(r,d.get("reference"),{"backup":int(d["direction"]=="SUBE")},r["made"])
    if selectors:
        for key,table in SELECTORS.items():
            for r in db.execute(f"""SELECT s.t,s.reference,s.model,s.score,s.made,s.evidence,v.final,v.checked
                    FROM {table} s JOIN v6_calls v USING(t)
                    WHERE s.t>=? AND s.t<? AND s.reference=v.reference""",(start,end)):
                put(r,r["reference"],{r["model"]:r["score"]},r["made"],key)
                if key=="v7":
                    trial=json.loads(r["evidence"]).get("alternative")
                    if trial:
                        put(r,r["reference"],{trial["model"]:trial["score"]},r["made"],"v7_test")
    return slots


def report(root,now,day=None,compare=None):
    with closing(reader(root/"hourly-archive.sqlite3")) as archive, closing(
            reader(root/"journal.sqlite3")) as db:
        days = [r[0] for r in archive.execute("SELECT day FROM daily ORDER BY day DESC")]
        if not days:
            return {"days":[]}
        if day is None:
            day = days[0]
        if day not in days or (compare and compare not in days):
            raise ValueError("Unknown day")
        earlier = next((d for d in days if d<day),None)
        def daily(key):
            if not key:
                return None
            dt = date.fromisoformat(key)
            a,b = midnight(dt),midnight(dt+DAY)
            row = archive.execute("SELECT saved,leaders FROM daily WHERE day=?",(key,)).fetchone()
            leaders = json.loads(row["leaders"])
            for entry in leaders.values():
                entry.update(closed=0,correct=0,expected=0)
            for t,signals in windows(db,a,b,now).items():
                entry = leaders.get(local(t).strftime("%H"))
                if entry:
                    entry["expected"] += 1
                    s = signals.get(entry["model"])
                    if s and s["actual"] is not None:
                        entry["closed"] += 1
                        entry["correct"] += int(s["signal"]==s["actual"])
            return dict(day=key,reconstructed=row["saved"]>=a+60,leaders=leaders)
        h = int(now//3600)*3600
        rows = windows(db,h-3600,h+3600,now,True)
        return dict(days=days,selected=daily(day),comparison=daily(compare or earlier),
                    now=now,slots=[dict(t=t,signals=s) for t,s in rows.items()])


def motor_range(root,now,start,end):
    """Closed-open intervals in UTC seconds. Bound the size of a single report."""
    if start%STEP or end%STEP or not 0<end-start<=32*86400:
        raise ValueError("invalid range")
    with closing(reader(root/"journal.sqlite3")) as db:
        first=db.execute("SELECT first FROM experiment").fetchone()[0]
        rows=windows(db,start,end,now,True)
        corrections={r["t"]:dict(r) for r in db.execute(
            "SELECT * FROM close_review WHERE t>=? AND t<? AND checked<=?",(start,end,now))} if quality.verified(db,start,end,now) else {}
        return dict(start=start,end=end,first=first,now=now,
                    slots=[dict(t=t,signals=s,review=corrections.get(t)) for t,s in rows.items()])
