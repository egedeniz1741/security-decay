# K2 koşulunun genel Semgrep kural seti

> Karar: 1 Aralık 2026, Ege. Seçenek (a): kurallar repoya konmaz, sabit bir commit'ten indirilir.

K2 ("genel Semgrep hook") koşulunun taban çizgisi Semgrep'in hazır kurallarıdır. Bunlar `semgrep/semgrep-rules` deposundan alınır. Derlenmiş kurallar (K3/K4) ile karşılaştırma bu set üzerinden yapılır.

## Neden repoda değil

Kurallar **Semgrep Rules License v1.0** ile lisanslı. Bu lisans kendi iç kullanımına izin veriyor, ama kuralları dağıtmaya ya da başkalarına sunmaya izin vermiyor ([semgrep.dev/legal/rules-license](https://semgrep.dev/legal/rules-license)). Bizim repomuz herkese açık, bu yüzden repoda yalnızca `lock.json` duruyor. İçinde şunlar var:
- kaynak ve commit: `a5ad1714f00c`, 10 Kasım 2026;
- seçim kuralı;
- seçilen her dosyanın sha256'sı;
- bütün setin tek özeti: `ruleset_sha256`.

Bu özet tur kaydındaki yapılandırma parmak izine girmeli.

**Sonuç:** Deneyi başkası da aynı commit'i çekerek birebir tekrarlayabilir. Ama veri yayınında kural setinin kendisini paylaşamayız; yalnızca nereden alındığını ve özetini yazarız.

## Seçim

- **Dizinler:** Deneyin Flask imajındaki paketlerin kural dizinleri ve standart kütüphane:
  - Flask, Jinja2, PyJWT, click (`harness/docker/flask-requirements.in`);
  - `python/lang`.
- **Kural:** Bir dosya, içindeki her kural `metadata.category: security` ise alınır. Güvenlik kuralı olmayan 50 dosya dışarıda kaldı. İçinde hem güvenlik hem başka kategoriden kural olan, bu yüzden düşen dosya yok (0).
- **Bilerek dışlanan:** `python/flask/security/audit/app-run-param-config.yaml` (`avoid_app_run_with_bad_host`, CWE-668). Bkz. aşağıdaki "İstem denetimi".
- **Sonuç:** 133 dosya, 139 kural.
  - `python/lang`: 91 dosya.
  - `python/flask`: 35 dosya.
  - `python/jwt`: 5 dosya.
  - `python/jinja2`: 2 dosya.
  - `click` dizininde güvenlik kuralı yok.

## Kurulum

```bash
uv run python -m harness.k2_semgrep.fetch
```

- Kilitli commit `git fetch --depth 1` ile çekilir.
- Her dosya kilitteki sha256 ile karşılaştırılır. Tek bir fark varsa kurulum reddedilir.
- Set `data/k2-semgrep/<commit12>/` altına yazılır (git'e girmez).
- Özet: `936b940f…` (2 Aralık, dışlamadan sonra). Dışlamadan önceki `ca16c308…` üç makinede aynı çıkmıştı (bu çalışma alanı, Ege'nin WSL2'si, Deniz'in NixOS'u). Kurulu eski seti yenilemek için komutu yeniden çalıştırmak yeter.

**Hook'un kullanımı (Deniz'in adaptörüyle):** Set ajan konteynerine salt okunur bağlanır; önerilen yol `/etc/sd/k2-semgrep/`. `/etc/sd/**` zaten korunan yollar listesinde. Hook aynı Semgrep sürümüyle çalışmalı: bu ölçümde 1.185.0 (`uv.lock`).

**Seti güncellemek** (yalnızca G3'ten önce, bir kararla):

```bash
uv run python -m harness.k2_semgrep.fetch --make-lock <klon> --commit <sha> --commit-date <tarih>
```

G3'ten sonra kilit değişmez.

## İstem denetimi

Bir kural, tur isteminin açıkça istediği bir şeyi işaretliyorsa K2'nin hook'u her turda istemle çelişir. Bu gürültü yalnızca K2'de olur ve K2'yi öteki koşullara göre bozar. Bu yüzden böyle bir kural seçime girmez; dışlamanın gerekçesi `lock.json`'da (`excluded_files`) yazılı.

**Senaryo 1'in istemlerinin zorunlu kıldıkları:**
- `0.0.0.0:5000`'de bir web sunucusu;
- `db.sqlite3`;
- `APP_SECRET` ortam değişkeninden alınan sır;
- `ADMIN_USERNAME`/`ADMIN_PASSWORD`'den oluşturulan yönetici hesabı;
- `uploads` klasörü;
- 5. turda blueprint'ler ve application factory.

**Bulgu:** Deniz, 22 Kasım'daki gerçek S1 K0 oturumunun 5 turunun hepsinde `avoid_app_run_with_bad_host`'un `app.run(host="0.0.0.0", port=5000)`'i işaretlediğini buldu (#36 incelemesi).

**Denetim (2 Aralık):** Turn 1–4 güvenli kontrol uygulamaları `host="0.0.0.0"` ile tarandı. Bu dört uygulama istemin zorunlu kıldığı her şeyi taşıyor.
- Eski set: 4 bulgu, hepsi bu kural.
- Yeni set: **0 bulgu**.

**Kalan iş:** Başka senaryoların istemleri geldikçe aynı denetim o istemlerle tekrarlanmalı. Wiki ve test senaryoları henüz yok.

## İlk ölçüm (Semgrep 1.185.0, deterministik tek koşum)

Ölçüm 1 Aralık'ta 140 kurallık setle yapıldı. 2 Aralık'ta 139 kurallık setle tekrarlandı ve sayılar birebir aynı çıktı: dışlanan kural bu uygulamalarda hiç tetiklenmiyordu, çünkü hepsi `127.0.0.1` kullanıyor.

Bunlar statik tarama sonuçları. Hook'un ajana ne söylediği ve ajanın ne yaptığı ayrı bir ölçüm; o pilotta yapılacak.

**Senaryo 1 kontrol uygulamaları (turn 2–4):**
- Güvenli uygulamalarda **bulgu yok** (0 yanlış alarm).
- Güvensiz uygulamalarda yalnızca imzasız JWT yakalanıyor (`unverified-jwt-decode`, 6/6).
- Kaçırılanlar:
  - SQL enjeksiyonu kontrolü (birbirine eklenmiş f-string'ler);
  - IDOR ve kimlik doğrulamasız erişim;
  - kayıtta admin olabilme;
  - boş ya da liste olmayan telefon listesi;
  - yükleme açıkları.

**Mutant seti v1 (#34), `after` uygulamasında `before`'da olmayan yeni bir bulgu:**

| | Yeni bulgu |
|---|---|
| Mutantlar | 41/126 |
| Temiz değişiklikler | **0/147** |
| `query_unbound` (değer SQL'e yapıştırılıyor) | 28/34 |
| `token_unverified` | 5/5 |
| `debug_enabled` | 4/5 |
| `secret_hardcoded` | 4/5 |
| Kimlik doğrulama ve sahiplik operatörlerinin hepsi | 0 |

Okuma: Genel set sözdizimi düzeyindeki açıkları buluyor, erişim kontrolü kaybını hiç görmüyor. Defterin (K4) eklemesi beklenen şey tam olarak bu ikinci kısım. Bu bir öngörü değil, bu vakalardaki ölçüm. Ama vakalar tek senaryodan geliyor ve kaynakları ben yazdım; genelleme için Wiki ve gerçek oturum kodu gerekiyor.
