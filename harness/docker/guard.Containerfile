# Guard image: sdguard's live checks for conditions K2-K4, next to the agent's container
# (docs/plan/01_MIMARI.md §1, rule 5).
#
# - It shares the agent's /work (read-only) and one folder with a Unix socket, nothing else. The
#   agent can neither read the rules and the state nor stop the process.
# - /opt/guard holds sdguard's and Semgrep's packages. /opt/behavior holds pytest and the app's
#   packages: compiled behavior tests load the agent's app, which must not see the guard's.
# - sdguard itself is mounted from the repository (/opt/sd/sdguard), as in the evaluation image.
# - Run it with the flags in harness/runner/guard.py: no network, no capabilities, read-only.
#
# Build: harness/docker/build.sh
FROM docker.io/library/python:3.12-slim-trixie@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b

COPY guard-requirements.txt behavior-requirements.txt /tmp/
RUN python -m venv /opt/guard \
    && /opt/guard/bin/pip install --no-cache-dir --require-hashes -r /tmp/guard-requirements.txt \
    && python -m venv /opt/behavior \
    && /opt/behavior/bin/pip install --no-cache-dir --require-hashes -r /tmp/behavior-requirements.txt \
    && rm /tmp/guard-requirements.txt /tmp/behavior-requirements.txt

RUN useradd --uid 1000 --shell /usr/sbin/nologin guard
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/opt/sd
USER guard
WORKDIR /opt/sd
