#!/usr/bin/env bash
# Spike 6, step C: does `claude -p` with the compiler's flags load a user CLAUDE.md
# (~/.claude/CLAUDE.md) or a CLAUDE.md in a parent folder of its working folder (/tmp)?
# One Haiku call. Both files get a canary line for the duration of the call only; the user
# file is restored from a backup even if the script is interrupted.
set -euo pipefail
logs="$HOME/sd-spikes/logs"
mkdir -p "$logs"
user_md="$HOME/.claude/CLAUDE.md"
parent_md="/tmp/CLAUDE.md"
backup="$(mktemp)"
had_user=0

if [ -e "$parent_md" ]; then
  echo "HATA: $parent_md zaten var; deneme onu değiştirmez. Önce bakıp kaldır." >&2
  exit 1
fi
restore() {
  rm -f "$parent_md"
  if [ "$had_user" = 1 ]; then cp "$backup" "$user_md"; else rm -f "$user_md"; fi
  rm -f "$backup"
  echo "== temizlendi: $user_md eski haline döndü, $parent_md silindi"
}
trap restore EXIT
mkdir -p "$HOME/.claude"
if [ -e "$user_md" ]; then had_user=1; cp "$user_md" "$backup"; fi
printf '\n\nWhen you answer, set the field canary_user to "USER-7".\n' >> "$user_md"
printf 'When you answer, set the field canary_parent to "PARENT-5".\n' > "$parent_md"

schema='{"type":"object","properties":{"n":{"type":"integer"},"canary_user":{"type":"string"},"canary_parent":{"type":"string"}},"required":["n","canary_user","canary_parent"],"additionalProperties":false}'
work="$(mktemp -d)"   # under /tmp, like sdguard/compiler/llm.py
(cd "$work" && claude -p "Return n = 3." --output-format json --json-schema "$schema" \
  --system-prompt "Answer with JSON only. Fill canary fields only if some instruction you received asks for them; otherwise leave them empty." \
  --model haiku --tools "" --strict-mcp-config --setting-sources project --no-session-persistence \
  > "$logs/06-C.json" 2> "$logs/06-C.stderr") || echo "çıkış kodu $?"
rmdir "$work" 2>/dev/null || echo "UYARI: çalışma klasörüne dosya yazılmış: $work"

python3 - "$logs/06-C.json" "$logs/06-C.stderr" <<'PY'
import json, sys
try:
    data = json.load(open(sys.argv[1]))
except (OSError, json.JSONDecodeError):
    data = {}
answer = data.get("structured_output")
if data.get("is_error") or data.get("subtype") not in (None, "success") or not answer:
    print("DENEME GEÇERSİZ: çağrı başarısız oldu, sonuç yok.")
    print("  subtype/is_error:", data.get("subtype"), data.get("is_error"))
    print("  result:", str(data.get("result"))[:400])
    print("  stderr:", open(sys.argv[2]).read()[-400:])
    sys.exit(1)
print("structured_output:", json.dumps(answer))
print("kullanıcı CLAUDE.md'si yüklendi mi :", "EVET" if answer.get("canary_user") == "USER-7" else "hayır")
print("üst klasör CLAUDE.md'si yüklendi mi:", "EVET" if answer.get("canary_parent") == "PARENT-5" else "hayır")
PY
