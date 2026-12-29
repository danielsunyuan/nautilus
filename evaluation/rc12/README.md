# Nautilus 2.0.0rc12 offline evaluation

This directory is a separate application against the published wheel. The parent
source tree still builds 1.x. Keep it off the Python import path. Do not use the
parent Compose services, legacy wheels, old lockfile or account configuration.

## Reproduce the independent checks

From the repository root, stage only the candidate and six selected modules
from Git commit `e8b60a2c54efe00c94501de3deefcaddc9712a96`. This requires that
Git object locally. The sports odds helper is stripped down to its pure predicate.
The staging script prints the scratch directory and leaves it for inspection.

```sh
ctx=$(sh evaluation/rc12/stage) || exit 1
py=$(command -v python3) || exit 1
(cd "$ctx" && /usr/bin/env -i "$py" -IBS test_offline.py)
```

Requires Python 3.11+ with the standard library. No packages or services needed.
The empty environment, isolated Python startup and Python audit hook reduce
accidental I/O. The hook is not OS-level network isolation. The 16 checks
are independent of the earlier legacy Docker tests. When finished, remove
only the scratch directory created by this invocation.

## Mac ARM64 native gate

The target is Linux ARM64, CPython 3.13.18 in Debian Bookworm. Pins come from
[Docker official image metadata](https://github.com/docker-library/repo-info/blob/master/repos/python/remote/3.13-slim-bookworm.md)
for library/python:3.13-slim-bookworm. The script uses the platform manifest
digest, not the rolling tag or the multi-architecture index.

- ARM64/v8 manifest `sha256:251373b7c475f5f42f495b820558fab766b6fda7965d759d25db2f27ebbcc617`
- Image config `sha256:a39364cda98a913d543afff8ba0ac39a95dda1319a292fd937a31edfa543c9aa`
- [PyPI rc12](https://pypi.org/project/nautilus-trader/2.0.0rc12/#files) wheel `nautilus_trader-2.0.0rc12-cp313-cp313-manylinux_2_34_aarch64.whl`
- Wheel SHA-256 `4452d5c537acb86b5e1f584ec099ad85725024f46e90eec5d309d32688c96441`

The [published source manifest](https://github.com/nautechsystems/nautilus_trader/blob/4d66d0eaa2b7fb492e3684e8d38fb411f93bec9e/python/pyproject.toml)
and [matching upstream lock](https://github.com/nautechsystems/nautilus_trader/blob/4d66d0eaa2b7fb492e3684e8d38fb411f93bec9e/python/uv.lock)
declare no mandatory Python dependencies for the wheel. The standard-library
evaluation uses no visualization extras, upstream development tools or legacy
connector packages. This is a metadata review. Binary linkage, runtime imports
and Docker checks are pending. The lock is ARM64-specific.

### Hardened Mac launcher

Use the independent launcher digest from the review. An edited checkout and
its own README alone cannot establish trust. From the candidate root, the
following verifies the launcher and checks the inputs without a Docker call.
The second command runs the hardening suite using local synthetic fixtures.

```sh
(
  set -eu
  cd evaluation/rc12
  printf '%s  arm64\n' 699f3f0e95f4521e6d932490de3699d4157967163d884349b9c858308efe9dd1 |
    /usr/bin/env -i PATH=/usr/bin:/bin HOME=/nonexistent /usr/bin/shasum -a 256 -c -
  /usr/bin/env -i PATH=/usr/bin:/bin HOME=/nonexistent /bin/sh arm64 review
  /usr/bin/env -i PATH=/usr/bin:/bin HOME=/nonexistent /usr/bin/python3 -IBS test_arm64.py
)
```

For the approved full evaluation on this Mac with Docker Desktop running,
use a fresh Terminal in the candidate root. Stop on any denied access. Do
not enable permissions, sign in or change network settings to complete it.

```sh
(
  set -eu
  cd evaluation/rc12
  printf '%s  arm64\n' 699f3f0e95f4521e6d932490de3699d4157967163d884349b9c858308efe9dd1 |
    /usr/bin/env -i PATH=/usr/bin:/bin HOME=/nonexistent /usr/bin/shasum -a 256 -c -
  /usr/bin/env -i PATH=/usr/bin:/bin HOME=/nonexistent /bin/sh arm64 run
)
```

- The launcher checks the runner's SHA-256. The runner checks six local
  inputs, ten staged files (including the extracted sports helper), the
  exact context inventory, and the lock and wheel bytes before build.
  After source changes, review the diff and update the corresponding pins,
  runner hash and launcher hash before authorizing a new run.
- A private temporary HOME, Docker config with an anonymous auth entry,
  restricted PATH and fresh Buildx state exclude user credential stores,
  shell proxy variables and custom builders. No Docker login or settings
  change. The desktop daemon retains its own system-level configuration.
- Only this user's local `/Users/duan/.docker/run/docker.sock` is used.
  Before either download, require a Linux ARM64 server and one running local
  node on Buildx's built-in default docker driver. No builder bootstrap.
  Unrecognized inspect output fails closed.
- Fetch public PyPI JSON and the one selected HTTPS wheel with curl,
  without redirects, then pull the pinned platform manifest. Verify the
  returned architecture, image identity and repository digest. No host pip.
  The wheel and image pull have 300-second limits each. The build client
  has a 600-second deadline. BuildKit may still query registry metadata.
  RUN instructions have networking disabled. Both test stages use a
  120-second timeout plus 5 seconds for termination.
- Build by image ID with no tag, checking a random 128-bit candidate tag
  before build and again before tagging. Docker's final check and assignment
  are separate operations. Run the returned ID with no network or mounts
  from the host, an empty Python environment and read-only root. Limits
  include 2 CPUs, 1 GiB RAM, 128 PIDs and 64 MiB of temporary storage.
  These runtime limits do not cap the entire Docker daemon or builder.
- Temporary control files and build context are removed on ordinary exit.
  The verified wheel directory, pulled base, build cache and loaded image
  can persist even after a late failure. A second tag collision leaves the
  loaded image untagged. CLI timeouts do not guarantee daemon-side cleanup.
  Retain the printed ID, tag and artifact path. Remove only resources
  confirmed to belong to this run, never prune shared Docker storage.

For separate phases, replace `run` with `fetch /absolute/empty/private/dir`
or `check /absolute/private/dir` using the verified wheel directory.
Each phase checks the builder independently. The check phase does not
explicitly pull or fetch anything.

The image runs both suites during build. The entrypoint reruns four native
checks with an empty environment. They probe the IBKR paper config and factory
constructors, Polymarket config and factories, a synthetic native QuoteTick
through the crypto signal engine, and eight rc12 equivalents of legacy wrapper imports.
The Polymarket instrument is model.BinaryOption. The test also checks its id,
make_qty and make_price interface. Never substitute legacy bindings to make a check pass.

## Port scope and remaining work

- The fork contains 62 Python modules under examples/live/polymarket. A textual
  audit found 13 with adapter references, eight with sandbox references, seven
  using fee_model_path and six referencing py_clob_client. Counts overlap.
- Crypto uses slug-based UTC timing, strict current-round flags, instrument ID
  mapping, aligned outcomes and quote-side isolation. The original discovery
  allowed some missing flags. Validate the stricter policy and instrument format
  against approved fixtures. Batching preserves first occurrence and caps at 100.
  No fetcher, paging loop, reference feed or settlement logic runs here.
- The suite exercises 42 research presets and 25 sports and weather presets,
  plus Sentinel validation. These are synthetic decision checks. They provide
  no evidence of profitability, fill parity or compatibility of the five runtime
  wrappers. The ensemble wrapper can fall back to stand-ins on import failure.
  Check actual native imports before porting node, subscription and cache hooks.
- Legacy fees are a decimal regression reference only. Compare current fees,
  collateral and rounding before integrating a simulator. Leave the old sandbox
  and kernel changes out of this image.
- IBKR retains the external paper endpoint ib-gateway-paper:4004, client ID 1,
  regular hours and delayed-frozen data. Verify available
  client ID, port mapping and Gateway protocol >=213 separately. No Gateway,
  credentials, execution client, subscription or order is needed for this suite.
- Keep live/exit scripts, collectors, account workflows and execution disabled.
  Keep the old checkout, its caches, strategies and Docker tags for rollback.
  Discarding this separate candidate leaves the legacy default unchanged.
