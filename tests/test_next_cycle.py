import json
import sqlite3
from backend.v5 import (next_cycle as nc, journal, microstructure, delayed,
                        hour_selector, weighted_hour, historical_hour, v7)

T = 1798649100
bars = [(T+(i-16)*60,100,105,98,100+(i%2),1) for i in range(18)]
src = (101,dict(v5=.65,v6=.4,transformer=.53,tcn=.62,v8=.42),{})
tick = (T+168.6,T+168.9,101.6)


def test_chicago_schedule():
    from datetime import datetime
    from backend.v5.history_panel import TZ
    t=int(datetime(2026,12,30,11,15,tzinfo=TZ).timestamp())
    for i in range(96):
        start=t+i*900
        assert start+nc.DELAY-(start-900)==1069
        assert start+900-(start+nc.DELAY)==731
    assert datetime.fromtimestamp(t+nc.DELAY,TZ).strftime('%H:%M:%S')=='11:17:49'


def test_late_and_stale():
    for point in [None,(T+169,T+169.1,102),(T+163,T+164,102),(T+170,T+170,102)]:
        assert nc.calculate(T,src,bars,point,[]) is None
    assert nc.calculate(T,src,bars[1:],tick,[]) is None
    assert nc.calculate(T,(102,src[1],{}),bars,tick,[]) is None
    a=nc.calculate(T,src,bars,tick,[])
    assert a==nc.calculate(T,src,bars+[(T+120,100,103,98,103,4)],tick,[])
    assert set(a['scores'])==set(src[1])
    assert a['picks']['weighted']['model']=='v6'
    assert a['ref']==101 and a['price']==101.6


def test_freeze_and_visibility(tmp_path):
    db=sqlite3.connect(tmp_path/'next-cycle.sqlite3')
    nc.init(db)
    data=nc.calculate(T,src,bars,tick,[])
    assert not nc.store(db,T,T+168,data)
    assert not nc.store(db,T,T+172,data)
    assert nc.store(db,T,T+169.05,data)
    assert not nc.store(db,T,T+170,data)
    db.close()
    assert nc.records(tmp_path,T+169)==[]


def test_journal_readonly_and_delayed_closure(tmp_path):
    db=journal.init(tmp_path/'journal.sqlite3',T)
    for mod in [microstructure,delayed,hour_selector,weighted_hour,historical_hour,v7]:
        mod.init(db)
    db.execute('CREATE TABLE close_review(t INTEGER,checked REAL,verified REAL)')
    db.execute('INSERT INTO calls(t,made,data,final,checked) VALUES(?,?,?,?,?)',
               (T,T+4,json.dumps(dict(reference=101,v5=.73)),102,T+905))
    db.commit()
    db.close()
    path=tmp_path/'journal.sqlite3'
    before=path.read_bytes()
    dest=sqlite3.connect(tmp_path/'next-cycle.sqlite3')
    nc.init(dest)
    source=nc.opening(tmp_path,T,T+160)
    assert source[1]=={'v5':.73}
    assert nc.store(dest,T,T+169.1,nc.calculate(T,source,bars,tick,[]))
    dest.close()
    assert nc.report(tmp_path,T+900)['stats']=={}
    assert nc.report(tmp_path,T+905)['stats']['v5']['hits']==1
    assert path.read_bytes()==before
