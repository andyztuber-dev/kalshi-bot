"""Pure XAU/USD feature and scoring functions shared by training and inference."""
import math

STEP=900
LAGS=(1,2,4,8,16)


def features(t,price,refs):
    # Only use consecutive prices. A session break resets the lookback.
    out=[]
    for n in LAGS:
        if all(t-i*STEP in refs for i in range(1,n+1)):
            v=1000*math.log(price/refs[t-n*STEP])/math.sqrt(n)
            out.extend([max(-5,min(5,v)),math.tanh(v),abs(math.tanh(v)),1.])
        else:
            out.extend([0.]*4)
    return out if out[3] else None


def bucket(x):
    return str(sum(x[0]>v for v in (-2,-1,-.5,-.2,0,.2,.5,1,2)))


def score(model,x,extra=(0,0)):
    logit=model["bias"]+sum(a*b for a,b in zip(model["weights"],x,strict=True))
    p=1/(1+math.exp(-logit))
    hits,n=model["bins"][bucket(x)]
    # Shrink rare bins toward parity. Blend in confirmed live observations only.
    prior=(hits+20)/(n+40)
    empirical=(80*prior+extra[0])/(80+extra[1])
    return (p+empirical)/2,empirical
