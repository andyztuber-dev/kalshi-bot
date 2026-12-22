"""Per-process pacing and bounded retry only for public market-data GETs."""
import asyncio
import random
import time
import weakref
from email.utils import parsedate_to_datetime

_locks=weakref.WeakKeyDictionary()
_next={}


def delay(header,attempt):
    floor=1.0*2**attempt+random.uniform(0,.25)
    try:
        return max(floor,float(header))
    except (TypeError,ValueError):
        try:
            return max(floor,parsedate_to_datetime(header).timestamp()-time.time())
        except (TypeError,ValueError,AttributeError,OverflowError):
            return floor


async def get(client,url,*,group,**kwargs):
    loop=asyncio.get_running_loop()
    lock=_locks.setdefault(loop,{}).setdefault(group,asyncio.Lock())
    for attempt in range(3):
        async with lock:
            pause=_next.get(group,0)-time.monotonic()
            if pause>8:
                raise TimeoutError("market-data cooldown")
            if pause>0:
                await asyncio.sleep(pause)
            _next[group]=time.monotonic()+(.4 if group=="kalshi" else .22)
            r=await client.get(url,**kwargs)
            if r.status_code!=429:
                return r
            backoff=delay(r.headers.get('Retry-After'),attempt)
            _next[group]=time.monotonic()+backoff
            if backoff>8 or attempt==2:
                return r
