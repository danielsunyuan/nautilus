# Supply a reviewed local python:3.13-slim-bookworm digest and local wheels/.
ARG BASE
FROM ${BASE}
WORKDIR /opt/evaluation
RUN --network=none --mount=type=bind,source=wheels,target=/wheels,ro \
    python -IBS -c 'import sys; assert sys.version_info[:3] == (3, 13, 18)' && \
    timeout -k 5s 180s python -I -m pip --isolated --disable-pip-version-check install \
    --no-index --no-cache-dir --only-binary=:all: --require-hashes \
    --find-links=/wheels -r /wheels/requirements.lock && \
    timeout -k 5s 30s python -I -m pip --isolated --disable-pip-version-check check
COPY *.py ./
USER 65534:65534
RUN --network=none /usr/bin/env -i /usr/bin/timeout -k 5s 120s /usr/local/bin/python -IBS test_offline.py
RUN --network=none /usr/bin/env -i /usr/bin/timeout -k 5s 120s /usr/local/bin/python -IB native.py
ENTRYPOINT ["/usr/bin/env","-i","/usr/bin/timeout","-k","5s","120s","/usr/local/bin/python","-IB","/opt/evaluation/native.py"]
