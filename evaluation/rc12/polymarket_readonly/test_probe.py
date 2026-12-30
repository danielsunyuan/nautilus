"""Synthetic data only. The test launcher has no external network."""
import asyncio
import contextlib
import http.server
import io
import json
import sys
import threading
import unittest
from unittest.mock import Mock, patch
from urllib.parse import urlsplit

from nautilus_trader.adapters.polymarket import PolymarketDataLoader
from nautilus_trader.model import BinaryOption, QuoteTick
import probe as p

WALLET = "0x" + "b" * 40
PROFILE = "0x" + "c" * 40
FUND = dict(profile_address=PROFILE, expected_proxy=WALLET)
OK = {"proxyWallet": WALLET.upper().replace("0X", "0x")}
CONDITION = "0x" + "a" * 64
MARKET = dict(condition_id=CONDITION, token_id="101")
ROW = dict(**MARKET, current_size="1.123456", proxy_wallet=WALLET, status="OPEN")
BOOK = dict(market=CONDITION, asset_id="101", timestamp="1782753357257",
            bids=[dict(price="0.48", size="20"), dict(price="0.49", size="4")],
            asks=[dict(price="0.56", size="15"), dict(price="0.54", size="1.25")])


def page(*rows, cursor=None):
    return dict(data=list(rows), pagination=dict(next_cursor=cursor, has_more=cursor is not None))


class Market(unittest.TestCase):
    def test_native_loader_and_book(self):
        gamma = dict(id="1", slug="fixture", version="v1", conditionId=CONDITION,
                     clobTokenIds='["101","102"]', outcomes='["Up","Down"]',
                     question="Example?", endDate="2026-12-31T00:00:00Z", active=True,
                     closed=False, orderPriceMinTickSize=0.01, orderMinSize=5, negRisk=False)
        clob = dict(version="v1", condition_id=CONDITION, active=True, closed=False,
                    archived=False, accepting_orders=True, enable_order_book=True,
                    minimum_tick_size=0.01, minimum_order_size=5, question="Example?",
                    market_slug="fixture", end_date_iso=gamma["endDate"], neg_risk=False,
                    description="fixture", tokens=[
                        dict(token_id=t, outcome=o, price=0.5, winner=False)
                        for t, o in zip(("101", "102"), ("Up", "Down"))])
        responses = {"/markets/slug/fixture": gamma, "/markets/keyset": {"markets": [gamma]},
                     "/markets/" + CONDITION: clob}
        seen = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                path = urlsplit(self.path).path
                seen.append(path)
                if path not in responses:
                    return self.send_error(404)
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(responses[path]).encode())

        with http.server.HTTPServer(("127.0.0.1", 0), Handler) as server:
            url = f"http://127.0.0.1:{server.server_port}"

            async def load():
                return await PolymarketDataLoader.from_market_slug(
                    "fixture", base_url_http=url, base_url_gamma=url,
                    base_url_data_api=url, timeout_secs=2)

            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                loader = asyncio.run(load())
            finally:
                server.shutdown()
                thread.join()
        self.assertCountEqual(seen, responses.keys())
        self.assertIsInstance(loader.instrument, BinaryOption)
        fetch = Mock(return_value=BOOK)
        tick = p.quote(MARKET, fetch)
        fetch.assert_called_once_with("book", token_id="101")
        self.assertIsInstance(tick, QuoteTick)
        self.assertEqual(tick.instrument_id, loader.instrument.id)
        self.assertEqual(tick.ts_event, 1782753357257000000)
        self.assertEqual(tuple(map(str, (tick.bid_price, tick.ask_price, tick.bid_size,
                                         tick.ask_size))), ("0.49", "0.54", "4.00", "1.25"))

    def test_mixed_price_precision(self):
        book = BOOK | {"asks": [dict(price="0.501", size="0.001")]}
        tick = p.quote(MARKET, Mock(return_value=book))
        self.assertEqual((str(tick.bid_price), str(tick.ask_price)), ("0.490", "0.501"))
        self.assertEqual((str(tick.bid_size), str(tick.ask_size)), ("4.000", "0.001"))

    def test_bad_books(self):
        for change in [dict(asset_id="102"), dict(market="0x" + "d"*64), dict(bids=[]),
                       dict(asks=[dict(price="0.47", size="1")]), dict(timestamp="1"),
                       dict(bids=[dict(price="NaN", size="1")]),
                       dict(asks=[dict(price="0.70", size="0")])]:
            with self.subTest(change=change), self.assertRaises(p.Reject):
                p.quote(MARKET, Mock(return_value=BOOK | change))


