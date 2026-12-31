import unittest
import json
import sqlite3
import tempfile
from pathlib import Path
from unittest.mock import patch
from backend.v5 import v13 as v


class V13(unittest.TestCase):
    def test_deadline(self):
        db=sqlite3.connect(':memory:')
        v.init(db)
        for sec in (179.99,181,182):
            self.assertFalse(v.save(db,0,sec,{}))
        self.assertTrue(v.save(db,0,180.01,dict(signal=1)))
        self.assertFalse(v.save(db,0,180.02,dict(signal=0)))
        self.assertEqual(json.loads(db.execute('select data from marks').fetchone()[0])['signal'],1)
        db.close()

    def test_model(self):
        t=900000
        cut=t+180
        now=cut-.1
        m={k:v.micro.Sensor() for k in v.feeds}
        for k in v.micro.SPOT:
            m[k].quote(now,[50036,1],[50037,2])
            m[k].fill(now,now,50036,1,True)
        pts=[dict(n=cut-900+i/2,mids={k:50000+i*.02 for k in v.micro.SPOT},
                  depth={'Bybit':(100,.5)},oi=1,provider='Binance',futures=True) for i in range(1800)]
        tape=[(now-900+i/10,50000+i*.004) for i in range(9001)]
        s=v.v12.observe(m,now)
        args=(t,s,tape,pts,m)
        setup=(50000,dict.fromkeys(v.v12.POOL,.6),.00005,{})
        r=v.decide(*args,(*setup,0,None))
        self.assertIsNone(r['signal'])
        self.assertEqual(r['status'],'En aprendizaje')
        self.assertEqual(len(r['votes']),9)
        self.assertLessEqual(r['factors']['entropy'],1)
        json.dumps(r,allow_nan=False)
        model=v.select([([i%2]*len(r['x']),i%2) for i in range(120)])
        self.assertIsNotNone(model)
        live=v.decide(*args,(*setup,120,model))
        self.assertTrue(0<=live['p']<=1)
        json.dumps(live,allow_nan=False)
        pts.append(dict(n=cut,mids={'Coinbase':99999}))
        tape.append((cut,99999))
        self.assertEqual(r,v.decide(*args,(*setup,0,None)))
        self.assertIsNone(v.decide(t,s,tape,pts[:50],m,(*setup,120,model))['signal'])

    def test_compare(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(v,'ROOT',Path(tmp)):
            db=sqlite3.connect(':memory:')
            v.init(db)
            v.save(db,0,180.05,dict(signal=1,ref=100))
            db.execute('insert into outcomes values(0,100,102,905)')
            db.execute('insert into entries values(0,181,101)')
            for path,sql,row in [('journal.sqlite3','delayed_calls',dict(ref=100,picks=dict(weighted=dict(score=.3)))),
                                 ('v12.sqlite3','marks',dict(ref=101,signal=1))]:
                src=sqlite3.connect(Path(tmp)/path)
                src.execute(f'create table {sql}(t,delay,data)')
                src.execute(f'insert into {sql} values(0,?,?)',(169 if sql=='marks' else 3,json.dumps(row)))
                src.commit()
                src.close()
            result=v.report(db,910)
            self.assertEqual(result['pairs']['pro'],[1,1,0])
            self.assertEqual(result['pairs']['v12'],[0,0,0])
            self.assertAlmostEqual(result['pnl'],100/101)
            db.close()

    def test_transfer(self):
        rows=[dict(t=i*900,made=i*900+182,ref=100,observed=99+2*(i%2),
                   scores=dict.fromkeys(v.v12.POOL,.2+.6*(i%2)),final=99+2*(i%2),y=i%2)
              for i in range(201)]
        with patch.object(v.hp,'reader',return_value=sqlite3.connect(':memory:')),patch(
                'backend.v5.delayed.records',return_value=rows[::-1]):
            n,model=v.transfer(200*900)
            self.assertEqual(n,200)
            self.assertIsNotNone(model)
            self.assertIsNone(model[2])
        self.assertIsNone(v.shared(100,101,{}))
        with patch.object(v,'fit',return_value=(120,'native')),patch.object(v,'transfer') as tr:
            self.assertEqual(v.training(900),(120,'native',0))
            tr.assert_not_called()
