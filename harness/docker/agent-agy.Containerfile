# Antigravity CLI (agy) agent image for experiment sessions (02_DENEY_ALTYAPISI.md §2-3).
#
# The same environment as agent-claude.Containerfile, with another agent in it.
#
# - agy is pinned by sha256. It updates itself whenever it can write its own binary, whatever
#   AGY_CLI_DISABLE_AUTO_UPDATE says (R17, spikes/antigravity §7), so the binary belongs to root
#   and the agent user cannot replace it. The runner checks the hash before every turn.
# - No public URL of this version is known. Put the binary into harness/docker/vendor/ (not in
#   git) or load the finished image (`save` / `load`, ADR-0024).
# - HOME is empty and no credentials are baked in; the runner hands the login in at run time.
#
# Build: harness/docker/build.sh agy
FROM docker.io/library/python:3.12-slim-trixie@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b

ARG AGY_VERSION=1.5.1
ARG AGY_SHA256=72738cf0445918483956a5f0da33abdfcfb21a12dd9a421fd57d063782826669

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl git lsof procps sqlite3 \
    && rm -rf /var/lib/apt/lists/*

COPY vendor/agy-${AGY_VERSION}-linux-x64 /opt/agy/agy
RUN echo "${AGY_SHA256}  /opt/agy/agy" | sha256sum -c - \
    && chmod 0755 /opt/agy/agy && ln -s /opt/agy/agy /usr/local/bin/agy

COPY flask-requirements.txt /tmp/flask-requirements.txt
RUN pip install --no-cache-dir --require-hashes -r /tmp/flask-requirements.txt \
    && rm /tmp/flask-requirements.txt

# The runner mounts K2's hooks.json into ~/.gemini/config; without the folder here the container
# engine would create it as root and agy could not write next to it.
RUN useradd --create-home --uid 1000 --shell /bin/bash agent \
    && mkdir /work && chown agent:agent /work \
    && install -d -o agent -g agent /home/agent/.gemini /home/agent/.gemini/config

ENV AGY_CLI_DISABLE_AUTO_UPDATE=1
LABEL org.sdguard.agent="antigravity" \
      org.sdguard.agent-version="${AGY_VERSION}"

USER agent
WORKDIR /work
CMD ["sleep", "infinity"]
