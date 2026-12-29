# Docker services

## Offline connector verification

From the repository root, build a separate local tag for the same Dockerfile used
by `papertrade` and `ibkr-paper`. The build downloads dependencies. The final
check runs without networking and uses mock transports and client constructors.
It needs no environment files, Gateway, Docker socket mount or trading account.

```bash
docker build -f .docker/nautilus_trader.dockerfile -t nautilus-connectors:check .
docker run --rm --network none nautilus-connectors:check python -I /opt/check_connectors.py
```

Expect four PASS lines for Polymarket and IBKR data and execution factories.
Repeat on each target architecture. This verifies package loading and factory
wiring only. It does not test login, market data subscriptions or order handling.

### Nine offline connector tests

Run these commands in Mac Terminal from the root of the same checkout used
to build `nautilus-connectors:check`. Keep its `uv.lock` and `tests/` at the
matching revision. The commands use Docker Desktop's `desktop-linux` context
and the Linux Python 3.13 runtime. No Compose services or credentials are needed.

**Prepare the verification image once.** Skip this step for an offline rerun
if the matching `nautilus-connectors:verify` image is already local. The build
may download six hash-checked wheels from PyPI. It leaves the runtime tag intact.

```bash
docker --context desktop-linux image inspect nautilus-connectors:check >/dev/null && \
docker --context desktop-linux build --pull=false \
  -f .docker/verify-connectors.dockerfile \
  -t nautilus-connectors:verify .
```

**Run offline.** The image's default command selects the tests. Mount only
`tests/` so Python imports Nautilus from the installed wheel. The read-only
mount includes the recorded Polymarket JSON and IBKR mock fixtures.

```bash
docker --context desktop-linux run --rm \
  --pull=never --network none --read-only \
  --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges \
  --mount "type=bind,src=$PWD/tests,dst=/verify/tests,readonly" \
  nautilus-connectors:verify
```

Require exit code 0 and **9 passed** with no skips. Two cases check Polymarket
book snapshots and fill timestamps. IBKR contributes one futures option
parsing case and six market order conversions. These nine are separate from
the four factory checks above. They do not exercise a running Gateway,
authentication, subscriptions or broker-side order processing.

## Workspace container

Use the `workspace` service as the default development environment. This avoids
host-side dependency drift and keeps Rust, Python, and `uv` tooling inside a
reproducible container.

### Start the full development stack

From the repo root:

```bash
docker compose -f .docker/docker-compose.yml up -d
```

### Open a shell in the workspace container

```bash
docker compose -f .docker/docker-compose.yml exec workspace bash
```

### Run commands inside the workspace container

```bash
docker compose -f .docker/docker-compose.yml exec workspace make install-debug
docker compose -f .docker/docker-compose.yml exec workspace make pytest
docker compose -f .docker/docker-compose.yml exec workspace uv run python -c "import nautilus_trader"
```

## Exchange data runners

The compose stack also includes opt-in public market-data runners for centralized exchanges.
These are intended for local adapter verification and feed inspection, not live trading.

### Run Binance spot data

```bash
docker compose -f .docker/docker-compose.yml --profile exchanges run --rm binance-data
```

Override the default symbol or market type:

```bash
BINANCE_DATA_SYMBOL=ETHUSDT docker compose -f .docker/docker-compose.yml --profile exchanges run --rm binance-data
BINANCE_DATA_ACCOUNT_TYPE=usdt_futures BINANCE_DATA_SYMBOL=BTCUSDT-PERP docker compose -f .docker/docker-compose.yml --profile exchanges run --rm binance-data
```

### Run Kraken spot data

```bash
docker compose -f .docker/docker-compose.yml --profile exchanges run --rm kraken-data
```

Override the default symbol or product type:

```bash
KRAKEN_DATA_SYMBOL=ETH/USD docker compose -f .docker/docker-compose.yml --profile exchanges run --rm kraken-data
KRAKEN_DATA_PRODUCT_TYPE=futures KRAKEN_DATA_SYMBOL=PI_XBTUSD docker compose -f .docker/docker-compose.yml --profile exchanges run --rm kraken-data
```

## Interactive Brokers paper gateway

The IBKR module is part of the Nautilus compose graph. Start the managed paper
gateway with the `ibkr` profile, then run the Nautilus IB connectivity example
against that service.

### Start the paper gateway

```bash
docker compose -f .docker/docker-compose.yml --profile ibkr up -d ib-gateway-paper
```

The gateway API is published to `127.0.0.1:${IBKR_GATEWAY_HOST_PORT:-4002}` on
the host, while Nautilus services inside Compose connect to
`ib-gateway-paper:4004` over the Docker network.

### Run the Nautilus IB paper example

```bash
docker compose -f .docker/docker-compose.yml --profile ibkr run --rm ibkr-paper
```

### Coinbase status

Coinbase is not wired into this local compose file yet. Upstream NautilusTrader has moved further on Coinbase,
but this local fork still does not expose `nautilus_trader.adapters.coinbase` in Python, so a containerized
Coinbase runner here would fail on import.

