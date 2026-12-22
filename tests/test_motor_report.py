import asyncio
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

import httpx
from backend.btcmarket import read_limit
from backend.v5 import journal,v6,v7,weighted_hour,hour_selector,historical_hour,paired_audit,quality,history_panel


class Quality(unittest.TestCase):
    t=1800000000

    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.db=journal.init(self.root/"journal.sqlite3",self.t)
        self.addCleanup(self.db.close)
        for m in (v7,historical_hour,hour_selector,weighted_hour):
            m.init(self.db)
        t=self.t
        with self.db:
            self.db.execute("INSERT INTO calls(t,made,data,base,final,checked) VALUES(?,?,?,?,?,?)",
                (t,t+2,json.dumps(dict(reference=100,v5=.7)),.6,101,t+910))
            self.db.execute("INSERT INTO adaptive_calls VALUES(?,?,?)",
                (t,t+4,json.dumps(dict(raw=dict(tcn=.6,lstm=.4),adaptive=.5,hybrid_adaptive=.6))))
        v6.save(self.db,t,t+3,100,dict(score=.3,transformer_score=.45,v6_bal=.4,transformer_bal=.51))
        with self.db:
            self.db.execute("UPDATE v6_calls SET final=99,checked=?",(t+920,))
        quality.setup(self.db)

    def test_reconcile(self):
        t=self.t
        row=quality.unresolved(self.db,t+1300)[0]
        self.assertFalse(quality.record(self.db,row,dict(a=98,b=102),t+1400))
        self.assertTrue(quality.record(self.db,row,dict(a=101,b=101),t+1500))
        self.assertEqual(len(paired_audit.matched(self.db,t+1499)[0]),0)
        self.assertEqual(paired_audit.matched(self.db,t+1500)[0][0]['y'],1)
        self.assertEqual(self.db.execute("SELECT final FROM v6_calls").fetchone()[0],99)
        self.assertEqual(quality.summary(self.db,t+1800)['absent'],1)
        r=history_panel.motor_range(self.root,t+1600,t,t+900)['slots'][0]
        self.assertEqual(r['review']['alternate'],99)
        self.assertEqual(r['signals']['v6']['actual'],1)
        self.assertEqual(r['signals']['transformer_bal']['signal'],1)
        self.assertEqual(r['signals']['v6_bal']['signal'],0)
        self.assertFalse(quality.unresolved(self.db,t+1800))

    def test_missing(self):
        t=self.t
        with self.db:
            self.db.execute("UPDATE calls SET final=NULL,checked=NULL")
        row=quality.unresolved(self.db,t+1300)[0]
        quality.record(self.db,row,dict(a=104,b=104),t+1400)
        self.assertEqual(quality.summary(self.db,t+1800)['recovered'],1)
        self.assertEqual(self.db.execute("SELECT final FROM calls").fetchone()[0],104)
        quality.setup(self.db)
        backup=sqlite3.connect(self.root/'journal.sqlite3.before-motor-report')
        self.assertEqual(backup.execute('SELECT final FROM calls').fetchone()[0],101)
        backup.close()

    def test_range(self):
        t=self.t
        with self.assertRaises(ValueError):
            history_panel.motor_range(self.root,t,t,t+3600*24*33)
        with self.assertRaises(ValueError):
            history_panel.motor_range(self.root,t,t+1,t+900)
        rows=history_panel.motor_range(self.root,t+86400,t,t+86400)['slots']
        self.assertEqual(len(rows),96)
        self.assertFalse(rows[-1]['signals'])
        self.assertEqual(rows[-1]['t'],t+86400-900)

    def test_rate(self):
        client=AsyncMock()
        client.get.return_value=httpx.Response(429,headers={"Retry-After":"30"})
        async def run():
            await read_limit.get(client,"https://example.invalid",group="test")
            with self.assertRaises(TimeoutError):
                await read_limit.get(client,"https://example.invalid",group="test")
        asyncio.run(run())
        self.assertEqual(client.get.await_count,1)

    def test_direction(self):
        a=dict(latest=[dict(scores={'v6':.4 if i%2 else .6,'transformer':.48}) for i in range(20)])
        self.assertEqual(hour_selector.one_sided(a),{'transformer'})

    def test_official_quarter_confirmation(self):
        from unittest.mock import patch
        t=self.t
        async def proof(other):
            client=AsyncMock()
            client.get.return_value=httpx.Response(200,request=httpx.Request("GET","https://example.invalid"),
                json=[[t,95,105,101,other,2]])
            minute=[(t+240,101,105,95,103,2)]
            quarter=[(t,101,105,95,103,2)]
            with patch.object(quality.candles,'candles',AsyncMock(side_effect=[minute,quarter])),patch.object(asyncio,'sleep',AsyncMock()):
                return await quality.quarter_confirmation(client,t)
        self.assertFalse(asyncio.run(proof(102)))
        self.assertEqual(set(asyncio.run(proof(103)).values()),{103})
