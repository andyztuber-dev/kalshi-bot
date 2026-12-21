import json
import unittest
from backend.v5 import journal, paired_audit, v6

class TestPairedAudit(unittest.TestCase):
    def setUp(self):
        self.t=1800000000
        self.db=journal.init(":memory:",self.t)

    def add(self,t,final=101,other_final=101,ref=100,other_ref=100,checked=None,missing=False):
        checked=checked if checked is not None else t+910
        original=dict(reference=other_ref,v5=.4)
        self.db.execute("INSERT INTO calls(t,made,data,base,final,checked) VALUES(?,?,?,?,?,?)",
            (t,t+1,json.dumps(original),.6,other_final,checked))
        raw=dict(tcn=.61,lstm=.51)
        if missing:del raw["tcn"]
        self.db.execute("INSERT INTO adaptive_calls VALUES(?,?,?)",
            (t,t+5,json.dumps(dict(raw=raw,adaptive=.52,hybrid_adaptive=.47,context=dict(regime="normal")))))
        v6.save(self.db,t,t+25,ref,dict(score=.49,price_score=.49,transformer_score=.48,regime_score=.55,features={"flow_60":.1},mode="price_attention"))
        self.db.execute("UPDATE v6_calls SET final=?,checked=? WHERE t=?",(final,checked,t))

    def test_same_cohort_and_weak_signal(self):
        self.add(self.t)
        result=paired_audit.summarize(self.db,self.t+920)
        self.assertEqual(result["all"]["n"],1)
        self.assertEqual(result["all"]["models"]["v6"]["hits"],0)
        self.assertEqual(result["all"]["models"]["tcn"]["better_than_v6"],1)
        self.assertEqual(result["all"]["models"]["v6"]["weak_n"],1)
        self.assertEqual(result["regime_candidate"]["n"],1)
        self.assertEqual(result["feature_coverage"]["flow_60"],1)
        json.dumps(result,allow_nan=False)

    def test_reject_mismatch_future_missing_scores(self):
        self.add(self.t,other_final=99)
        self.add(self.t+900,other_ref=99)
        self.add(self.t+1800,missing=True)
        self.add(self.t+2700,checked=self.t+9999)
        result=paired_audit.summarize(self.db,self.t+3640)
        self.assertEqual(result["all"]["n"],0)
        self.assertEqual(result["excluded"]["reference_or_close_mismatch"],2)
        self.assertEqual(result["excluded"]["missing_scores"],1)
        self.assertEqual(result["excluded"]["unsettled"],1)

    def test_existing_v6_comparison_checks_both_closes(self):
        self.add(self.t,other_final=99)
        self.add(self.t+900)
        result=v6.Experiment(self.db,None,[]).summary(self.t+1810)
        self.assertEqual(result["stats"]["n"],2)
        self.assertEqual(result["comparison"]["v6"]["n"],1)

    def test_hourly_votes_matches_panel_and_ties(self):
        # Eight core signals, 4-4 tie; optional regime is not a Panel Pro vote.
        scores={k:.6 if i<4 else .4 for i,k in enumerate(paired_audit.KEYS)}
        scores["regime_candidate"]=.9
        rows=[{"t":self.t,"y":1,"scores":scores},
              {"t":self.t+3600,"y":1,"scores":dict(scores,blend=.6)},
              {"t":self.t+7200,"y":0,"scores":dict(scores,blend=.6)}]
        result=paired_audit.hourly_votes(rows)
        self.assertEqual(result["total"]["n"],3)
        self.assertEqual(result["total"]["ties"],1)
        self.assertEqual(result["total"]["hits"],1)
        self.assertEqual(result["total"]["errors"],1)
        self.assertEqual(len(result["hours"]),3)
        self.assertEqual(result["first"],self.t)
        self.assertEqual(result["last"],self.t+7200)
        self.assertEqual(paired_audit.hourly_votes([])["total"]["n"],0)

    def test_hourly_individual_independent_of_common_cohort(self):
        self.add(self.t,other_final=99)
        self.add(self.t+900,missing=True)
        s=paired_audit.summarize(self.db,self.t+1830)
        self.assertEqual(s["all"]["n"],0)
        m=s["hourly_individual"]["models"]
        self.assertEqual(m["v5"]["n"],2)
        self.assertEqual(m["v5"]["hits"],1)
        self.assertEqual(m["v6"]["n"],2)
        self.assertEqual(m["v6"]["hits"],0)
        self.assertEqual(m["tcn"]["n"],1)
        self.assertEqual(m["tcn"]["hits"],0)
        self.assertEqual(m["hybrid"]["n"],2)
        self.assertEqual(m["regime_candidate"]["n"],2)
        self.assertEqual(paired_audit.hourly_individual(self.db,self.t+899)["models"],{})

    def test_no_future_and_recent_cap(self):
        for i in range(22):self.add(self.t+i*900)
        result=paired_audit.summarize(self.db,self.t+22*900+30)
        self.assertEqual(result["all"]["n"],22)
        self.assertEqual(result["last20"]["n"],20)
        self.assertEqual(len(result["latest"]),20)
        self.assertEqual(result["latest"][0]["start"],self.t+21*900)
        self.assertEqual(paired_audit.summarize(self.db,self.t+899)["all"]["n"],0)

if __name__=="__main__":unittest.main()