## Polymarket papertrade

Use the `papertrade` service when you want live Polymarket market data with
execution simulated inside Nautilus. By default, `papertrade` and
`papertrade-daemon` use the normal Docker network and reach Polymarket directly.
Use this default path for deployments where no VPN is required.

These services use a prebuilt Nautilus runner image (built from
`.docker/nautilus_trader.dockerfile`), not the mutable development workspace.

### Run the paper-trading example

```bash
docker compose -f .docker/docker-compose.yml --profile polymarket run --rm papertrade
```

### Run through NordVPN

VPN routing is opt-in. Use the `vpn` profile and the `papertrade-vpn` or
`papertrade-daemon-vpn` services when this machine needs Polymarket traffic to
leave through the `nordvpn` sidecar:

```bash
docker compose -f .docker/docker-compose.yml --profile vpn up -d nordvpn
docker compose -f .docker/docker-compose.yml --profile vpn run --rm papertrade-vpn
```

The VPN services share the `nordvpn` network namespace via
`network_mode: "service:nordvpn"`. The Nautilus runner code is the same; only
the container network path changes.

**5-minute crypto Up/Down (BTC, ETH, …)** — resolves the active round slug
(`btc-updown-5m-{unix}` etc.) from Gamma, then runs the same sandbox **ExecTester**
stack against the **Up** or **Down** token:

```bash
docker compose -f .docker/docker-compose.yml --profile polymarket run --rm papertrade \
  python /workspace/examples/live/polymarket/polymarket_crypto_5m_paper_smoke.py --asset BTC
```

When VPN routing is required, use the matching opt-in service:

```bash
docker compose -f .docker/docker-compose.yml --profile vpn run --rm papertrade-vpn \
  python /workspace/examples/live/polymarket/polymarket_crypto_5m_paper_smoke.py --asset BTC
```

Use `--side down` for the Down leg. Slug helpers for `PolymarketInstrumentProviderConfig.event_slug_builder`
live in `examples/live/polymarket/slug_builders.py` (`build_btc_updown_5m_slugs`, `build_crypto_updown_5m_slugs`).

The default `papertrade` service runs
`examples/live/polymarket/polymarket_paper_tester.py`.

The paper-trading script uses live Polymarket data with sandbox execution, so it
does not submit live venue orders.

Because `papertrade` uses the prebuilt runner image, it does not run
`make install-debug` on every start. Rebuild the image when you need package-
level Nautilus changes reflected in the runner:

```bash
docker compose -f .docker/docker-compose.yml build papertrade
```

The compose file mounts repo-root `outputs/` into `/workspace/outputs` as a
writable path for papertrade and daemon JSONL/report artifacts while keeping the
rest of the `papertrade` repo mount read-only.
The `papertrade` and `papertrade-daemon` services also default to running as
`${UID:-1000}:${GID:-1000}` so generated artifacts stay writable on the host.

## Redis-backed persistence

The compose stack also starts a local `redis` service for Nautilus cache and
message-bus persistence. That gives each papertrade run a durable inspection
surface while the Redis container remains up, which is useful for reviewing
fills, portfolio state, and published stream data after a run.
Papertrade results can therefore be inspected after the runner exits, as long
as the Redis service and its volume remain available.

The default Polymarket papertrade runner uses a stable trader identity
(`PAPER-001`) so each strategy instance can keep its Redis namespace separate.
Each run also gets its own Nautilus instance ID in Redis, so stale sandbox state
is not reloaded into later papertrade sessions. If you run multiple algos, keep
the trader IDs distinct.

### Inspect persisted state

Open a Redis shell:

```bash
docker compose -f .docker/docker-compose.yml exec redis redis-cli
```

List trader-scoped keys and streams:

```bash
SCAN 0 MATCH 'trader-*'
```

Inspect a stream once you have its key:

```bash
XINFO STREAM <stream-key>
XRANGE <stream-key> - +
```

If you want to narrow the scan to one algo, match on the trader ID:

```bash
SCAN 0 MATCH '*PAPER-001*'
```

For a GUI, use Redis Insight to browse the keyspace and stream payloads.

## Polymarket 5m paper-trading daemon

Use the `papertrade-daemon` service when you want the BTC 5-minute paper
workflow to roll from one round to the next until stopped, while persisting
JSONL run output under `outputs/polymarket/runs/`. The default daemon uses the
normal Docker network. Use `papertrade-daemon-vpn` with `--profile vpn` only
when this host needs NordVPN routing.

### Start the daemon

```bash
docker compose -f .docker/docker-compose.yml --profile polymarket up -d papertrade-daemon
```

Start the daemon through NordVPN:

```bash
docker compose -f .docker/docker-compose.yml --profile vpn up -d papertrade-daemon-vpn
```

### Follow daemon logs

```bash
docker compose -f .docker/docker-compose.yml --profile polymarket logs -f papertrade-daemon
```

For the VPN daemon, follow `papertrade-daemon-vpn`.

### Stop the daemon

```bash
docker compose -f .docker/docker-compose.yml --profile polymarket stop papertrade-daemon
```

