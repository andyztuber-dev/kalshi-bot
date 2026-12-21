import json
import unittest
from unittest.mock import patch
from datetime import datetime
from zoneinfo import ZoneInfo
from backend.v5 import journal,v6,hour_selector,weighted_hour as w,paired_audit

class TestWeightedHour(unittest.TestCase):
    def setUp(self):
        self.t=1800000000;self.db=journal.init(":memory:",self.t);hour_selector.init(self.db);w.init(self.db)

    def audit(self):
        return {"hourly_votes":{"total":{"n":40,"models":{"v6":{"n":40,"hits":20},"tcn":{"n":40,"hits":30},"xgb":{"n":12,"hits":12}}},
          "hours":{"03":{"n":8,"models":{"v6":{"n":8,"hits":6},"tcn":{"n":8,"hits":7},"xgb":{"n":8,"hits":8}}}}},
          "latest":[{"start":self.t-i*900,"actual":1,"scores":{"v6":.6 if i<4 else .4,"tcn":.6 if i<16 else .4,"xgb":.9}} for i in range(20)]}

    def test_exact_weight_and_matching(self):
        key,e=w.select({"v6":.4,"tcn":.7,"xgb":.9},self.audit(),"03")
        self.assertEqual(key,"tcn")
        self.assertNotIn("xgb",e["ranks"])
        r=e["ranks"]["tcn"]
        self.assertAlmostEqual(r["estimate"],.7*r["hour_rate"]+.2*.8+.1*1)
        self.assertEqual(r["recent20_n"],20)
        self.assertEqual(r["recent4_n"],4)
        self.assertEqual(e["mode"],"weighted_hour")

    def test_global_and_fallback(self):
        _,e=w.select({"v6":.4,"tcn":.7},self.audit(),"23")
        self.assertEqual(e["mode"],"weighted_global")
        a=self.audit();a["latest"]=a["latest"][:4]
        key,e=w.select({"v6":.4,"tcn":.7},a,"03")
        self.assertEqual((key,e["mode"]),("v6","fallback_v6"))

    def test_no_rewrite_and_paired_close(self):
        t=self.t
        v6.save(self.db,t,t+25,100,dict(score=.4,price_score=.4,features={},mode="price_attention"))
        self.assertFalse(w.open_call(self.db,t+34))
        self.assertTrue(w.open_call(self.db,t+35))
        self.assertTrue(hour_selector.open_call(self.db,t+35))
        self.assertFalse(w.open_call(self.db,t+36))
        self.assertFalse(w.open_call(self.db,t+60))
        self.assertEqual(w.summary(self.db,t+40)["live"]["model"],"v6")
        self.db.execute("UPDATE v6_calls SET final=99,checked=?",(t+920,))
        self.assertEqual(w.summary(self.db,t+910)["stats"]["n"],0)
        s=w.summary(self.db,t+921)
        self.assertEqual(s["stats"]["hits"],1)
        self.assertEqual(s["paired_original"],{"n":1,"weighted_hits":1,"original_hits":1})

    def test_uses_winning_engine_fixed_score(self):
        t=self.t
        v6.save(self.db,t,t+25,100,dict(score=.4,price_score=.4,features={},mode="price_attention"))
        self.db.execute("INSERT INTO calls(t,made,data) VALUES(?,?,?)",(t,t+1,json.dumps(dict(reference=100,v5=.4))))
        self.db.execute("INSERT INTO adaptive_calls VALUES(?,?,?)",(t,t+30,json.dumps(dict(raw=dict(tcn=.73)))))
        audit=self.audit()
        hour=datetime.fromtimestamp(t,ZoneInfo("America/Chicago")).strftime("%H")
        audit["hourly_votes"]["hours"][hour]=audit["hourly_votes"]["hours"]["03"]
        with patch.object(paired_audit,"summarize",return_value=audit) as read:
            self.assertTrue(w.open_call(self.db,t+35))
            read.assert_called_once_with(self.db,t,window_days=None)
        live=w.summary(self.db,t+40)["live"]
        self.assertEqual(live["model"],"tcn")
        self.assertEqual(live["score"],.73)
        self.assertFalse(w.open_call(self.db,t+45))
    def test_all_days_history(self):
        t=self.t
        self.db.execute("INSERT INTO calls(t,made,data,base,final,checked) VALUES(?,?,?,?,?,?)",(t,t+1,json.dumps(dict(reference=100,v5=.4)),.6,101,t+920))
        self.db.execute("INSERT INTO adaptive_calls VALUES(?,?,?)",(t,t+5,json.dumps(dict(raw=dict(tcn=.61,lstm=.51),adaptive=.52,hybrid_adaptive=.47))))
        v6.save(self.db,t,t+25,100,dict(score=.4,transformer_score=.6,price_score=.4,features={},mode="price_attention"))
        self.db.execute("UPDATE v6_calls SET final=101,checked=?",(t+920,))
        cutoff=t+32*86400
        self.assertEqual(paired_audit.summarize(self.db,cutoff)["all"]["n"],0)
        self.assertEqual(paired_audit.summarize(self.db,cutoff,window_days=None)["all"]["n"],1)
        self.assertEqual(paired_audit.summarize(self.db,t+910,window_days=None)["all"]["n"],0)
if __name__=="__main__":unittest.main()
