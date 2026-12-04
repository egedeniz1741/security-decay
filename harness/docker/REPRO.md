# İmaj tekrarlanabilirliği (R17)

`bash harness/docker/image_repro_check.sh`: giriş yapmaz, kota harcamaz.

**Nasıl çalışır:**
1. İki imaj da `--no-cache` ile bir kez daha kurulur.
2. Mevcut kurulum (A) ile yeni kurulumun (B) içerik dökümleri karşılaştırılır (`harness/runner/image_manifest.py`). Döküm şunları kaydeder:
   - Debian paketleri;
   - her Python ortamının pip paketleri;
   - Claude Code sürümü;
   - her dosyanın sha256'sı, izni ve sahibi (zaman bilgisi olmadan).
3. Her kurulumda değişen ama davranışı etkilemeyen yollar dökümün dışında kalır: loglar, önbellekler, `.pyc`, konteyner çalışma zamanı dosyaları ve `/etc/shadow`'daki tarih alanı.

## Neden imaj kimliği yetmiyor

İmaj kimliği, imaj yapılandırmasının özeti; bu yapılandırma kurulum zamanını da içeriyor. Aynı Containerfile her kurulumda yeni bir kimlik verir. İki makinede kimlikler hiçbir zaman aynı çıkmaz. V9'un iki koşumu arasında ajan imajının kimliği `9973c1…` iken `b048a3…` oldu; aşağıdaki ölçüm bunun yalnızca zamandan kaynaklandığını gösteriyor.

## Sonuç (1 Aralık 2026, Ege'nin makinesi, WSL2 + Docker, n = 1 yeniden kurulum)

| İmaj | Kimlik A → B | İçerik | Debian | pip | Dosya |
|---|---|---|---|---|---|
| `sd-agent-claude:2.1.323` | `b048a3…` → `3f17af…` | **aynı** (7546 dosya) | 0 fark | 0 fark | 0 fark |
| `sd-eval:latest` | `8388e7…` → `722712…` | **aynı** (5836 dosya) | 0 fark | 0 fark (iki ortam) | 0 fark |

İlk koşumda her imajda tek bir fark çıktı: betiğin kendi döküm dosyası `/out/agent-a.json`. Bağlanan klasör yanlışlıkla taranmıştı. Düzeltmeden sonra aynı dökümler yeniden karşılaştırıldı.

**Sınır:** İki kurulum aynı gün yapıldı. Temel imaj özetle sabit, Claude Code ve pip paketleri de özetle sabit. Ama ajan imajındaki `apt-get install` sürüm sabitlemiyor, Debian güncellemesi gelirse içerik kayabilir.

## Öneriler

1. **Runner (Deniz):** `config_fingerprint` imaj kimliği yerine (ya da yanında) içerik özetini (`content_sha256`) taşısın. Böylece iki makinedeki turlar aynı yazılımı koştuysa aynı parmak izini alır, içerik kayarsa kayıtta hemen görünür. Döküm almak birkaç saniye sürüyor; oturum başına bir kez yeter.
2. **Ana deneyden önce (Ege):** Ajan imajının apt kaynağı tarihli bir Debian arşivine sabitlensin (snapshot.debian.org) ya da paket sürümleri yazılsın. Ondan sonra bu kontrol G3 öncesi bir kez daha koşulsun, farklı bir günde.

## İki makineyi karşılaştırmak

Deniz'in imajları (rootless podman, 22 Kasım'da kurulmuş) önce içerikte Ege'ninkilerden farklı görünmüştü: dosya sayıları 7544 / 7546 ve 5831 / 5836 (#37 incelemesi). **Fark imajlarda değil, motordaydı** (Deniz, #39 incelemesi). Aynı imajları gerçek bir Docker 29.10.1'de döktüğünde `content_sha256` iki imajda da Ege'ninkiyle birebir aynı çıktı. Tek fark `/.dockerenv`: Docker'ın her konteynerin köküne koyduğu boş dosya. Podman bunu koymuyor. Bu dosya artık `VOLATILE`'da; iki motorun dökümü aynı özeti veriyor. 22 Kasım'daki K0/K1 pilotu da aynı yazılımla koştu.

İki makinenin dökümleri yine de farklı çıkarsa, bütün dökümleri paylaşmadan farkı bulmak için:

```bash
uv run python -m harness.runner.image_manifest digest <döküm.json> > digest.txt                 # herkes kendi dökümünde
diff digest-ege.txt digest-deniz.txt                                                              # farklı satırlar: farklı klasörler
uv run python -m harness.runner.image_manifest digest <döküm.json> --under /farklı/klasör         # o klasörün dosya satırları
```

- `digest` her paket listesi için ve 3 seviyeye kadar her klasör için kısa bir özet basar. Ayrıca `content_sha256`'yı güncel dışlama listesiyle yeniden hesaplar; böylece eski dökümler de karşılaştırılabilir.
- Dosya satırlarında yalnızca yazılımın kendi dosyalarının özetleri var. Bu dosyalarda sır yok.
