import json
import sqlite3
from backend.v5 import lab, pro_views as views, journal, delayed, weighted_hour

T=1798649100


def test_independent_views(tmp_path):
    src=tmp_path/'journal.sqlite3'
    db=journal.init(src,T)
    delayed.init(db)
    weighted_hour.init(db)
    db.execute('CREATE TABLE close_review(t INTEGER,checked REAL,verified REAL)')
    db.execute('INSERT INTO calls(t,made,data,final,checked) VALUES(?,?,?,?,?)',
               (T,T+4,json.dumps(dict(reference=101,v5=.73)),102,T+905))
    data=dict(ref=101,scores={'v5':.6},picks={'weighted':dict(model='v5',score=.6)})
    db.execute('INSERT INTO delayed_calls VALUES(?,?,?,?)',(T,5,T+303,json.dumps(data)))
    db.commit()
    db.close()
    dest=tmp_path/'v9.sqlite3'
    db=sqlite3.connect(dest)
    lab.init(db)
    for m,s in [(5,1),(10,0),(13,None)]:
        lab.write(db,T,m,T+60*m+4,dict(ref=101,signal=s,reason='test',price=102))
    db.close()
    before=[p.read_bytes() for p in (src,dest)]
    assert views.read(tmp_path,'b',T+603)==[]
    for mode in 'abc':
        live=views.summary(views.read(tmp_path,mode,T+800),T+800)
        assert live['live']['scores']=={'v5':.6} and not live['history']
        rows=views.read(tmp_path,mode,T+950)
        result=views.summary(rows,T+950)
        assert not result['live']
        if mode=='c':
            assert 'v9' not in result['comparison']
        else:
            assert result['comparison']['v9']==dict(hits=int(mode=='a'),n=1,base=1)
        assert len(views.daily(rows,T+950,None,None)['slots'])==8
    assert before==[p.read_bytes() for p in (src,dest)]


def test_next_cutoff(tmp_path):
    import unittest.mock as mock
    with mock.patch.object(views.next_cycle,'records',return_value=[]) as records:
        assert views.read(tmp_path,'next',T+168)==[]
        records.assert_called_once_with(tmp_path,T+168)
    assert not views.summary([],T+169)['live']
