"""Append first external observations separately. No writes to prediction journals."""
import json
import math
import sqlite3
from contextlib import closing
from . import ROOT


def record(key, reading, received):
    if key not in ('range','terry') or (key=='terry' and reading.get('signal') is None):
        return
    end=reading['end']
    if end%900 or not end-900<=received<end:
        return
    with closing(sqlite3.connect(ROOT/'v13-reference.sqlite3',timeout=2)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS observations(
            t INTEGER, source TEXT, received REAL, payload TEXT, PRIMARY KEY(t,source))""")
        db.execute("INSERT OR IGNORE INTO observations VALUES(?,?,?,?)",
                   (end-900,key,received,json.dumps(reading,allow_nan=False)))


def attach(rows):
    if not rows:
        return
    index={r['t']:r for r in rows}
    path=ROOT/'v13-reference.sqlite3'
    if not path.exists():
        return
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=.2)) as db:
        for t,k,received,raw in db.execute('SELECT * FROM observations WHERE t>=?',(min(index),)):
            if t in index and k in ('range','terry'):
                index[t][k]=dict(json.loads(raw),received=received,early=received<t+180)


def evaluate(rows):
    """Forward comparison on the displayed slice only. Never feed back into V13."""
    results=[]
    for early in (True,False):
        losses=[0.,0.]
        checks=0
        scores=[0.,0.]
        seen=0
        for r in sorted(rows,key=lambda item:item['t']):
            call=r.get('terry',{})
            if call.get('early')!=early or call.get('chance') is None or r.get('y') is None or r.get('p') is None:
                continue
            p=r['p']
            q=call['chance'] if call['signal'] else 1-call['chance']
            # Weight uses only earlier outcomes. Test a capped blend alongside baseline.
            weight=.5/(1+math.exp(max(-20,min(20,losses[1]-losses[0]))))
            if seen>=20:
                scores[0]+=(p-r['y'])**2
                scores[1]+=(p+weight*(q-p)-r['y'])**2
                checks+=1
            losses[0]+=(p-r['y'])**2
            losses[1]+=(q-r['y'])**2
            seen+=1
        results.append(dict(early=early,seen=seen,checks=checks,
                            brier=[v/checks for v in scores] if checks else []))
    return results
