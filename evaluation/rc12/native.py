"""Native acceptance gates for the candidate image only. No node or clients."""
import sys
import unittest
from importlib import import_module
from importlib.metadata import version
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_offline import MARKET, NOW, bridge, engine_for

if sys.version_info[:2] != (3, 13) or version("nautilus_trader") != "2.0.0rc12":
    raise SystemExit("requires CPython 3.13 and NautilusTrader 2.0.0rc12")


class Native(unittest.TestCase):
    def test_ib_paper_config(self):
        from nautilus_trader.adapters import interactive_brokers as ib

        cfg = bridge.paper_config(ib)
        self.assertEqual((cfg.host, cfg.port, cfg.client_id), ("ib-gateway-paper", 4004, 1))
        self.assertTrue(cfg.use_regular_trading_hours)
        self.assertEqual(cfg.market_data_type, ib.MarketDataType.DELAYED_FROZEN)
        self.assertIsNotNone(ib.InteractiveBrokersDataClientFactory())
        self.assertIsNotNone(ib.InteractiveBrokersExecutionClientFactory())

    def test_poly_bindings(self):
        from nautilus_trader.adapters import polymarket as poly

        self.assertIsNotNone(poly.PolymarketDataClientConfig())
        # Check exports before attempting any client creation. No execution config.
        for role in ("Data", "Exec"):
            matches = [name for name in dir(poly) if name.startswith("Polymarket")
                       and role in name and name.endswith("ClientFactory")]
            self.assertEqual(len(matches), 1, matches)
            self.assertIsNotNone(getattr(poly, matches[0])())

    def test_quote_signal(self):
        from nautilus_trader.model import InstrumentId, Price, Quantity, QuoteTick

        market = bridge.current_round(MARKET, "BTC", NOW)
        ns = int(NOW.timestamp()) * 10**9
        tick = QuoteTick(
            instrument_id=InstrumentId.from_str(f"{market.condition_id}-{market.up}.POLYMARKET"),
            bid_price=Price.from_str("0.54"), ask_price=Price.from_str("0.55"),
            bid_size=Quantity.from_str("110"), ask_size=Quantity.from_str("100"),
            ts_event=ns, ts_init=ns,
        )
        self.assertEqual(bridge.record_quote(engine_for(market), market, tick).side, "up")

    def test_wrapper_import_contract(self):
        # rc12 equivalents of the imports in the five fork strategy wrappers, without importing wrappers
        # whose compatibility shims would hide missing native symbols.
        for module, name in [
            ("config", "StrategyConfig"), ("core.datetime", "unix_nanos_to_dt"),
            ("model", "DataType"), ("model", "QuoteTick"),
            ("model", "OrderSide"), ("model", "InstrumentId"),
            ("model", "BinaryOption"), ("trading", "Strategy"),
        ]:
            with self.subTest(module=module, name=name):
                symbol = getattr(import_module("nautilus_trader." + module), name)
                self.assertIsNotNone(symbol)
                if name == "BinaryOption":
                    # PolymarketDataLoader.instrument returns this concrete rc12 type.
                    self.assertTrue(hasattr(symbol, "id"))
                    self.assertTrue(callable(symbol.make_qty))
                    self.assertTrue(callable(symbol.make_price))


if __name__ == "__main__":
    unittest.main(verbosity=2)
