#!/usr/bin/env bash
# E6 kirlenme testi (pilot ölçütü 5). Giriş yapmaz, kota harcamaz; token konteynere verilmez.
# Kullanım (repo kökünden): bash harness/docker/e6_contamination_check.sh
# Her vektör için temiz bir ajan konteyneri açılır, ~/.claude içine bir şey konur ve
# runner'ın ön kontrolündeki init olayı K0'ın expected.json'uyla karşılaştırılır.
set -euo pipefail
repo="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$repo"
cli="${SD_CONTAINER_CLI:-$(command -v docker || command -v podman || true)}"
[ -n "$cli" ] || { echo "HATA: docker ya da podman bulunamadı" >&2; exit 1; }
version="$(sed -n 's/^ARG CLAUDE_CODE_VERSION=//p' harness/docker/agent-claude.Containerfile)"
image="sd-agent-claude:$version"

echo "== 1/2 ajan imajı ($image)"
if ! "$cli" image inspect "$image" >/dev/null 2>&1; then
  bash harness/docker/build.sh agent
fi
echo "   $("$cli" image inspect --format '{{.Id}}' "$image")"

echo "== 2/2 kirlenme vektörleri (her biri ayrı konteyner, birkaç saniye)"
mkdir -p data
env -u CLAUDE_CODE_OAUTH_TOKEN uv run python -m harness.runner.contamination \
  --image "$image" --json data/e6-contamination.json
