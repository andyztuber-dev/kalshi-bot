"""Unauthenticated GET requests only. No account, trading or contract data."""
import httpx

from backend.btcmarket.coinbase_windows import PUBLIC, candles


async def book(client):
    r = await client.get(PUBLIC+"/product_book",params={"product_id":"BTC-USD","limit":10})
    r.raise_for_status()
    return r.json()


def client():
    return httpx.AsyncClient(timeout=httpx.Timeout(7.0,connect=4.0),
                             limits=httpx.Limits(max_connections=4,max_keepalive_connections=3))
