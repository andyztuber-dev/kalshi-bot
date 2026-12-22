"""Local experiment journal. Exactly one pre-close snapshot per UTC window."""
import json
import math
import sqlite3
from collections import Counter
from datetime import datetime, timezone

from backend.btcmarket.coinbase_windows import CLOSE_GRACE
from . import BOOK_TARGET, GOAL, STEP

NAMES = ("base","v5","cat","mix","depth")


def init(path, now):
    db = sqlite3.connect(path,timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript("""
        CREATE TABLE IF NOT EXISTS experiment(first INTEGER PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS calls(
            t INTEGER PRIMARY KEY CHECK(t % 900=0),
            made REAL NOT NULL CHECK(made>=t AND made<t+60),
            data TEXT NOT NULL, book BLOB, base REAL,
            final REAL, checked REAL, paired INTEGER UNIQUE);
        CREATE TABLE IF NOT EXISTS recovery_calls(
            t INTEGER PRIMARY KEY CHECK(t % 900=0),
            made REAL NOT NULL CHECK(made>=t AND made<t+60),
            data TEXT NOT NULL, final REAL, checked REAL);
        CREATE TABLE IF NOT EXISTS blend_experiment(
            id INTEGER PRIMARY KEY CHECK(id=1), first INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS blend_calls(
            t INTEGER PRIMARY KEY REFERENCES calls(t) CHECK(t % 900=0),
            made REAL NOT NULL CHECK(made>=t AND made<t+60),
            hybrid_made REAL NOT NULL CHECK(hybrid_made>=t AND hybrid_made<=made),
            score REAL NOT NULL CHECK(score>=0 AND score<=1));
        CREATE TABLE IF NOT EXISTS quarters(t INTEGER PRIMARY KEY,
            o REAL, h REAL, l REAL, c REAL, v REAL);
    """)
    from . import parallel, adaptive, v6
    parallel.init(db)
    adaptive.init(db)
    v6.init(db)
    start = int(now//STEP)*STEP
    first = start if now-start<60 else start+STEP
    if not db.execute("SELECT first FROM experiment").fetchone():
        db.execute("INSERT INTO experiment VALUES (?)",(first,))
    # A new cohort begins on installation and survives restarts. Never backfill it.
    db.execute("INSERT OR IGNORE INTO blend_experiment(id,first) VALUES(1,?)",(first,))
    db.commit()
    return db


def side(prob):
    return "SUBE" if prob>=.5 else "BAJA"


def outcome(data, price):
    return "SUBE" if price>data["reference"] else "BAJA"


def evidence(db, data, cutoff):
    # Only past predictions with a known result at forecast time.
    hits = n = 0
    for row in db.execute("SELECT data,final FROM calls WHERE checked<=? AND t+900<=?",(cutoff,cutoff)):
        other = json.loads(row["data"])
        if other["group"]!=data["group"] or side(data["v5"])!=side(other["v5"]):
            continue
        n += 1
        hits += int(side(other["v5"])==outcome(other,row["final"]))
    result = {"n":n,"hits":hits,"level":"collecting"}
    if n:
        p = hits/n
        denom = 1+1.96**2/n
        mid = (p+1.96**2/(2*n))/denom
        rad = 1.96*math.sqrt((p*(1-p)+1.96**2/(4*n))/n)/denom
        result.update(low=max(0,mid-rad),high=min(1,mid+rad))
        if n>=100:
            result["level"] = "positive" if mid-rad>.5 else "uncertain"
    return result


def save(db,t,made,data,book=None):
    if (t%STEP or not t<=made<t+60 or t<db.execute("SELECT first FROM experiment").fetchone()[0]
            or data["fitted"]>t or not math.isfinite(data["reference"]) or data["reference"]<=0):
        return False
    if "v5" not in data or any(not 0<=data[k]<=1 for k in NAMES if k in data):
        return False
    if db.execute("SELECT 1 FROM recovery_calls WHERE t=?",(t,)).fetchone():
        return False
    with db:
        row = db.execute("INSERT INTO calls(t,made,data,book) VALUES(?,?,?,?) ON CONFLICT(t) DO NOTHING",
                         (t,made,json.dumps(data,allow_nan=False),book))
        return row.rowcount==1


def save_recovery(db,t,made,data):
    if (t%STEP or not t<=made<t+60 or not data["trained"]<=t<=data["trained"]+2*86400 or
            not math.isfinite(data["reference"]) or data["reference"]<=0 or
            any(data[key] not in ("SUBE","BAJA") for key in ("direction","cat","light"))):
        return False
    with db:
        result = db.execute("""INSERT INTO recovery_calls(t,made,data)
            SELECT ?,?,? WHERE ?>=(SELECT first FROM experiment)
            AND NOT EXISTS (SELECT 1 FROM calls WHERE t=?) ON CONFLICT(t) DO NOTHING""",
            (t,made,json.dumps(data,allow_nan=False),t,t))
        return result.rowcount==1


def recovery_summary(db,now):
    # No calls from this table may contribute to the 500 primary pairs, training
    # labels, agreement confidence, or order book experiment.
    summary = {"hits":0,"n":0,"pending":0,"no_close":0,"live":None,"history":[]}
    for r in db.execute("SELECT * FROM recovery_calls ORDER BY t DESC"):
        t = r["t"]
        data = json.loads(r["data"])
        actual = outcome(data,r["final"]) if r["final"] is not None else None
        overdue = actual is None and now>=t+STEP+CLOSE_GRACE
        if actual is None:
            summary["no_close" if overdue else "pending"] += 1
        else:
            summary["n"] += 1
            summary["hits"] += int(data["direction"]==actual)
        if len(summary["history"])<16:
            entry = dict(data,start=t,end=t+STEP,made=r["made"],actual=actual,
                         final=r["final"],no_close=overdue)
            summary["history"].append(entry)
            if t<=r["made"]<=now<t+STEP:
                summary["live"]=entry
    return summary


def check_base(payload,t,reference):
    if not payload:
        return None
    try:
        p = json.loads(payload) if isinstance(payload,str) else payload
        if (p["ticker"]!=f"BTCUSD-FIXED15M-{t}" or p["target"]!="coinbase_direction_fixed_15m"
                or p["due"]!=t+STEP or p["reference_time"]!=t or not t<=p["generated_at"]<t+60
                or p["reference_price"]!=reference):
            return None
        score = float(p["prediction"]["up"])/100
        return score if 0<=score<=1 else None
    except (TypeError,KeyError,ValueError):
        return None


def attach(db,t,payload,observed_at=None):
    """Allow late baseline matches, but only issue the blend in real time."""
    row = db.execute("SELECT data,made,final FROM calls WHERE t=? AND base IS NULL",(t,)).fetchone()
    if not row:
        return False
    data = json.loads(row["data"])
    base = check_base(payload,t,data["reference"])
    if base is None:
        return False
    with db:
        attached = db.execute("UPDATE calls SET base=? WHERE t=? AND base IS NULL",(base,t))
        pair(db,t)
        if (attached.rowcount != 1 or observed_at is None or row["final"] is not None
                or not row["made"] <= observed_at < t+60):
            return False
        p = json.loads(payload) if isinstance(payload,str) else payload
        if (p["generated_at"] > observed_at or p.get("status") != "ok"
                or p.get("horizon_seconds") != STEP):
            return False
        # Use unrounded V5 and the published Coinbase hybrid, not their votes.
        score = (data["v5"] + base) / 2
        saved = db.execute("""INSERT OR IGNORE INTO blend_calls(t,made,hybrid_made,score)
            SELECT ?,?,?,? WHERE ?>=(SELECT first FROM blend_experiment WHERE id=1)""",
            (t,observed_at,p["generated_at"],score,t))
        return saved.rowcount == 1


def pair(db,t):
    # Freeze membership of the first 500 as each genuine pair becomes available.
    db.execute("""UPDATE calls SET paired=(SELECT COALESCE(MAX(paired),0)+1 FROM calls)
                  WHERE t=? AND final IS NOT NULL AND base IS NOT NULL AND paired IS NULL""",(t,))


def settle(db,t,price,now):
    if now<t+STEP or not math.isfinite(price) or price<=0:
        return
    with db:
        db.execute("UPDATE calls SET final=?, checked=? WHERE t=? AND final IS NULL",(price,now,t))
        pair(db,t)
        db.execute("UPDATE recovery_calls SET final=?, checked=? WHERE t=? AND final IS NULL",(price,now,t))


def summarize(db,now):
    from .quality import verified
    fixes=verified(db,0,now,now)
    current = int(now//STEP)*STEP
    first = db.execute("SELECT first FROM experiment").fetchone()[0]
    blend_first = db.execute("SELECT first FROM blend_experiment WHERE id=1").fetchone()[0]
    blend = dict(first=blend_first,total=0,n=0,hits=0,v5_hits=0,base_hits=0,
                 pending=0,no_close=0,live=None)
    stats = {name:Counter(hits=0,n=0,up=0,up_hits=0,down=0,down_hits=0,base_hits=0)
             for name in NAMES}
    paired = pending = no_close = books = unmatched = total = only_v5 = only_base = 0
    recent = []
    live = None
    for row in db.execute("""SELECT c.t,c.made,c.data,c.base,c.final,c.paired,
            c.book IS NOT NULL AS depth,b.score AS blend,b.made AS blend_made
            FROM calls c LEFT JOIN blend_calls b ON b.t=c.t ORDER BY c.t DESC"""):
        total += 1
        t = row["t"]
        data = json.loads(row["data"])
        scores = {k:data[k] for k in NAMES if k in data}
        if row["base"] is not None:
            scores["base"] = row["base"]
        actual = None if row["final"] is None else outcome(data,fixes.get(row["t"],row["final"]))
        # Same immutable opening and closing prices for all three. Keep this
        # denominator independent of the original 500-pair study and recovery.
        if row["blend"] is not None and row["blend_made"] <= now:
            blend["total"] += 1
            direction = side(row["blend"])
            if actual is None:
                blend["no_close" if now>=t+STEP+CLOSE_GRACE else "pending"] += 1
                if t == current:
                    blend["live"] = dict(start=t,end=t+STEP,made=row["blend_made"],
                        reference=data["reference"],direction=direction,
                        v5=side(data["v5"]),base=side(row["base"]))
            else:
                blend["n"] += 1
                blend["hits"] += int(direction == actual)
                blend["v5_hits"] += int(side(data["v5"]) == actual)
                blend["base_hits"] += int(side(row["base"]) == actual)
        if actual is not None:
            books += row["depth"]
        overdue = actual is None and now >= t+STEP+CLOSE_GRACE
        if overdue:
            no_close += 1
        elif actual is None:
            pending += 1
        elif row["paired"] is None:
            unmatched += 1
        else:
            paired += 1
            # Primary comparison is locked. Depth, a later experiment, has its own cohort.
            for name,score in scores.items():
                if name!="depth" and row["paired"]>GOAL:
                    continue
                s = stats[name]
                right = int(side(score)==actual)
                base_ok = int(side(scores["base"])==actual)
                key = "up" if score>=.5 else "down"
                s["n"] += 1
                s["hits"] += right
                s["base_hits"] += base_ok
                s[key] += 1
                s[key+"_hits"] += right
                if name=="v5":
                    only_v5 += int(right and not base_ok)
                    only_base += int(base_ok and not right)
        if len(recent)<20 or t==current:
            item = dict(start=t, end=t+STEP, made=row["made"], reference=data["reference"],
                        final=fixes.get(row["t"],row["final"]),actual=actual, directions={k:side(v) for k,v in scores.items()},
                        number=row["paired"],no_close=overdue)
            if row["blend"] is not None and row["blend_made"] <= now:
                item["directions"]["blend"] = side(row["blend"])
            if t==current:
                live = dict(item, group=data["group"],evidence=data["evidence"],
                            regime=data["regime"], momentum=data["momentum"],
                            cat_vote=side(data["tree_cat"]),light_vote=side(data["tree_light"]))
            recent.append(item)
    eligible = max(0,(current-first)//STEP + int(now-current>=60 or live is not None))
    elapsed = (current-blend_first)//STEP + int(now-current>=60 or blend["live"] is not None)
    blend["missing"] = max(0,elapsed-blend["total"])
    return dict(simulation=True,source="Coinbase BTC-USD", first=first, goal=GOAL,
                recovery=recovery_summary(db,now),blend=blend,
                pairs=min(GOAL,paired), completed=paired>=GOAL, pending=pending, no_close=no_close,
                missing=max(0,eligible-total), unmatched=unmatched, total=total,
                book_count=books,book_target=BOOK_TARGET, live=live, history=recent,
                v5_only=only_v5,base_only=only_base, stats=stats)


def read_candles(engine,start,cutoff):
    """Only SELECT on the existing Coinbase cache. No model, broker or bot imports."""
    from sqlalchemy import text
    dates = [datetime.fromtimestamp(t,timezone.utc).replace(tzinfo=None) for t in [start,cutoff]]
    with engine.connect() as conn:
        rows = conn.execute(text("""SELECT open_time,open,high,low,close,volume FROM btc_candles
                 WHERE granularity_seconds=60 AND open_time>=:a AND open_time<:b AND volume>0
                 ORDER BY open_time,id"""),dict(a=dates[0],b=dates[1]))
        result = []
        for dt,*values in rows:
            if isinstance(dt,str):
                dt = datetime.fromisoformat(dt)
            stamp = int(dt.replace(tzinfo=timezone.utc).timestamp())
            if start<=stamp<cutoff:
                result.append((stamp,*values))
        return result


def read_base(engine,t):
    from sqlalchemy import text
    with engine.connect() as conn:
        return conn.execute(text("SELECT response FROM btc_hybrid_predictions WHERE ticker=:ticker"),
                            {"ticker":f"BTCUSD-FIXED15M-{t}"}).scalar()
