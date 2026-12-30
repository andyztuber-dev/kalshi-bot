import sqlite3
from backend.v5.degen_alert import parse, record

S = '🚨 SIGNAL: DOWN (Kalshi 15-min) Market price (DOWN): $0.99 Window closes at 08:15 AM ET'
R = '✅ RESULT: WIN (Kalshi 15-min) Called: DOWN → Closed: DOWN'
T = 1798636336
BOT = 8897149151


def test_only_real_alert():
    for msg in ['Welcome! '+S, S+S, S.replace('08:15','08:30'), S+R, '']:
        assert parse(msg,T) is None


def test_isolated_storage():
    db = sqlite3.connect(':memory:')
    record(db, BOT, 1, T, S)
    record(db, BOT, 2, T, S.replace('DOWN','UP'))
    record(db, 1, 3, 1798636501, R)
    record(db, BOT, 4, 1798636502, R.replace('Closed: DOWN','Closed: UP'))
    assert db.execute('SELECT actual FROM alerts').fetchall() == [(None,)]
    record(db, BOT, 5, 1798636503, R)
    assert db.execute('SELECT side,price,actual FROM alerts').fetchall() == [('DOWN',0.99,'DOWN')]


def test_private_access(monkeypatch, tmp_path):
    from backend.v5 import degen_private as dg
    import asyncio
    import httpx
    from fastapi import FastAPI
    monkeypatch.setattr(dg,'folder',tmp_path)
    monkeypatch.setenv('DG_PANEL_KEY','x'*40)
    app=FastAPI()
    app.include_router(dg.router)
    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='https://test') as c:
            for url in ['status','qr','link']:
                res=await c.request('POST' if url=='link' else 'GET','/api/dg/'+url)
                assert res.status_code==403
            dg.save([(BOT,5,1798636503,R),(BOT,1,T,S)])
            res=await c.get('/api/dg/status',headers={'Authorization':'Bearer '+'x'*40})
            assert res.json()['hits']==1 and res.headers['cache-control']=='no-store'
            assert 'SIGNAL:' not in res.text
    asyncio.run(check())
