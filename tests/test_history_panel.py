import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from backend.v5 import (journal, historical_hour, hour_selector, weighted_hour, v7,
                        history_panel as hp)


class HistoryTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.day = date(2026,12,21)
        self.t = hp.midnight(self.day)
        self.db = journal.init(self.root/"journal.sqlite3",self.t-2*86400)
        for module in (hour_selector, weighted_hour, historical_hour, v7):
            module.init(self.db)
        self.addCleanup(self.db.close)

    def add(self,t,score=.7,final=101,checked=None):
        with self.db:
            self.db.execute("INSERT INTO calls(t,made,data,final,checked) VALUES(?,?,?,?,?)",
                (t,t+3,json.dumps(dict(v5=score,reference=100)),final,checked or t+910))

    def test_cutoff_and_restart(self):
        for i in range(4):
            self.add(self.t-86400+900*i)
        self.add(self.t-2*86400,final=99,checked=self.t+1)
        self.add(self.t,final=99)
        hp.freeze(self.root,self.t+920)
        a=hp.report(self.root,self.t+920)
        self.assertEqual(len(a['days']),3)
        self.assertEqual(a['selected']['leaders']['00'],
            dict(model='v5',hits=4,n=4,correct=0,closed=1,expected=4))
        self.assertEqual(a['comparison']['leaders'],{})
        self.add(self.t-2*86400+900)
        self.add(self.t+900)
        hp.freeze(self.root,self.t+1900)
        b=hp.report(self.root,self.t+1900)
        r=b['selected']['leaders']['00']
        self.assertEqual((r['n'],r['closed'],r['correct']),(4,2,1))
        self.assertEqual(self.db.execute('SELECT count(*) FROM calls').fetchone()[0],8)
        old=hp.report(self.root,self.t+1900,'2026-12-19')
        self.assertIsNone(old['comparison'])
        self.assertEqual(old['slots'],b['slots'])
        with self.assertRaises(ValueError):
            hp.report(self.root,self.t+1900,'2030-01-01')

    def test_windows(self):
        t=self.t-900
        self.add(t,final=100)
        self.add(t+900,final=None)
        with self.db:
            self.db.execute("INSERT INTO v6_calls(t,made,reference,data,final,checked) VALUES(?,?,?,?,?,?)",
                            (t,t+3,100,json.dumps(dict(score=.4)),100,t+910))
            for table in hp.SELECTORS.values():
                self.db.execute("INSERT INTO "+table+" VALUES(?,?,?,?,?,?)",(t,t+5,100,'v6',.4,'{}'))
        hp.freeze(self.root,self.t+2)
        before=hp.report(self.root,self.t+3)['slots']
        self.assertEqual(len(before),8)
        self.assertIsNone(before[3]['signals']['v7']['actual'])
        after=hp.report(self.root,self.t+30)['slots']
        for key in hp.SELECTORS:
            self.assertEqual(after[3]['signals'][key],dict(model='v6',signal=0,actual=0))
        self.assertEqual(after[3]['signals']['v5']['signal'],1)
        self.assertIsNone(after[4]['signals']['v5']['actual'])
        self.assertFalse(after[5]['signals'])
        self.assertEqual(after[0]['t'],self.t-3600)

    def test_daylight_saving(self):
        for d,count in [(date(2026,3,8),92),(date(2026,11,1),100)]:
            slots=hp.windows(self.db,hp.midnight(d),hp.midnight(d+hp.DAY),self.t)
            self.assertEqual(len(slots),count)
