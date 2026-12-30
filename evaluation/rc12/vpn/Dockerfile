FROM ubuntu:22.04@sha256:f8094bc50f643efc04935a4bc01e4050c7e117cfaefc6653c8215aa876f7762f
RUN set -eu; arch=$(dpkg --print-architecture); \
    case "$arch" in \
        arm64) digest=901ae348cc4260701838d445f872647efa6289a6521605e9075a0f78f8e1f5a4 ;; \
        amd64) digest=9d9068f3c83d839597b724b6b93359f0ae06e75df600f1cd601c2fe028cb173e ;; \
        *) exit 1 ;; \
    esac; apt-get update; \
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends bash ca-certificates curl iproute2 iptables procps; \
    cd /tmp; curl -fsS --max-time 180 https://repo.nordvpn.com/deb/nordvpn/debian/pool/main/n/nordvpn/nordvpn_6.2.1_${arch}.deb -o nordvpn.deb; \
    echo "$digest  nordvpn.deb" | sha256sum -c -; \
    DEBIAN_FRONTEND=noninteractive apt-get install --no-install-recommends -y ./nordvpn.deb; \
    rm -f /tmp/nordvpn.deb; apt-get clean; test -x /etc/init.d/nordvpn; nordvpn --version
ENTRYPOINT ["/bin/sh","-c","/etc/init.d/nordvpn start >/dev/null 2>&1 && exec sleep infinity"]
