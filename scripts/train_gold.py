"""Run python -m scripts.train_gold XAU_15m_data.jsonl from project root.
Source: huggingface.co/datasets/ZombitX64/xauusd-gold-price-historical-data-2004-2025
Dates are used as relative bar labels only. No assumed vendor time zone.
"""
import calendar
import json
import math
import sys
from datetime import datetime
from pathlib import Path
from sklearn.linear_model import LogisticRegression
from backend.gold_signal import STEP,features,bucket,score


def fit(rows):
    lr=LogisticRegression(C=.03,max_iter=500).fit([x for _,x,y in rows],[y for _,x,y in rows])
    bins={str(i):[0,0] for i in range(10)}
    for _,x,y in rows:
        b=bins[bucket(x)]
        b[0]+=y
        b[1]+=1
    return dict(bias=float(lr.intercept_[0]),weights=lr.coef_[0].tolist(),bins=bins,n=len(rows))


def train(path):
    refs={}
    with open(path) as src:
        for line in src:
            r=json.loads(line)
            if not '2022'<=r['Date']<'2025.08':
                continue
            t=calendar.timegm(datetime.strptime(r['Date'],'%Y.%m.%d %H:%M').timetuple())+STEP
            p=float(r['Close'])
            if (t%STEP==0 and math.isfinite(p) and 0<float(r['Low'])<=p<=float(r['High'])
                    and float(r['Volume'])>0):
                refs[t]=p
    rows=[]
    for t,p in sorted(refs.items()):
        x=features(t,p,refs)
        if x and t+STEP in refs:
            rows.append((t,x,int(refs[t+STEP]>p)))
    split=int(.8*len(rows))
    first=fit(rows[:split-1])
    test=rows[split:]
    hits=sum(int((score(first,x)[0]>=.5)==y) for _,x,y in test)
    up=sum(y for _,x,y in test)
    model=fit(rows)
    model.update(check=dict(n=len(test),hits=hits,up=up),last_bar='2025-07-11')
    return model


if __name__=='__main__':
    result=train(sys.argv[1])
    print(result['n'],result['check'])
    Path('backend/gold_model.json').write_text(json.dumps(result,indent=2,allow_nan=False)+'\n')
