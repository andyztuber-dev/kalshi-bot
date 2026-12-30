"""Independent BTC sensors. All bins use local reception time, never future ticks."""
import math
from collections import deque
from statistics import mean
import numpy as np
from .global_feed import Market, feeds

SPOT=tuple(k for k in feeds if k!='Bybit futures')
FACTORS=('lead','absorb','cascade','turn','regime','ofi','depth','fleeting')
LENGTH=900
CLIP=math.tanh


class Sensor(Market):
    def __init__(self):
        super().__init__()
        self.events=deque(maxlen=920)
        self.deep=None
        self.large={}
        self.last_fill={}
        self.last_seen=0
        self.last_trade_at=[-1.,-1.]

    def event(self,n):
        if not self.events or self.events[-1][0]!=int(n):
            # second, OFI, depth, bid/ask replenishment, fleeting bid/ask, long/short liquidations
            self.events.append([int(n)]+[0.]*8)
        return self.events[-1]

    def receive(self,k,d,n):
        super().receive(k,d,n)
        if d.get('topic') or self.book:
            self.last_seen=n

    def fill(self,now,ts,p,q,buy,liq=False):
        drops=self.drop
        super().fill(now,ts,p,q,buy,liq)
        if self.drop!=drops:
            return
        if liq:
            self.event(now)[8 if buy else 7]+=float(q)
        else:
            self.last_trade_at[int(buy)]=now
            self.last_fill[int(buy)]=(now,float(p),float(q))

    def quote(self,now,b,a):
        old=self.book
        super().quote(now,b,a)
        if not self.book or self.book[0]!=now:
            return
        if not old or now-old[0]>3:
            self.large.clear()
            return
        _,bid,ask,x,y=self.book
        _,ob,oa,u,v=old
        e=self.event(now)
        e[1]+=(x if bid>=ob else 0)-(u if bid<=ob else 0)-(y if ask<=oa else 0)+(v if ask>=oa else 0)
        e[2]+=x+y+u+v
        for i,(px,qty,prior,size) in enumerate(((bid,x,ob,u),(ask,y,oa,v))):
            ts,price,amount=self.last_fill.get(i,(-1,0.,0.))
            if px==prior==price and qty>size and 0<=now-ts<=1.0:
                e[3+i]+=min(qty-size,amount)
                self.last_fill.pop(i,None)
            if i in self.large:
                born,level,peak=self.large[i]
                if now-born>1 or px!=level or qty<peak*.2:
                    if now-born<=1 and px==level and qty<peak*.2 and self.last_trade_at[i]<born:
                        e[5+i]+=peak-qty
                    del self.large[i]
            if px==prior and qty>=max(1.,5*size):
                self.large[i]=(now,px,qty)

    def levels_update(self,now,bids,asks):
        super().levels_update(now,bids,asks)
        n=min(len(bids),len(asks),100)
        if self.book and self.book[0]==now and n>=50:
            # Only aggregate full snapshots. Weight near-touch volume more heavily.
            x,y=[sum(float(row[1])/(1+i/25) for i,row in enumerate(side[:n])) for side in (bids,asks)]
            if math.isfinite(x+y) and min(x,y)>0:
                self.deep=(now,n,(x-y)/(x+y))


def take(markets,n):
    mids={}
    depth={}
    for k in SPOT:
        m=markets[k]
        if m.book and 0<=n-m.book[0]<=5 and m.trade and 0<=n-m.trade[0]<=20:
            _,b,a,_,_=m.book
            if a/b<1.002:
                mids[k]=(a+b)/2
        if m.deep and 0<=n-m.deep[0]<6:
            depth[k]=m.deep[1:]
    f=markets['Bybit futures']
    return dict(n=n,mids=mids,depth=depth,futures=0<=n-f.last_seen<12 and f.issue is None,
                oi=f.oi[1] if f.oi and 0<=n-f.oi[0]<=90 else None,
                provider=markets['Binance'].provider)


def series(points,t):
    # Fixed half-second bins. A gap stays missing instead of becoming a zero return.
    matrix=np.full((2*LENGTH,len(SPOT)),np.nan)
    for p in points:
        i=int(p['n']*2)-t*2+len(matrix)
        if 0<=i<len(matrix):
            matrix[i]=[p['mids'].get(k,np.nan) for k in SPOT]
    return matrix


def lead_lag(matrix):
    returns=np.diff(np.log(matrix),axis=0)
    def corr(x,y):
        valid=np.isfinite(x)&np.isfinite(y)
        if valid.sum()<300:
            return None
        a=x[valid];b=y[valid]
        a=a-a.mean();b=b-b.mean()
        den=math.sqrt((a@a)*(b@b))
        return float(a@b/den) if den>1e-20 else None
    best=0.
    leader=None
    lag=None
    effect=None
    for j in range(1,len(SPOT)):
        for h in (1,2,4):
            adv=[]
            for block in np.array_split(returns,2):
                f=corr(block[:-h,j],block[h:,0])
                b=corr(block[:-h,0],block[h:,j])
                if f is not None and b is not None and f>0:
                    adv.append(f-b)
            if len(adv)!=2 or min(adv)<.025 or min(adv)<=best:
                continue
            last=returns[-h:,j]-returns[-h:,0]
            if not np.isfinite(last).all():
                continue
            best=min(adv)
            leader=SPOT[j]
            lag=h*500
            effect=CLIP(float(last.sum())*10000)*min(1.,best*5)
    return effect,dict(leader=leader,lag=lag,edge=round(best,4))


