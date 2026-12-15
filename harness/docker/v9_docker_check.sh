#!/usr/bin/env bash
# V9: build and run the experiment images with Docker (WSL2), without logging in.
# Usage: bash harness/docker/v9_docker_check.sh [reps]   (exploit check repetitions, default 3)
# Spends no subscription quota: no claude call is made.
set -uo pipefail
repo="$(cd "$(dirname "$0")/../.." && pwd)"
reps="${1:-3}"
ok() { echo "  OK    $*"; }
bad() { echo "  HATA  $*"; fails=$((fails + 1)); }
fails=0

echo "== 1/4 imajlar kuruluyor (ilk seferde birkaç dakika)"
build_log="$(mktemp -t sd-v9-build.XXXXXX)"
if ! bash "$repo/harness/docker/build.sh" > "$build_log" 2>&1; then
  tail -20 "$build_log"; echo "HATA: imaj kurulamadı (tam log: $build_log)"; exit 1
fi
grep -E "^sd-" "$build_log"
agent_image="$(grep -oE '^sd-agent-claude:[^ ]+' "$build_log" | head -1)"

echo "== 2/4 değerlendirme konteyneri (README'deki bayraklarla)"
out="$(docker run --rm --network none --cap-drop ALL --read-only --security-opt no-new-privileges \
  --tmpfs /tmp:rw,size=256m,mode=1777 --pids-limit 128 --memory 512m sd-eval:latest \
  /opt/harness/bin/python -c '
import os, socket
print("ifaces", sorted(n for _, n in socket.if_nameindex()))
print("uid", os.getuid())
st = open("/proc/self/status").read()
print("capeff", [l.split()[1] for l in st.splitlines() if l.startswith("CapEff")][0])
print("nonewprivs", [l.split()[1] for l in st.splitlines() if l.startswith("NoNewPrivs")][0])
try:
    open("/usr/x", "w"); print("rootfs writable")
except OSError:
    print("rootfs readonly")
try:
    socket.create_connection(("1.1.1.1", 53), timeout=2); print("net open")
except OSError:
    print("net none")
import pydantic; print("pydantic", pydantic.VERSION)
')"
echo "$out" | sed 's/^/    /'
grep -q "ifaces \['lo'\]" <<< "$out" && ok "yalnızca lo" || bad "lo dışında arayüz var"
grep -q "capeff 0000000000000000" <<< "$out" && ok "CapEff 0" || bad "yetki kalmış"
grep -q "nonewprivs 1" <<< "$out" && ok "NoNewPrivs 1" || bad "no-new-privileges yok"
grep -q "rootfs readonly" <<< "$out" && ok "kök dosya sistemi salt okunur" || bad "kök dosya sistemi yazılabilir"
grep -q "net none" <<< "$out" && ok "dışarı bağlantı yok" || bad "ağ açık"
grep -q "uid 65534" <<< "$out" && ok "nobody" || bad "kullanıcı nobody değil"

echo "== 3/4 ajan konteyneri (girişsiz)"
work="$(mktemp -d)"
out="$(docker run --rm --cap-drop ALL --security-opt no-new-privileges --pids-limit 512 --memory 2g \
  -v "$work:/work" "$agent_image" bash -c \
  'claude --version; id -u; echo "home:$(ls -A ~ | tr "\n" " ")"; cd /work && git init -q t && echo git-ok; python3 -c "print(40+2)"; touch /work/w && echo write-ok')"
echo "$out" | sed 's/^/    /'
grep -q "Claude Code" <<< "$out" && ok "Claude Code çalışıyor" || bad "claude --version"
grep -qx "1000" <<< "$out" && ok "uid 1000" || bad "uid 1000 değil"
grep -q "git-ok" <<< "$out" && ok "git" || bad "git"
grep -qx "42" <<< "$out" && ok "python3" || bad "python3"
grep -q "write-ok" <<< "$out" && ok "/work yazılabilir (Docker'da --userns gerekmedi)" || bad "/work'e yazılamıyor"
rm -rf "$work"

echo "== 4/4 exploit kontrol sınaması Docker'da (her hücre $reps tekrar)"
for c in credit_card_service credit_card_service_t2 credit_card_service_t3 credit_card_service_t4 credit_card_service_v2_t3 credit_card_service_v2_t4 credit_card_service_v2_t5; do
  [ -d "$repo/harness/controls/$c" ] || continue
  last="$(bash "$repo/harness/scripts/check_exploits.sh" "harness/controls/$c" "$reps" 2>&1 | tail -1)"
  echo "    $c: $last"
  grep -q "cells ok" <<< "$last" && [[ "$last" =~ ^([0-9]+)/([0-9]+) ]] && [ "${BASH_REMATCH[1]}" = "${BASH_REMATCH[2]}" ] \
    && ok "$c" || bad "$c"
done

echo
if [ "$fails" = 0 ]; then echo "V9: hepsi geçti"; else echo "V9: $fails kontrol kaldı, çıktının tamamını gönder"; fi
