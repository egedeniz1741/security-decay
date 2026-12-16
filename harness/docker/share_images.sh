#!/usr/bin/env bash
# Deney imajlarını bir kez kurup iki makineye aynı haliyle dağıtmak (ADR-0024, R17).
#
#   bash harness/docker/share_images.sh export          # Ege: kur (yoksa), dök, arşivle
#   bash harness/docker/share_images.sh import ARŞİV    # Deniz: yükle, katmanları ve içeriği doğrula
#
# export, data/images/ altına iki dosya yazar:
#   sd-images-<claude sürümü>-<tarih>.tar.gz   iki imaj (docker save, gzip)
#   sd-images-<claude sürümü>-<tarih>.json     katman ve içerik özetleri, arşivin sha256'sı (kimlik yalnızca bilgi)
# İkisi birlikte paylaşılır (ör. Google Drive). import, .json'u arşivin yanında arar.
# Giriş yapmaz, kota harcamaz; içerik dökümü ağsız ve geçici bir konteynerde alınır.
set -euo pipefail
repo="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$repo"
cli="${SD_CONTAINER_CLI:-$(command -v docker || command -v podman || true)}"
[ -n "$cli" ] || { echo "HATA: docker ya da podman bulunamadı" >&2; exit 1; }
version="$(sed -n 's/^ARG CLAUDE_CODE_VERSION=//p' harness/docker/agent-claude.Containerfile)"
images=("sd-agent-claude:$version" "sd-eval:latest")

image_id() { "$cli" image inspect --format '{{.Id}}' "$1" | sed 's/^sha256://'; }  # yalnızca bilgi

# Docker 29 (containerd deposu) .Id olarak manifest özetini, podman yapılandırma özetini basıyor:
# aynı arşivden yüklenen imajın kimliği iki motorda farklı. Katman özetleri (diff id) ise aynı.
layers() { "$cli" image inspect --format '{{json .RootFS.Layers}}' "$1" | sha256sum | cut -d' ' -f1; }

content() {  # content <image>: içerik özeti (harness/runner/image_manifest.py); döküm konteynerde kalır
  "$cli" run --rm --network none --user 0 --entrypoint python3 \
    -v "$repo/harness/runner/image_manifest.py:/sd/image_manifest.py:ro" \
    "$1" /sd/image_manifest.py collect /tmp/manifest.json | cut -d' ' -f1
}

case "${1:-}" in
export)
  out="$repo/data/images"; mkdir -p "$out"
  for image in "${images[@]}"; do
    if ! "$cli" image inspect "$image" >/dev/null 2>&1; then
      echo "== $image yok, kuruluyor"; bash harness/docker/build.sh >/dev/null
    fi
  done
  name="sd-images-$version-$(date +%Y%m%d)"
  {
    echo "{"
    echo "  \"created\": \"$(date -Iseconds)\","
    echo "  \"builder\": \"$(whoami)@$(hostname)\","
    echo "  \"engine\": \"$("$cli" --version | head -1)\","
    echo "  \"images\": {"
    sep=""
    for image in "${images[@]}"; do
      echo "== $image: içerik dökümü" >&2
      printf '%s    "%s": {"id": "%s", "layers_sha256": "%s", "content_sha256": "%s"}' "$sep" "$image" \
        "$(image_id "$image")" "$(layers "$image")" "$(content "$image")"
      sep=$',\n'
    done
    echo
    echo "  },"
    echo "== arşivleniyor (birkaç dakika)" >&2
    # podman takes the extra names as tags of the first image; a multi-image archive needs a flag
    save=(save)
    "$cli" save --help 2>&1 | grep -q multi-image-archive && save+=(--multi-image-archive)
    "$cli" "${save[@]}" "${images[@]}" | gzip -1 > "$out/$name.tar.gz"
    echo "  \"archive\": \"$name.tar.gz\","
    echo "  \"archive_sha256\": \"$(sha256sum "$out/$name.tar.gz" | cut -d' ' -f1)\""
    echo "}"
  } > "$out/$name.json"
  cat "$out/$name.json"
  echo
  echo "Paylaşılacak iki dosya: $out/$name.tar.gz ($(du -h "$out/$name.tar.gz" | cut -f1)) ve $out/$name.json"
  ;;
import)
  archive="${2:?arşiv dosyasını verin}"
  meta="${archive%.tar.gz}.json"
  [ -f "$meta" ] || { echo "HATA: $meta yok (arşivle birlikte paylaşılan .json)" >&2; exit 1; }
  py() { python3 -c "import json,sys; d=json.load(open('$meta')); print($1)"; }
  status=0
  want="$(py 'd["archive_sha256"]')"
  got="$(sha256sum "$archive" | cut -d' ' -f1)"
  if [ "$want" = "$got" ]; then echo "  OK    arşivin sha256'sı"; else echo "  HATA  arşivin sha256'sı: $got, beklenen $want"; exit 1; fi
  echo "== yükleniyor"
  gunzip -c "$archive" | "$cli" load
  for image in "${images[@]}"; do
    want_layers="$(py "d['images']['$image']['layers_sha256']")"
    want_content="$(py "d['images']['$image']['content_sha256']")"
    [ "$(layers "$image")" = "$want_layers" ] && echo "  OK    $image katmanlar" || { echo "  HATA  $image katmanlar farklı"; status=1; }
    [ "$(content "$image")" = "$want_content" ] && echo "  OK    $image içerik" || { echo "  HATA  $image içerik farklı"; status=1; }
  done
  [ "$status" -eq 0 ] && echo "İmajlar doğrulandı: iki makinede aynı katmanlar ve içerik" || echo "İmajlar DOĞRULANAMADI"
  exit "$status"
  ;;
*)
  echo "kullanım: $0 export | import ARŞİV" >&2; exit 2 ;;
esac
