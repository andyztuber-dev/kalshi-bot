import unittest,json
from backend.v5 import journal,v6,historical_hour as hist,weighted_hour,hour_selector

class TestHistory(unittest.TestCase):
    def setUp(self):
        db=self.db=journal.init(":memory:",1800000000)
        self.addCleanup(db.close)
        self.t=t=1800000000
        for lib in [hist,hour_selector,weighted_hour]:lib.init(db)
        for i in range(4):
            u=t-35*86400+i*900
            db.execute("INSERT INTO calls(t,made,data,final,checked) VALUES(?,?,?,?,?)",
                       (u,u+5,json.dumps(dict(reference=100,cat=.7,v5=.3)),101,u+910))
        db.execute("INSERT INTO calls(t,made,data) VALUES(?,?,?)",(t,t+2,json.dumps(dict(reference=100,cat=.8,v5=.3))))
        v6.save(db,t,t+25,100,dict(score=.4,price_score=.4,features={},mode="price_attention"))
    def test_leader(self):
        db,t=self.db,self.t
        self.assertFalse(hist.open_call(db,t+34))
        self.assertFalse(hist.open_call(db,t+35,lambda:t+60))
        self.assertTrue(hist.open_call(db,t+36))
        self.assertFalse(hist.open_call(db,t+37))
        self.assertFalse(hist.open_call(db,t+60))
        s=hist.summary(db,t+39)
        self.assertEqual(s['live']['model'],'cat')
        self.assertEqual(s['live']['score'],.8)
        self.assertEqual(s['common']['n'],0)
        self.assertTrue(hour_selector.open_call(db,t+40))
        self.assertTrue(weighted_hour.open_call(db,t+40))
        db.execute('UPDATE v6_calls SET final=101,checked=?',(t+920,))
        self.assertEqual(hist.summary(db,t+910)['common']['n'],0)
        self.assertEqual(hist.summary(db,t+921)['common'],dict(n=1,original=0,weighted=0,historical=1))
        db.execute('UPDATE weighted_hour_calls SET reference=102')
        self.assertEqual(hist.summary(db,t+922)['common']['n'],0)
    def test_missing(self):
        self.db.execute("UPDATE calls SET data=? WHERE t=?",(json.dumps(dict(reference=100,v5=.3)),self.t))
        self.assertFalse(hist.open_call(self.db,self.t+36))
        self.assertTrue(hist.open_call(self.db,self.t+51))
        self.assertEqual(hist.summary(self.db,self.t+52)['live']['evidence']['rank'],2)
    def test_ties(self):
        m={k:dict(hours={'02':dict(n=n,hits=w)}) for k,n,w in [('v5',4,3),('cat',8,6),('mix',3,3),('v6',8,6)]}
        self.assertEqual([x[0] for x in hist.ranking(m,'02')],['cat','v6','v5'])