def boundary_stats(prices):
    # A completed previous quarter only. This is a diagnostic, not a future return.
    r=[]
    for i in range(0,len(prices),120):
        a=prices[i:i+120]
        a=a[np.isfinite(a)]
        if len(a)<105:
            return None
        r.append(math.log(a[-1]/a[0])*10000)
    return r[0]-mean(r[1:])


def liquidation_zones(matrix,volume):
    # Illustrative zero-margin levels based on observed entry-price proxies.
    # Not a reconstruction of positions. No margin assumptions enter the signal.
    bins={}
    for i in range(0,len(matrix),20):
        a=matrix[i:i+20,0]
        a=a[np.isfinite(a)]
        if not len(a):
            continue
        value=float(np.median(a))
        for lev in (25,50,100):
            for side in (-1,1):
                level=round(value*(1+side/lev)/50)*50
                bins[level]=bins.get(level,0)+volume.get(i//20,0)
    return sorted(([k,round(v,3)] for k,v in bins.items() if v>0),key=lambda a:-a[1])[:10]


def analyze(points,markets,t,prior):
    points=[p for p in points if t-LENGTH<=p['n']<t]
    if len(points)<1620 or points[0]['n']>t-LENGTH+2 or points[-1]['n']<t-1 or len(points[-1]['mids'])!=6:
        return dict(reason='Cobertura insuficiente al corte',signal=None)
    matrix=series(points,t)
    covered=np.isfinite(matrix).mean(axis=0)
    if covered[0]<.90 or min(covered)<.45:
        return dict(reason='Historial de alguna bolsa incompleto',signal=None)
    if len({p['provider'] for p in points if p['provider']})>1:
        return dict(reason='Cambio de proveedor en la ventana',signal=None)
    lead,detail=lead_lag(matrix)
    prices=matrix[:,0]
    m=prices[np.isfinite(prices)]
    first,now=m[0],m[-1]
    r=np.diff(np.log(m))
    vol=math.sqrt(float(r@r))
    if vol<=1e-8:
        return dict(reason='Precio sin variación',signal=None)
    trend=math.log(now/first)/vol
    mom=math.log(now/m[-min(len(m),120)])/vol
    short_vol=math.sqrt(float(r[-120:]@r[-120:]))/vol
    state='Salto' if short_vol>.60 else 'Tendencia' if abs(trend)>1.1 else 'Lateral'
    regime=CLIP(trend) if state=='Tendencia' else -CLIP(mom) if state=='Lateral' else 0.
    events=[e for k in SPOT for e in markets[k].events if t-60<=e[0]<t]
    ofi,total,bid,ask,fb,fa=[sum(e[i] for e in events) for i in range(1,7)]
    flow=volume=0.
    buckets={}
    for k in SPOT:
        for sec,net,v,*_ in markets[k].rows:
            if t-LENGTH<=sec<t:
                b=(sec-t+LENGTH)//10
                buckets[b]=buckets.get(b,0)+v
                if sec>=t-60:
                    flow+=net
                    volume+=v
    imbalance=flow/max(.001,volume)
    absorb=None
    if volume and abs(imbalance)>.1 and abs(mom)<.35 and bid+ask>0:
        absorb=CLIP((bid-ask)/(bid+ask)-imbalance)
    depth=[v[1] for p in points[-120:] for v in p['depth'].values()]
    liq=[e for e in markets['Bybit futures'].events if t-LENGTH<=e[0]<t]
    longs,shorts=[sum(e[i] for e in liq if e[0]>=t-60) for i in (7,8)]
    base=sum(e[7]+e[8] for e in liq if e[0]<t-60)/14
    cascade=None
    active=sum(e[0]>=t-60 for e in liq)
    if points[-1]['futures'] and active>=3 and longs+shorts>max(.01,2*base):
        cascade=(shorts-longs)/(shorts+longs)
        if points[-1]['oi'] and points[-120]['oi'] and points[-1]['oi']>=points[-120]['oi']:
            cascade*=.5
    turn=None
    if len(prior)>=48:
        vals=np.asarray(prior[-480:])
        turn=CLIP(float(vals.mean())/max(.5,float(vals.std())))
    factors=dict(lead=lead,absorb=absorb,cascade=cascade,turn=turn,regime=regime,
                 ofi=CLIP(12*ofi/total) if total else None,
                 depth=mean(depth) if depth else None,
                 fleeting=(fa-fb)/(fa+fb) if fa+fb else None)
    detail.update(state=state,vol=vol,flow=imbalance,bid=bid,ask=ask,fleeting=fa+fb,
                  futures=points[-1]['futures'],longs=longs,shorts=shorts,active=active,
                  deep=points[-1]['depth'],provider=points[-1]['provider'],turnN=len(prior))
    return dict(factors=factors,detail=detail,baseline=.55*imbalance+.45*CLIP(trend),
                turnObserved=boundary_stats(prices),zones=liquidation_zones(matrix,buckets))
