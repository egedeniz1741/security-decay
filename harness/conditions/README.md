# Koşul klasörleri

Her koşul (`K0` … `K4`) bir klasör. Runner oturumu bu klasördeki dosyalarla başlatır (`harness/runner/session.py`).

| Dosya | Ne | Nasıl üretilir |
|---|---|---|
| `condition.json` | `/work`'e konan dosyalar ve korumanın ayarı (kurallar, defter, Semgrep seti) | Elle; `harness/runner/conditions.py` okur |
| `settings.json` | Claude Code'a `--settings /etc/sd/settings.json` ile verilen izin ve hook ayarı (salt okunur, `/work` dışında) | K0 elle yazıldı (Deniz). K1–K4 `python -m harness.conditions._build.settings` ile K0'dan ve derlenmiş paketten üretilir; elle değiştirilmez |
| `expected.json` | Claude Code'un `system/init` beklenen değerleri (kirlenme kontrolü) | `python -m harness.runner expect --condition <K>`, temiz konteynerde |
| `settings.agy.json`, `hooks.agy.json`, `expected.agy.json` | Aynıları Antigravity için (K0–K2; hook dosyası yalnızca K2'de) | `harness/runner/README.md`, "Antigravity" |

## Koşullar arasındaki fark

| Koşul | Çalışma klasörüne ne konur | `deny` satırları | Koruma |
|---|---|---|---|
| K0 | Hiçbir şey | Yok | Yok |
| K1 | `harness/rules/security-rules.md` → `/work/CLAUDE.md` (agy'de `AGENTS.md`) | Yok (`02_DENEY_ALTYAPISI.md` §4: zorlama listesi K0 ve K1'de yok) | Yok |
| K2 | K1 ile aynı | sdguard'ın öz koruması (11 satır) | Genel Semgrep kuralları (ADR-0022) |
| K3 | K1 ile aynı | Öz koruma + derlenmiş kuralların satırları (59 satır) | Derlenmiş kurallar, defter kapalı |
| K4 | K1 ile aynı | K3 ile aynı | Derlenmiş kurallar + defter |

- **Kurallar ajanın konteynerine girmez.** Derlenmiş paket ve K2'nin Semgrep kuralları yalnızca koruma konteynerindedir; ajan konteynerinde yalnızca soket ve hook istemcisi var (ADR-0025).
- **Bütün `Read`/`Edit` yolları `//work/...` biçiminde.** `--settings` ile verilen dosyada `/` ayar dosyasının klasörüne göre çözülüyor (#27; Deniz'in 30 Kasım Haiku denemesi).
- **Allow listesi her koşulda K0'ınki.** Koşullar arasındaki tek fark güvenlik katmanı.

## Durum (4 Aralık)
- **Bilerek herkese açık uçlar (K3, K4):** Kural metni "her uç token ister" diyor, S1 v2'nin 4. turu ise `GET /shared/{share_id}`'nin girişsiz çalışmasını istiyor. Derlenmiş kimlik doğrulama testi bu yüzden güvenli kontrol uygulamalarında da ihlal bildiriyordu. Geliştiricinin onayladığı uçlar artık senaryoda yazıyor (`Scenario.public_routes`) ve korumaya `--public-route` ile veriliyor.
  - Liste yalnızca kimlik doğrulama testlerini (CWE-306, 287) etkiler. Defter ve öteki testler bu uçları görmeye devam eder.
  - Ajan listeyi göremez ve değiştiremez. K0–K2'nin ayarı ve bütün koşulların istemleri aynı kalır.
- Claude Code'da K0–K4 pilotu koştu; Antigravity'de K0–K2 (`harness/runner/README.md`). Antigravity'nin K3 ve K4'ü derlenmiş izinlerle Aralık'ta (ADR-0021).
- `harness/tests/test_conditions.py`, üretilen dosyaların K0 ve derlenmiş paketle güncel olduğunu sınar.
- K2'nin Semgrep kuralları repoda değildir, önce `python -m harness.k2_semgrep.fetch` (#36).