class Identity(unittest.TestCase):
    def test_independent_profile(self):
        get = Mock(return_value=OK)
        self.assertEqual(p.profile(FUND, get), WALLET)
        get.assert_called_once_with("profile", address=PROFILE)

    def test_wrong_or_absent_profile_stops_before_positions(self):
        for result in [None, {}, {"proxyWallet": PROFILE}, {"proxyWallet": None}]:
            get = Mock(return_value=result)
            with self.assertRaises(p.Reject):
                p.holdings(FUND, get)
            self.assertEqual(get.call_count, 1)

    def test_fail_before_http(self):
        for config in [{}, FUND | {"extra": "dummy"}, FUND | {"expected_proxy": "0x0"}]:
            get = Mock()
            with self.assertRaises(p.Reject):
                p.holdings(config, get)
            get.assert_not_called()


class Positions(unittest.TestCase):
    def test_two_pages(self):
        get = Mock(side_effect=[OK, page(ROW, cursor="abc+/="), page(ROW | {"token_id": "102"})])
        rows = p.holdings(FUND, get)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0].instrument_id, p.quote(MARKET, Mock(return_value=BOOK)).instrument_id)
        self.assertEqual(str(rows[0].size), "1.123456")
        get.assert_called_with("positions", user=WALLET, status="OPEN", limit=100, cursor="abc+/=")

    def test_empty_after_profile(self):
        self.assertEqual(p.holdings(FUND, Mock(side_effect=[OK, page()])), ())

    def test_mixed_wallet_on_second_page(self):
        with self.assertRaisesRegex(p.Reject, "position_wallet_mismatch"):
            p.holdings(FUND, Mock(side_effect=[
                OK, page(ROW, cursor="a"), page(ROW | {"proxy_wallet": PROFILE})]))

    def test_reject_invalid_snapshot(self):
        for result in [[ROW], {"data": []}, page(ROW, ROW), page(ROW | {"status": "CLOSED"}),
                       page(ROW | {"current_size": "-1"}), page(ROW | {"token_id": 101}),
                       {"data": [], "pagination": {"has_more": True, "next_cursor": None}}]:
            with self.assertRaises(p.Reject):
                p.holdings(FUND, Mock(side_effect=[OK, result]))

    def test_cursor_cycle_and_limit(self):
        for pages in [[page(cursor="x")]*2, [page(cursor=str(i)) for i in range(10)]]:
            with self.assertRaises(p.Reject):
                p.holdings(FUND, Mock(side_effect=[OK, *pages]))


class Transport(unittest.TestCase):
    @patch("probe.http.client.HTTPSConnection")
    def test_wire_contract(self, connect):
        conn = connect.return_value
        response = conn.getresponse.return_value
        response.status = 200
        response.headers.get_content_type.return_value = "application/json"
        response.read.side_effect = [json.dumps(x).encode() for x in [OK, page(ROW), BOOK]]
        p.holdings(FUND)
        p.quote(MARKET)
        self.assertEqual([c.args[0] for c in connect.call_args_list],
                         ["gamma-api.polymarket.com", "data-api.polymarket.com", "clob.polymarket.com"])
        for call, path in zip(conn.request.call_args_list, [
                "/public-profile?address=" + PROFILE,
                "/v2/positions?user=" + WALLET + "&limit=100&status=OPEN", "/book?token_id=101"], strict=True):
            self.assertEqual(call.args, ("GET", path))
            self.assertEqual(call.kwargs, {"headers": {"Accept": "application/json"}})

    @patch("probe.http.client.HTTPSConnection")
    def test_no_redirect_or_retry(self, connect):
        conn = connect.return_value
        conn.getresponse.return_value.status = 302
        with self.assertRaisesRegex(p.Reject, "profile_http_302"):
            p.holdings(FUND)
        self.assertEqual(conn.request.call_count, 1)

    @patch("probe.http.client.HTTPSConnection")
    def test_tls_failure_stops(self, connect):
        error = p.ssl.SSLCertVerificationError("synthetic")
        error.verify_code = 62
        conn = connect.return_value
        conn.request.side_effect = error
        with self.assertRaisesRegex(p.Reject, "^profile_cert_error_62$"):
            p.holdings(FUND)
        self.assertEqual(conn.request.call_count, 1)

    def test_cli_redaction(self):
        for payload in [json.dumps(FUND), PROFILE]:
            stream = io.TextIOWrapper(io.BytesIO(payload.encode()))
            out = io.StringIO()
            with patch.object(sys, "stdin", stream), patch.object(sys, "argv", ["probe", "identity"]), \
                 patch("probe.http.client.HTTPSConnection", side_effect=OSError(WALLET)), \
                 contextlib.redirect_stdout(out), contextlib.redirect_stderr(out), self.assertRaises(SystemExit):
                p.cli()
            self.assertNotIn(WALLET, out.getvalue())
            self.assertNotIn(PROFILE, out.getvalue())
            self.assertTrue(out.getvalue().startswith("blocked="))


if __name__ == "__main__":
    unittest.main(verbosity=2)