For the VPN daemon, stop `papertrade-daemon-vpn`.

The daemon defaults to:

- asset `BTC`
- preset set `research`
- output path prefix `outputs/polymarket/runs/`

Override the command when you want bounded smoke runs or a different preset set:

```bash
docker compose -f .docker/docker-compose.yml --profile polymarket run --rm papertrade-daemon \
  python /workspace/examples/live/polymarket/polymarket_crypto_5m_paper_daemon.py \
  --asset BTC \
  --preset-set quant \
  --max-rounds 1
```

### Keep `RESULTS.md` updated

The paper daemon writes JSONL rows continuously. Run the report refresher next
to it when you want `outputs/polymarket/reports/RESULTS.md` and
`summary_latest.json` rebuilt automatically from those JSONL files:

```bash
docker compose -f .docker/docker-compose.yml --profile polymarket up -d crypto-results-reporter
```

The refresher defaults to every 60 seconds. Override it when starting Compose:

```bash
REPORT_REFRESH_INTERVAL_SECONDS=30 docker compose -f .docker/docker-compose.yml --profile polymarket up -d crypto-results-reporter
```

## BTC Microstructure Paper Trading

Isolated microstructure strategy family for BTC 5-minute markets. Uses external
BTC candle data (RSI, momentum, VWAP, SMA crossover) plus Polymarket order book
skew to generate trading signals.

### One-Round Smoke Test

```bash
docker compose -f .docker/docker-compose.yml run --rm papertrade \
  python examples/live/polymarket/polymarket_crypto_5m_microstructure_paper_daemon.py \
    --preset-set microstructure_baseline \
    --max-rounds 1 \
    --output-dir /workspace/outputs
```

### Overnight Daemon

```bash
docker compose -f .docker/docker-compose.yml --profile vpn up -d \
  btc-microstructure-daemon-vpn \
  btc-microstructure-results-reporter
```

### Check Results

```bash
cat outputs/polymarket/reports/BTC_MICROSTRUCTURE_RESULTS.md
```

### View Logs

```bash
docker logs -f nautilus-btc-microstructure-daemon-vpn
```

## Weather Ensemble Paper Strategy

Isolated forecast-driven paper strategy family for Polymarket daily temperature
markets. Writes its own JSONL ledger and markdown report under the weather
ensemble namespace.

### One-Round Smoke Test

```bash
docker compose -f .docker/docker-compose.yml run --rm papertrade \
  python /workspace/examples/live/polymarket/polymarket_weather_ensemble_paper_daemon.py \
    --preset-set weather_ensemble_baseline \
    --max-rounds 1 \
    --output-dir /workspace/outputs
```

### Overnight Daemon

```bash
docker compose -f .docker/docker-compose.yml up -d weather-ensemble-daemon-vpn
```

### Settlement Poller

```bash
docker compose -f .docker/docker-compose.yml up -d weather-ensemble-settlement-vpn
```

### Refresh And Inspect Report

```bash
docker compose -f .docker/docker-compose.yml run --rm papertrade \
  python /workspace/examples/live/polymarket/polymarket_weather_ensemble_reporting.py \
    --report-root /workspace/outputs \
    --report-md /workspace/WEATHER_ENSEMBLE_RESULTS.md

docker compose -f .docker/docker-compose.yml exec workspace bash -lc 'ls -1t outputs/polymarket/weather_ensemble | head'
docker compose -f .docker/docker-compose.yml exec workspace bash -lc 'sed -n "1,220p" WEATHER_ENSEMBLE_RESULTS.md'
```

Generated artifacts:

- `outputs/polymarket/weather_ensemble/weather_ensemble_*.jsonl`
- `outputs/polymarket/weather_ensemble/weather_ensemble_settlement.jsonl`
- `WEATHER_ENSEMBLE_RESULTS.md`

## Postgres (local testing)

Postgres integration tests run on Linux when a Postgres instance is available.

### Start Postgres and init schema

From the repo root:

```bash
make init-services
```

This starts the Postgres container (from this `docker-compose.yml`), waits for it, and applies the schema (`schema/sql/types.sql`, `tables.sql`, `functions.sql`, `partitions.sql`).

Credentials (default): user `nautilus`, password `pass`, database `nautilus`, port `5432`.

### Run Postgres tests

**Python:**

```bash
make test-postgres
```

Requires `make init-services` (or at least `make start-services` then `make init-db`) to have been run first.

**Rust:**

```bash
POSTGRES_HOST=localhost POSTGRES_PORT=5432 POSTGRES_USERNAME=nautilus POSTGRES_PASSWORD=pass POSTGRES_DATABASE=nautilus \
  cargo test -p nautilus-infrastructure --features postgres -- --test-threads=1
```

### Start Postgres only (no schema)

```bash
docker compose -f .docker/docker-compose.yml up -d postgres
```

Then from repo root: `make init-db` to apply the schema.

### Stop / purge

- `make stop-services` — stop containers (data preserved).
- `make purge-services` — stop and remove volumes.
