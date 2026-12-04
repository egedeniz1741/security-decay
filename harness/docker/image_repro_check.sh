#!/usr/bin/env bash
# İmaj tekrarlanabilirliği (R17): aynı Containerfile'dan yeniden kurulan imaj aynı içeriği mi taşıyor?
# Kullanım (repo kökünden): bash harness/docker/image_repro_check.sh
# Giriş yapmaz, kota harcamaz. İmajlar --no-cache ile bir kez daha kurulur (birkaç dakika),
# iki kurulumun içerik dökümü (harness/runner/image_manifest.py) karşılaştırılır.
set -euo pipefail
repo="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$repo"
cli="${SD_CONTAINER_CLI:-$(command -v docker || command -v podman || true)}"
[ -n "$cli" ] || { echo "HATA: docker ya da podman bulunamadı" >&2; exit 1; }
version="$(sed -n 's/^ARG CLAUDE_CODE_VERSION=//p' harness/docker/agent-claude.Containerfile)"
out="$repo/data/image-repro/$(date +%Y%m%d-%H%M%S)"
mkdir -p "$out"

manifest() {  # manifest <image> <name>: içerik dökümü, ağsız ve geçici konteynerde
  "$cli" run --rm --network none --user 0 --entrypoint python3 \
    -v "$repo/harness/runner/image_manifest.py:/sd/image_manifest.py:ro" -v "$out:/out" \
    "$1" /sd/image_manifest.py collect "/out/$2.json"
}

status=0
for pair in "agent:sd-agent-claude:$version:agent-claude.Containerfile" "eval:sd-eval:latest:eval.Containerfile"; do
  IFS=: read -r name repo_tag tag file <<<"$pair"
  image="$repo_tag:$tag"
  echo "== $name: $image"
  if ! "$cli" image inspect "$image" >/dev/null 2>&1; then
    echo "   imaj yok, kuruluyor"; bash harness/docker/build.sh "$name" >/dev/null
  fi
  echo "   A (mevcut)  $("$cli" image inspect --format '{{.Id}}' "$image")"
  echo "   A içerik    $(manifest "$image" "$name-a")"
  echo "   B kuruluyor (--no-cache, birkaç dakika)..."
  "$cli" build --no-cache -q -t "$repo_tag:repro" -f "harness/docker/$file" harness/docker >/dev/null
  echo "   B (yeni)    $("$cli" image inspect --format '{{.Id}}' "$repo_tag:repro")"
  echo "   B içerik    $(manifest "$repo_tag:repro" "$name-b")"
  uv run python -m harness.runner.image_manifest compare "$out/$name-a.json" "$out/$name-b.json" \
    --json "$out/$name-diff.json" || status=1
  "$cli" rmi "$repo_tag:repro" >/dev/null || true
done
echo
echo "Dökümler: $out"
[ "$status" -eq 0 ] && echo "İmaj tekrarlanabilirliği: içerik aynı" || echo "İmaj tekrarlanabilirliği: içerik FARKLI (ayrıntı yukarıda)"
