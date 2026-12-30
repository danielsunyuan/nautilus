"""Bounded public REST smoke test, no account inputs."""
import asyncio
import http.client
import json
import re
import ssl
import sys

sys.path.insert(0, "/probe")
import probe
from nautilus_trader.adapters.polymarket import PolymarketDataLoader


async def check():
    conn = http.client.HTTPSConnection("gamma-api.polymarket.com", timeout=7,
                                       context=ssl.create_default_context())
    try:
        conn.request("GET", "/markets/keyset?active=true&closed=false&order=volume24hr"
                     "&ascending=false&limit=12", headers={"Accept": "application/json"})
        response = conn.getresponse()
        probe.require(response.status == 200, f"gamma_http_{response.status}")
        body = response.read(2_000_001)
        probe.require(len(body) <= 2_000_000, "response_too_large")
        markets = probe.decode(body)["markets"]
    finally:
        conn.close()

    for m in markets[:12]:
        if (not m.get("active") or m.get("closed") or not m.get("enableOrderBook")
                or not m.get("clobTokenIds") or not m.get("bestBid") or not m.get("bestAsk")):
            continue
        slug = m["slug"]
        probe.require(re.fullmatch(r"[a-z0-9-]{1,200}", slug), "invalid_slug")
        pair = dict(condition_id=m["conditionId"], token_id=json.loads(m["clobTokenIds"])[0])
        first = probe.quote(pair)
        loader = await PolymarketDataLoader.from_market_slug(slug, token_index=0, timeout_secs=6)
        probe.require(loader.instrument.id == first.instrument_id, "native_mismatch")
        await asyncio.sleep(3)
        second = probe.quote(pair)
        probe.require(second.instrument_id == first.instrument_id, "market_changed")
        probe.require(second.ts_event >= first.ts_event, "timestamp_regression")
        print("native_instrument=matched snapshots=2 advanced=", second.ts_event > first.ts_event)
        return
    raise probe.Reject("no_two_sided_market")


if __name__ == "__main__":
    try:
        asyncio.run(check())
    except probe.Reject as error:
        sys.exit("blocked=" + str(error))
    except Exception as error:
        sys.exit("blocked=" + type(error).__name__)
