"""Exercise the installed connector factories without opening a session."""

from unittest.mock import Mock, patch

import docker
import ibapi
import py_clob_client

from nautilus_trader.adapters.interactive_brokers import factories as ib
from nautilus_trader.adapters.polymarket import factories as poly


def check(factory, config, constructor, transport, transport_key):
    client = factory.create(
        loop=Mock(), name="TEST", config=config, msgbus=Mock(), cache=Mock(), clock=Mock(),
    )
    constructor.assert_called_once()
    if client is not constructor.return_value or constructor.call_args.kwargs[transport_key] is not transport:
        raise RuntimeError(f"Incorrect client wiring in {factory.__name__}")
    print(f"PASS {factory.__name__}")


with (
    patch.object(poly, "get_polymarket_http_client") as http,
    patch.object(poly, "get_polymarket_instrument_provider"),
    patch.object(poly, "PolymarketDataClient") as data,
    patch.object(poly, "PolymarketExecutionClient") as execution,
):
    check(poly.PolymarketLiveDataClientFactory, poly.PolymarketDataClientConfig(),
          data, http.return_value, "http_client")
    config = poly.PolymarketExecClientConfig(api_key="mock", api_secret="mock", passphrase="mock")
    check(poly.PolymarketLiveExecClientFactory, config, execution, http.return_value, "http_client")

with (
    patch.object(ib, "get_cached_ib_client") as gateway,
    patch.object(ib, "get_cached_interactive_brokers_instrument_provider"),
    patch.object(ib, "InteractiveBrokersDataClient") as data,
    patch.object(ib, "InteractiveBrokersExecutionClient") as execution,
):
    paper = dict(ibg_host="ib-gateway-paper", ibg_port=4004)
    check(ib.InteractiveBrokersLiveDataClientFactory, ib.InteractiveBrokersDataClientConfig(**paper),
          data, gateway.return_value, "client")
    config = ib.InteractiveBrokersExecClientConfig(account_id="DU0000000", **paper)
    check(ib.InteractiveBrokersLiveExecClientFactory, config, execution, gateway.return_value, "client")
    for call in gateway.call_args_list:
        if (call.kwargs["host"], call.kwargs["port"]) != ("ib-gateway-paper", 4004):
            raise RuntimeError("Unexpected IB paper endpoint")
