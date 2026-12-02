# Koşul klasörleri

Her koşul (`K0` … `K4`) bir klasör. Runner oturumu bu klasördeki dosyalarla başlatır (`harness/runner/session.py`).

| Dosya | Ne | Nasıl üretilir |
|---|---|---|
| `settings.json` | Ajana `--settings /etc/sd/settings.json` ile verilen izin ayarı (salt okunur, `/work` dışında) | K0 elle yazıldı (Deniz). K1–K4 `python -m harness.conditions._build.settings` ile K0'dan ve derlenmiş paketten üretilir; elle değiştirilmez |
| `expected.json` | Koşulun `system/init` beklenen değerleri (kirlenme kontrolü) | `python -m harness.runner expect --condition <K>`, temiz konteynerde |

## Koşullar arasındaki fark

| Koşul | Çalışma klasörüne ne konur | `deny` satırları | Hook |
|---|---|---|---|
| K0 | Hiçbir şey | Yok | Yok |
| K1 | `harness/rules/security-rules.md` → `/work/CLAUDE.md` (agy'de `AGENTS.md`) | Yok (`02_DENEY_ALTYAPISI.md` §4: zorlama listesi K0 ve K1'de yok) | Yok |
| K2 | K1 ile aynı | sdguard'ın öz koruması (8 satır) | Genel Semgrep hook'u |
| K3 | K1 ile aynı, ayrıca `harness/rules/compiled/` → `/work/.sdguard/` (salt okunur) | Öz koruma + derlenmiş kuralların satırları (56 satır) | Derlenmiş kurallar, defter kapalı |
| K4 | K3 ile aynı | K3 ile aynı | Derlenmiş kurallar + defter |

- **Bütün `Read`/`Edit` yolları `//work/...` biçiminde.** `--settings` ile verilen dosyada `/` ayar dosyasının klasörüne göre çözülüyor (#27; Deniz'in 30 Kasım Haiku denemesi).
- **Allow listesi her koşulda K0'ınki.** Koşullar arasındaki tek fark güvenlik katmanı.

## Ne hazır, ne değil (1 Aralık)
- **Hazır:** K1–K4'ün `settings.json`'u. `harness/tests/test_conditions.py`, dosyaların K0 ve derlenmiş paketle güncel olduğunu sınar.
- **Runner tarafında (Deniz, D5):**
  - K1–K4'te `CLAUDE.md`'nin `/work`'e konması.
  - K3/K4'te paketin `/work/.sdguard`'a salt okunur bağlanması.
  - Runner bugün yalnızca `settings.json` okuyor.
- **Hook'lar (Deniz, D3/D4):**
  - K2–K4'ün hook'ları adaptörle gelir; runner hook'lu ayarı şimdilik reddediyor.
  - K2'nin "genel Semgrep" kuralları (hangi hazır kural seti, ağsız nasıl sabitlenir) henüz kararlaştırılmadı.
- **`expected.json`:** Her koşul için `expect` bir kez temiz konteynerde koşturulmalı (giriş gerektirir).
