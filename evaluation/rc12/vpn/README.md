# Read-only connectivity for rc12

Run these commands from evaluation/rc12 in a separate checkout. Use local
Docker Desktop with Linux containers, Bash and Python 3. The parent tree
targets a different release. Do not start its Compose services. Keep all
configuration outside Git. No execution client, signing or trading node is
needed for any check.

## Verify the client offline

The launchers select the immutable native image ID from RESULTS.md for the
Docker engine architecture. Compare the local image with the correct receipt
before running. If absent, follow the existing evaluation README and verify
the actual build before changing any image pin. Do not substitute an unrelated
image or run an AMD64 client on Apple silicon. The files bound into Docker
must be readable by UID 65534.

    ./polymarket_readonly/run grammar
    ./polymarket_readonly/run test

With no arguments the launcher runs only network-disabled tests. The synthetic
market includes a protocol version. The loader produces a native BinaryOption.
The REST adapter checks condition and token IDs and pads price and size
precision on each side of QuoteTick without rounding. Tests also cover mismatched
wallets, cursor cycles, incomplete pages, redirects, TLS errors and output redaction.

## Optional standalone VPN

The VPN starts independently. No automatic restart, published ports, host
route changes or location overrides. Use only on permitted networks. Stop on
access restrictions or TLS failures. Never switch locations to work around them.

For Apple silicon, build only this Dockerfile from stdin. On Linux AMD64,
replace both occurrences of arm64 below with amd64.

    docker build --platform linux/arm64 -t rc12-nordvpn:6.2.1-arm64 - < vpn/Dockerfile
    ./vpn/manage selftest

The Dockerfile pins an Ubuntu manifest list and platform-specific package
hashes from NordVPN's signed APT metadata. The upstream 4.5.0 client returned
InvalidKey during initial testing. Use the 6.2.1 protocol command, not the
older technology selector. The portable build recipe needs separate runtime
validation on each target. Keep its image tag unchanged while the VPN runs.

Use a private directory at `$HOME/.config/nautilus-rc12` (or under
`$XDG_CONFIG_HOME` if set). Files must be owned by the current user, mode
0600, regular, non-symlink and at most 4096 bytes. Provide nordvpn.token
as one raw token line, only on the intended machine. Do not source an env
file, put a token on the host command line, or copy a wallet secret.
Login is via container stdin. The NordVPN CLI consumes the token inside
the container. Treat local Docker administrator access as privileged.

    ./vpn/manage up
    ./vpn/manage status
    ./vpn/manage verify
    ./vpn/manage check

Verify checks protected HTTPS egress via NordVPN on default and bound
interfaces. Check explicitly starts a disposable rc12 import and compares
network namespaces. No venue requests occur during those checks.
Run `./vpn/manage down` after stopping clients. The bridge persists.

## Independent reads

Each command below explicitly requests the healthy VPN namespace. No direct
retry occurs on failure. Without --vpn, explicit read modes use Docker's
ordinary bridge even if a VPN container is running.

    ./polymarket_readonly/run --vpn discover
    ./polymarket_readonly/run --vpn identity
    ./polymarket_readonly/run --vpn positions

Discover uses public Gamma metadata, two CLOB books and a native loader
match. It requires no wallet input. A single-pair check is available via
`./polymarket_readonly/run --vpn market` with polymarket-market.json in the
private directory. Supply condition_id and token_id as strings.

For identity and positions supply polymarket-fund.json in the private
directory. Its only fields are profile_address and expected_proxy, both
approved public address strings. A confirmed proxy can be used to look up
its own profile. Match the response against the independent local record.
This tests a public association, not control of a wallet. Do not derive the
expected proxy from the response. The positions check repeats the identity
gate, validates each open position and follows Data API v2 cursors to
completion. A failed check rejects the snapshot. The CLI emits status only.
No balance history, private material or live configuration belongs in Git.
