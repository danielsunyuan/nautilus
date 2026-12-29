# rc12 evaluation results

29 December 2026. Offline checks only, run from commit `08d1ada93d0c73cb8417e7fd26a732978ac14519`.
No Gateway, account, market data or order was involved.

| | Mac | Atlas |
|---|---|---|
| Platform | linux/arm64 | linux/amd64 |
| Image tag | `nautilus-eval:rc12-arm64-c337b77cc887b5857b5feb3d3db3ba5f` | `nautilus-eval:rc12-amd64-a3fd3f16abe1b29eaa2d031dfde10da4` |
| Image ID | `sha256:f5ce48c2f0fdde7c626af3d8e77eaeefef7bed2c2f5bbc716eb6751764178092` | `sha256:d53f4d4de5399f1bdfbdab76b9dd60d9e630b19bf312094b0a73c0000666d3a0` |
| Wheel SHA-256 | `4452d5c537acb86b5e1f584ec099ad85725024f46e90eec5d309d32688c96441` | `61ecd2b0f2c8b3890532385325b969f7e9ac2d35354f615ed03680b689ec0fb7` |
| Hardening, 14 checks for each platform's pins | 28/28 | 28/28 |
| Strategy checks during build | 16/16 | 16/16 |
| Native checks during build | 4/4 | 4/4 |
| Native checks in the restricted container | 4/4 | 4/4 |
| `check.log` SHA-256 | `8b1a8cc7ad43f989f231970227090bf3e1d29f899bd66ef90e77d910d49dac7f` | `c8562720720901e5ef8ab4f5816fc757199f61149ef3d479066a25fa0acb6a96` |

Artifacts and logs, outside Git:

- Mac: `/Users/duan/Finance/Nasdaqistan-artifacts` (includes a copy of the Atlas logs)
- Atlas: `/home/atlas/Nasdaqistan/artifacts`

## Problem found on the way

The first Atlas build failed. The checkout had been made with a private umask, so
the image's unprivileged user could not read the test files. The runner now sets
fixed modes on the build context, and a test covers it. The failed log is kept as
`check-1-failed-permissions.log`.

## Not established

- Any IBKR or Polymarket connection, data feed or order path.
- The negotiated Gateway protocol. rc12 pins `ibapi` 5.0.0 in its manifest and lock
  file. Its docs still say 4.0.1 and require server protocol 213 or newer.
- Full ports of the five strategy wrappers, backtest or fill parity, current fees.
- Equal timing or performance between the machines. Only outcomes were compared.
