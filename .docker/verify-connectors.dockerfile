# Use the locally built runtime. Do not rebuild Nautilus or copy the source tree.
FROM nautilus-connectors:check
WORKDIR /verify

# Linux / Python 3.13 subset of the test group, including pytest's dependencies.
RUN --mount=type=bind,source=uv.lock,target=/tmp/uv.lock,ro python - <<'PY'
import re
import subprocess
import sys
import tomllib
from pathlib import Path

if sys.platform != "linux" or sys.version_info[:2] != (3, 13):
    raise RuntimeError("Review the locked test dependencies for this platform")

packages = tomllib.loads(Path("/tmp/uv.lock").read_text())["package"]
requirements = []
for name in ("pytest", "pytest-asyncio", "pytest-mock", "iniconfig", "packaging", "pluggy"):
    package, = (p for p in packages if p["name"] == name)
    wheel, = (w for w in package["wheels"] if w["url"].endswith("-py3-none-any.whl"))
    url, digest = wheel["url"], wheel["hash"]
    if not url.startswith("https://files.pythonhosted.org/packages/") or not re.fullmatch("sha256:[0-9a-f]{64}", digest):
        raise ValueError(f"Unexpected wheel source or digest for {name}")
    requirements.append(f"{name} @ {url} --hash={digest}")

pip = [sys.executable, "-m", "pip", "--isolated", "--disable-pip-version-check"]
path = Path("/tmp/connector-test-requirements.txt")
path.write_text("\n".join(requirements) + "\n")
subprocess.run(pip + [
    "install", "--no-index", "--no-deps", "--only-binary=:all:", "--require-hashes",
    "--no-cache-dir", "-r", str(path),
], check=True)
path.unlink()
PY

RUN --network=none python -m pip --isolated --disable-pip-version-check check

# Mount only the matching tests/ directory, read-only, at /verify/tests.
ENV PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
CMD ["python", "-B", "-m", "pytest", "-v", "-ra", "-p", "no:cacheprovider", \
     "-p", "pytest_asyncio.plugin", "-p", "pytest_mock.plugin", "--asyncio-mode=strict", \
     "tests/integration_tests/adapters/polymarket/test_parsing.py::test_parse_order_book_snapshots", \
     "tests/integration_tests/adapters/polymarket/test_parsing.py::test_parse_user_trade_to_fill_report_ts_event", \
     "tests/integration_tests/adapters/interactive_brokers/test_parsing.py::test_parse_instrument_future_option", \
     "tests/integration_tests/adapters/interactive_brokers/test_execution_order_transform.py::test_transform_order_to_ib_order_market"]
