"""Run only from the isolated allowlisted context with python -IBS."""
import sys
import unittest
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock


def deny_io(event, args):
    if event.startswith(("socket.", "subprocess.")) or event == "os.system":
        raise RuntimeError("external I/O disabled")


sys.addaudithook(deny_io)
sys.path.insert(0, str(Path(__file__).resolve().parent))
import bridge
import crypto_5m_strategy_library as crypto
import sentinel_signal_models as sentinel
import sports_strategy_library as sports
import weather_daily_temperature_strategy_library as daily
import weather_ensemble_strategy_library as ensemble

NOW = datetime.fromtimestamp(1800000060, UTC)
MARKET = dict(slug="btc-updown-5m-1800000000", conditionId="0x" + "a" * 64,
              active=True, archived=False, closed=False, acceptingOrders=True,
              outcomes='["Down","Up"]', clobTokenIds=["202", "101"], endDateIso="2000-01-01")
BOOK = dict(bid=0.54, ask=0.55, bid_size=110, ask_size=100)


def engine_for(market):
    return crypto.PolymarketCrypto5mSignalEngine(
        preset=crypto.smoke_test_strategy_presets()[0], token_sides=market.sides(),
    )


class Offline(unittest.TestCase):
    def test_paper_endpoint_mapping(self):
        ib = Mock()
        self.assertIs(bridge.paper_config(ib), ib.InteractiveBrokersDataClientConfig.return_value)
        ib.InteractiveBrokersDataClientConfig.assert_called_once_with(
            host="ib-gateway-paper", port=4004, client_id=1, use_regular_trading_hours=True,
            market_data_type=ib.MarketDataType.DELAYED_FROZEN,
        )
        self.assertEqual(len(ib.mock_calls), 1)

    def test_slug_order(self):
        for asset in bridge.ASSETS:
            self.assertEqual(bridge.slugs(asset, NOW), tuple(
                f"{asset.lower()}-updown-5m-{t}" for t in (1800000000, 1800000300, 1799999700)
            ))

    def test_utc_and_asset_required(self):
        with self.assertRaises(ValueError):
            bridge.slugs("BTC", NOW.replace(tzinfo=None))
        with self.assertRaises(ValueError):
            bridge.slugs("unknown", NOW)

    def test_batch_limit_and_deduplication(self):
        ids = list(range(201))
        self.assertEqual(list(bridge.batches(ids + [5])), [ids[:100], ids[100:200], [200]])

    def test_round_uses_slug_and_aligned_tokens(self):
        market = bridge.current_round(MARKET, "BTC", NOW)
        self.assertEqual(market.end, NOW + timedelta(seconds=240))
        self.assertEqual((market.up, market.down), ("101", "202"))

    def test_reject_bad_markets(self):
        for delta in [dict(active=False), dict(archived=True), dict(closed=True),
                      dict(acceptingOrders=None), dict(conditionId="bad"), dict(slug=""),
                      dict(outcomes=["Up", "Yes"]), dict(clobTokenIds=[1, 1]),
                      dict(clobTokenIds=[1]), dict(clobTokenIds=[1, 2**256])]:
            with self.subTest(delta=delta), self.assertRaises(ValueError):
                bridge.current_round(MARKET | delta, "BTC", NOW)

    def test_boundary(self):
        with self.assertRaises(ValueError):
            bridge.current_round(MARKET, "BTC", NOW + timedelta(seconds=240))

    def test_legacy_fee(self):
        self.assertEqual(bridge.legacy_fee(D(10), D(".5"), D(".02"), maker=False), D(".05"))
        self.assertEqual(bridge.legacy_fee(D(10), D(".5"), D(".02"), maker=True), 0)
        with self.assertRaises(ValueError):
            bridge.legacy_fee(D(10), D("NaN"), D(".02"), maker=False)

    def test_quote_to_crypto_signal_and_close_buffer(self):
        market = bridge.current_round(MARKET, "BTC", NOW)
        engine = engine_for(market)
        tick = SimpleNamespace(instrument_id=market.condition_id + "-101.POLYMARKET",
                               ts_event=1800000060 * 10**9, bid_price=.54, ask_price=.55,
                               bid_size=110, ask_size=100)
        signal = bridge.record_quote(engine, market, tick)
        self.assertEqual((signal.token_id, signal.side, signal.ask_price), (tick.instrument_id, "up", .55))
        # The better price on the opposite outcome must not leak into this quote.
        other = SimpleNamespace(**(vars(tick) | dict(
            instrument_id=market.condition_id + "-202.POLYMARKET", ask_price=.65,
        )))
        self.assertEqual(bridge.record_quote(engine, market, other).side, "down")
        tick.ts_event = 1800000285 * 10**9
        self.assertIsNone(bridge.record_quote(engine, market, tick))
        for change in [dict(ts_event=1800000300 * 10**9), dict(bid_price=.6),
                       dict(instrument_id="other"), dict(ask_size=0)]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                bridge.record_quote(engine, market, SimpleNamespace(**(vars(tick) | change)))

    def test_sports_requires_external_confirmation(self):
        preset = sports.SportsStrategyPreset("mock", "sports_50c", .5, .6, min_clv_edge=.05)
        self.assertFalse(sports.should_enter_sports_market(preset=preset, **BOOK))
        self.assertTrue(sports.should_enter_sports_market(preset=preset, vegas_implied=.65, **BOOK))

    def test_crypto_preset_replay(self):
        market = bridge.current_round(MARKET, "BTC", NOW)
        presets = crypto.research_strategy_presets()
        self.assertEqual(len(presets), 42)
        for preset in presets:
            with self.subTest(preset=preset.name):
                engine = crypto.PolymarketCrypto5mSignalEngine(
                    preset=preset, token_sides=market.sides(),
                )
                for i in range(12):
                    now = NOW + timedelta(seconds=i)
                    engine.record_reference_mid_price(mid_price=100.0 + i, now=now)
                    tick = SimpleNamespace(instrument_id=market.condition_id + "-101.POLYMARKET",
                                           ts_event=int(now.timestamp()) * 10**9,
                                           bid_price=.90, ask_price=.91, bid_size=500, ask_size=50)
                    signal = bridge.record_quote(engine, market, tick)
                    if signal is not None:
                        self.assertEqual((signal.side, signal.ask_price), ("up", .91))
                self.assertIsNone(engine.entry_signal(now=market.end, market_end=market.end))

    def test_named_preset_boundaries(self):
        for presets, evaluate, count in [
            (sports.all_sports_presets(), sports.should_enter_sports_market, 10),
            (daily.daily_temperature_price_arena_presets(), daily.should_enter_temperature_market, 14),
            (ensemble.weather_ensemble_presets(), ensemble.should_enter_weather_ensemble_market, 1),
        ]:
            self.assertEqual(len(presets), count)
            for preset in presets:
                with self.subTest(preset=preset.name):
                    book = BOOK | dict(ask=1.0, bid=.99)
                    self.assertFalse(evaluate(preset=preset, **book))

    def test_io_guard(self):
        for event in ("socket.connect", "subprocess.Popen", "os.system"):
            with self.assertRaises(RuntimeError):
                sys.audit(event)

    def test_weather_support(self):
        preset = daily.WeatherTemperatureStrategyPreset("mock", "50c", .5, .6, mode="support")
        self.assertTrue(daily.should_enter_temperature_market(preset=preset, **BOOK))
        self.assertFalse(daily.should_enter_temperature_market(preset=preset, **(BOOK | dict(bid_size=1))))

    def test_ensemble_depth(self):
        preset = ensemble.WeatherEnsembleStrategyPreset("mock")
        self.assertTrue(ensemble.should_enter_weather_ensemble_market(preset=preset, **BOOK))
        self.assertFalse(ensemble.should_enter_weather_ensemble_market(preset=preset, **(BOOK | dict(ask_size=1))))

    def test_sentinel_validation(self):
        self.assertEqual(sentinel.validate_direction("YES"), "YES")
        with self.assertRaises(ValueError):
            sentinel.validate_direction("maybe")
        with self.assertRaises(ValueError):
            sentinel.validate_relevance_score(1.01)


if __name__ == "__main__":
    unittest.main(verbosity=2)
