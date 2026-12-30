"""Public, GET-only Polymarket snapshots. No account mutation or execution client."""
import http.client
import json
import re
import ssl
import sys
import time
from dataclasses import dataclass
from decimal import Decimal
from importlib.metadata import version
from urllib.parse import urlencode

from nautilus_trader.model import InstrumentId, Price, Quantity, QuoteTick


class Reject(Exception):
    """Only static diagnostics or numeric HTTP status codes may cross the CLI."""


def require(value, reason):
    if not value:
        raise Reject(reason)


def unique(pairs):
    result = {}
    for k, v in pairs:
        require(k not in result, "duplicate_json_key")
        result[k] = v
    return result


def decode(blob):
    return json.loads(blob, parse_float=Decimal, object_pairs_hook=unique)


def address(raw):
    require(isinstance(raw, str) and re.fullmatch(r"0x[a-fA-F0-9]{40}", raw)
            and int(raw, 16), "invalid_address")
    return raw.lower()


def instrument(condition, token):
    require(isinstance(condition, str) and re.fullmatch(r"0x[a-fA-F0-9]{64}", condition)
            and int(condition, 16), "invalid_condition")
    require(isinstance(token, str) and re.fullmatch(r"[1-9][0-9]{0,77}", token)
            and int(token) < 2**256, "invalid_token")
    return InstrumentId.from_str(f"{condition.lower()}-{token}.POLYMARKET")


def positive(value):
    require(type(value) in (str, Decimal, int) and
            re.fullmatch(r"[0-9]{1,18}(\.[0-9]{1,16})?", str(value)), "invalid_decimal")
    n = Decimal(value)
    require(n > 0, "nonpositive_value")
    return n


def quantity(value):
    amount = positive(value)
    q = Quantity.from_str(str(amount))
    require(Decimal(str(q)) == amount, "quantity_precision")
    return q


def get_json(resource, **params):
    # No URL input, redirects, retries, cookies, wallet or auth headers.
    host, path = {
        "profile": ("gamma-api.polymarket.com", "/public-profile"),
        "positions": ("data-api.polymarket.com", "/v2/positions"),
        "book": ("clob.polymarket.com", "/book"),
    }[resource]
    conn = None
    try:
        conn = http.client.HTTPSConnection(host, timeout=6, context=ssl.create_default_context())
        conn.request("GET", path + "?" + urlencode(params), headers={"Accept": "application/json"})
        response = conn.getresponse()
        require(response.status == 200, f"{resource}_http_{response.status}")
        require(response.headers.get_content_type() == "application/json", "expected_json")
        body = response.read(2_000_001)
        require(len(body) <= 2_000_000, "response_too_large")
        return decode(body)
    except ssl.SSLCertVerificationError as exc:
        raise Reject(f"{resource}_cert_error_{exc.verify_code}") from None
    except (OSError, http.client.HTTPException):
        raise Reject(f"{resource}_transport_error") from None
    finally:
        if conn is not None:
            conn.close()


@dataclass(frozen=True, repr=False)
class Holding:
    instrument_id: InstrumentId
    size: Quantity


def profile(config, get=get_json):
    require(isinstance(config, dict) and set(config) == {"profile_address", "expected_proxy"},
            "account_mapping_required")
    lookup = address(config["profile_address"])
    expected = address(config["expected_proxy"])
    result = get("profile", address=lookup)
    require(isinstance(result, dict) and address(result.get("proxyWallet")) == expected,
            "profile_mismatch")
    return expected


def holdings(config, get=get_json, *, matched=None):
    proxy = profile(config, get)
    if matched:
        matched()
    rows = {}
    cursors = set()
    args = dict(user=proxy, limit=100, status="OPEN")
    for _ in range(10):
        page = get("positions", **args)
        require(isinstance(page, dict) and isinstance(page.get("data"), list)
                and len(page["data"]) <= 100, "invalid_v2_data")
        for row in page["data"]:
            require(address(row["proxy_wallet"]) == proxy, "position_wallet_mismatch")
            require(row["status"] == "OPEN", "unexpected_status")
            iid = instrument(row["condition_id"], row["token_id"])
            require(iid not in rows, "duplicate_position")
            rows[iid] = Holding(iid, quantity(row["current_size"]))
        meta = page.get("pagination")
        require(isinstance(meta, dict) and "next_cursor" in meta, "pagination_missing")
        cursor = meta["next_cursor"]
        more = cursor is not None
        require(meta.get("has_more", more) is more, "inconsistent_pagination")
        if cursor is None:
            return tuple(rows.values())
        require(isinstance(cursor, str) and 0 < len(cursor) <= 4096
                and cursor not in cursors, "invalid_cursor")
        cursors.add(cursor)
        args["cursor"] = cursor
    raise Reject("incomplete_page_limit")


def quote(config, get=get_json):
    require(isinstance(config, dict) and set(config) == {"condition_id", "token_id"},
            "market_mapping_required")
    iid = instrument(config["condition_id"], config["token_id"])
    book = get("book", token_id=config["token_id"])
    now = time.time_ns()
    require(instrument(book["market"], book["asset_id"]) == iid, "book_mismatch")
    require(re.fullmatch("[0-9]{13}", str(book["timestamp"])), "invalid_timestamp")
    event_ns = int(book["timestamp"]) * 1_000_000

    def best(levels, select):
        require(isinstance(levels, list) and levels, "missing_side")
        prices = {}
        for level in levels:
            p = positive(level["price"])
            require(p < 1 and p not in prices, "invalid_price")
            prices[p] = quantity(level["size"])
        p = select(prices)
        price = Price.from_str(str(p))
        require(Decimal(str(price)) == p, "price_precision")
        return price, prices[p]

    bid, bs = best(book["bids"], max)
    ask, az = best(book["asks"], min)
    require(bid < ask, "crossed_or_locked")
    # rc12 requires both sides to use equal precision. Pad with zeros only.
    def align(a, b, kind):
        places = max(a.precision, b.precision)
        return tuple(kind.from_str(format(Decimal(str(x)), f".{places}f")) for x in (a, b))

    bid, ask = align(bid, ask, Price)
    bs, az = align(bs, az, Quantity)
    return QuoteTick(iid, bid, ask, bs, az, event_ns, now)


def main():
    require(version("nautilus_trader") == "2.0.0rc12", "wrong_wheel")
    require(len(sys.argv) == 2, "mode_required")
    mode = sys.argv[1]
    blob = sys.stdin.buffer.read(4097)
    require(0 < len(blob) <= 4096, "missing_or_oversize_input")
    config = decode(blob)
    if mode == "market":
        quote(config)
        print("market=quote_ingested")
    elif mode == "identity":
        profile(config)
        print("identity=public_profile_match")
    elif mode == "positions":
        holdings(config, matched=lambda: print("identity=public_profile_match", flush=True))
        print("open_positions=snapshot_validated")
    else:
        raise Reject("invalid_mode")


def cli():
    try:
        main()
    except Reject as error:
        print("blocked=" + str(error))
        sys.exit(2)
    except Exception:
        print("blocked=invalid_input_or_response")
        sys.exit(2)


if __name__ == "__main__":
    cli()
