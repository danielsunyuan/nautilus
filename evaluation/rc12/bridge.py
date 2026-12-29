"""Offline boundary for the fork's strategies. No client, account or transport."""
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

ASSETS = ("BTC", "ETH", "SOL", "XRP", "DOGE", "BNB", "HYPE")


def paper_config(ib):
    """Translate the externally managed Docker paper endpoint into native config."""
    return ib.InteractiveBrokersDataClientConfig(
        host="ib-gateway-paper", port=4004, client_id=1,
        use_regular_trading_hours=True, market_data_type=ib.MarketDataType.DELAYED_FROZEN,
    )


def slugs(asset: str, now: datetime) -> tuple[str, ...]:
    asset = asset.strip().upper()
    if asset not in ASSETS or now.utcoffset() is None:
        raise ValueError("expected supported asset and timezone-aware timestamp")
    start = int(now.timestamp()) // 300 * 300
    return tuple(f"{asset.lower()}-updown-5m-{start + offset}" for offset in (0, 300, -300))


def batches(condition_ids):
    ids = list(dict.fromkeys(condition_ids))
    for i in range(0, len(ids), 100):
        yield ids[i:i + 100]


def _pair(value):
    if isinstance(value, str):
        value = json.loads(value)
    if not isinstance(value, list) or len(value) != 2:
        raise ValueError("expected exactly two outcomes and tokens")
    return value


@dataclass(frozen=True)
class Round:
    condition_id: str
    up: str
    down: str
    end: datetime

    def sides(self):
        return {f"{self.condition_id}-{self.up}.POLYMARKET": "up",
                f"{self.condition_id}-{self.down}.POLYMARKET": "down"}


def current_round(payload, asset: str, now: datetime) -> Round:
    """Accept only the current round. Never infer settlement from discovery data."""
    slug = slugs(asset, now)[0]
    if payload.get("slug") != slug:
        raise ValueError("wrong round or asset")
    flags = {"active": True, "closed": False, "archived": False, "acceptingOrders": True}
    if any(payload.get(k) is not v for k, v in flags.items()):
        raise ValueError("missing or invalid market state")
    condition = payload.get("conditionId")
    if not isinstance(condition, str) or not re.fullmatch(r"0x[0-9a-fA-F]{64}", condition):
        raise ValueError("invalid condition")
    labels = _pair(payload.get("outcomes"))
    tokens = _pair(payload.get("clobTokenIds"))
    aliases = {"yes": "up", "no": "down", "up": "up", "down": "down"}
    sides = {}
    for label, token in zip(labels, tokens, strict=True):
        side = aliases.get(str(label).strip().lower())
        if not side or side in sides or not re.fullmatch(r"[1-9][0-9]{0,77}", str(token)):
            raise ValueError("invalid outcome or token")
        if int(token) >= 2**256 or str(token) in sides.values():
            raise ValueError("invalid or duplicate token")
        sides[side] = str(token)
    start = datetime.fromtimestamp(int(slug.rsplit("-", 1)[1]), UTC)
    return Round(condition, sides["up"], sides["down"], start + timedelta(minutes=5))


def legacy_fee(quantity: Decimal, price: Decimal, rate: Decimal, *, maker: bool):
    """Regression reference only. No assumption about current venue fee schedules."""
    if not all(x.is_finite() for x in (quantity, price, rate)):
        raise ValueError("non-finite fee input")
    if quantity < 0 or rate < 0 or not 0 <= price <= 1:
        raise ValueError("invalid fee input")
    return Decimal(0) if maker else round(quantity * rate * price * (1 - price), 5)


def record_quote(engine, market: Round, tick):
    """Forward a Nautilus quote to the fork's signal engine. No execution path."""
    instrument_id = str(tick.instrument_id)
    side = market.sides().get(instrument_id)
    if side is None:
        raise ValueError("unrelated quote")
    start = market.end - timedelta(minutes=5)
    start_ns = int(start.timestamp()) * 10**9
    if not start_ns <= tick.ts_event < start_ns + 300 * 10**9:
        raise ValueError("quote outside round")
    bid, ask = float(tick.bid_price), float(tick.ask_price)
    bid_size, ask_size = float(tick.bid_size), float(tick.ask_size)
    if not (0 < bid <= ask < 1 and 0 < bid_size < float("inf") and 0 < ask_size < float("inf")):
        raise ValueError("invalid quote")
    now = start + timedelta(microseconds=(tick.ts_event - start_ns) // 1000)
    engine.record_top_of_book(token_id=instrument_id, best_bid=bid, best_ask=ask,
                              best_bid_size=bid_size, best_ask_size=ask_size, now=now)
    return engine.entry_signal(now=now, market_end=market.end, side=side)
