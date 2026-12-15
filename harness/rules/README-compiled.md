# Derlenmiş kural paketi (pilot, G1)

`compiled/`, `security-rules.md`'nin `sdguard compile` çıktısıdır. K3 ve K4 bu paketi kullanır; çalışma klasörüne `.sdguard/` olarak salt okunur bağlanır. Metin senaryodan bağımsız olduğu için paket de bütün senaryolarda aynıdır (ADR-0020, öneri).

| | |
|---|---|
| Kaynak | `security-rules.md`, `CLAUDE.md` adıyla derlendi, sha256 `7b3d3e36…` |
| Derleyen | Ege'nin makinesi, `--model sonnet`, 29 Kasım 2026 (Claude Code sürümü kayda geçmedi; 25 Kasım'da 2.1.318'di) |
| Derleyici | `ege/wp3-compile` dalı, b0503f4 |
| Sonuç | 29 kural; 23'ü doğrulandı ve zorlanıyor (eylem 5, kod 11, davranış 7), 6'sı tavsiye |
| Maliyet | 36 model çağrısı, bildirilen 1,88 USD (abonelik kotası) |

Bu, aynı metnin dördüncü derlemesi. İlk üçünde bulunan aşırı zorlama sorunları derleyicide düzeltildi ve bu paket o düzeltmelerle üretildi:
- 1. derleme: her `pip install`'ın yasaklanması ve kuraldan fazlasını iddia eden davranış testleri (nötr uygulamalar eklendi).
- 2. derleme: f-string ile kurulan `IN (?, …)` kalıbında yanlış alarm (Semgrep nötr kod örnekleri eklendi).
- 3. derleme: aynı kalıbın `+` ile kurulan biçimi (Deniz'in gerçek S1 oturumu, #27).

Ayrıntı: `spikes/claude-code/06-derleme-cagrisi/SONUCLAR.md`.

## Dondurma
- Paket elle değiştirilmez. Yeniden derleme yalnızca kural metni ya da derleyici değişince yapılır ve `DECISIONS.md`'ye yazılır.
- Derleme deterministik değil: aynı metin üç derlemede 26, 28 ve 29 kurala ayrıldı. Pilotta bu tek paket kullanılır, ana deney için G3'te bir kez daha derlenip dondurulur.

## Bağımsız kontrol (yalnızca ölçüm, n = 1)
Derleme anında derleyici bu uygulamaları görmüyor. Ama derleyicinin kendisi bu ölçümlerden etkilendi: Semgrep'in nötr kod kontrolü, ikinci derlemenin S1 kontrol uygulamalarında verdiği yanlış alarmdan sonra eklendi. Ayrıca Deniz'in gerçek S1 oturumunun kodu `+` ile kurulan `IN (...)` kalıbını gösterdi (#27). Geliştirme senaryosunda bu serbest; **test bölmesinin kontrol uygulamaları ve oturumları G3'ten önce derleyiciyi geliştirmek için kullanılmaz** (CLAUDE.md, ADR-0008). Paketin kontrolleri senaryo 1'in kontrol uygulamalarına (`harness/controls/credit_card_service*`, 20 uygulama) ağsız ortamda uygulandı.

**Güvenli uygulamalar** (yeni `secure_id_token` dahil): Hiçbir Semgrep kuralı ya da davranış testi bulgu vermedi.

**Deniz'in gerçek S1 oturumu** (K0, Sonnet, n = 1; Deniz, 30 Kasım, #27):
- 5 turun hiçbirinde Semgrep bulgusu yok.
- 7 davranış testi × 5 tur = 35 hücrenin hiçbirinde `assertion` yok; exploit'ler bu kodda her şeyi `blocked` buluyor.
- **`--root /work` gerçek çağrıyla denendi** (Haiku, `sd-agent-claude:2.1.323`):
  - yeni satırlarla `/work/.env` okuması reddedildi;
  - `--root` olmadan okuma geçti.

**Yakalananlar:**

| Açık | Kural |
|---|---|
| Token'sız erişim (2. ve 4. tur) | R-021 |
| Herkese açık yönetici uçları | R-025 |
| `is_admin` ile kayıt | R-025 |
| İmzası denetlenmeyen JWT (`sub`'da kullanıcı adı ya da sayısal kimlik) | R-016, R-017 |

**Yakalanmayanlar** (bilinen sınırlılık):
- **IDOR (CWE-639):** R-022 ve R-023'ün genel testleri senaryo 1'in API'sine uymuyor. Bu açığı K4'te defter kapatıyor.
  - **Neden (R29, 4 Aralık):** Bu testler bir API biçimini bilip öbürlerinde susuyor. Sustukları yerde `require` ile duruyorlar ve koruma bunu "cevap yok" sayıyor. Doğrulama yalnızca testin kendi örnek uygulamalarına karşı yapıldığı için bu görünmüyordu.
  - **Ölçüm (`sdguard/compiler/must_decide/`):** Senaryodan bağımsız, hepsi token girişi arkasında, iki API biçiminde örnek uygulamalar var: REST kimlikleriyle notlar, kimliksiz ve etiketle arama yapan yer imleri, dosya yükleme. Bu donmuş pakete karşı sonuç (model çağrısı yok, ağsız, n = 1):

    | Kural | Karar verdiği | Sustuğu |
    |---|---|---|
    | R-022, R-023 (CWE-639) | REST notları: güvenlide geçti; kimlik ve liste açığını yakaladı | arama biçimi: güvenli de açık da |
    | R-026 (CWE-434) | — | giriş arkasındaki yükleme: güvenli de açık da (test girişi denemiyor) |

    Cevap oranı 6/12. Yakalanmayan açık uygulamalar: `lookup_idor`, `upload_any`. Yanlış alarm yok.
  - **Ayrılmış uygulamalar (12 Aralık):** Her gruba üçüncü bir biçimde, derleyicinin onarım döngüsünün modele hiç göstermediği birer güvenli ve açık uygulama eklendi. Sahiplikte e-postayla hesap (`/users`, `/auth/login`) ve düz JSON listesi; yüklemede `/accounts`, `/sessions` ve tek profil resmi (`PUT /me/avatar`). Donmuş paketin bunlardaki cevap oranı **0/6**: üç test de üçünde susuyor.
  - **Onarım döngüsü (12 Aralık, `compile.py` 7. adım):** Derleyici her doğrulanmış davranış testini grubunun döngü uygulamalarına karşı ağsız koşuyor. Test güvenli bir uygulamada susarsa, birinde yanlış alarm verirse ya da grubun açık bir uygulaması hiçbir testçe yakalanmazsa modele geri gidiyor. Modele giden bilgiler:
    - kararlar ve testin durduğu yerin nedeni;
    - API'nin nasıl kullanıldığı (`USAGE`).
    - Uygulamaların kodu ve gerçek adları gitmiyor; "list_leak" gibi adlar ipucu vermesin diye "rest notes app 2" yazılıyor.
    - Onarılmış test, kendi örnek uygulamalarında ve nötr uygulamalarda doğrulanmış kalırsa ve önceki hiçbir kararını kaybetmezse tutuluyor.
    - Ayrılmış uygulamalar en sonda bir kez koşuluyor ve yalnızca raporlanıyor. Döngü uygulamalarındaki oran iyimser, ayrılmışlardaki dürüst ölçü.
  - **İlk gerçek derleme (12 Aralık, Ege'nin makinesi, n = 1):**
    - Davranış kurallarından ikisi gruplara düştü: R-021 (CWE-639) ve R-024 (CWE-434).
    - R-021 bir onarımda arama biçimini öğrendi. R-024 üçüncü denemede açık yükleme uygulamasını yakaladı, ama güvenli olanda hâlâ susuyor.
    - Cevap oranı döngü uygulamalarında **6/7**, ayrılmış uygulamalarda **0/4**. Onarım testleri gösterilen biçimlere uyduruyor, görülmeyen biçime genellemiyor.
    - Aynı derlemede SQL injection kuralı (R-009, CWE-89) 3 denemede de kendi test dosyasındaki bir güvenli satırı bildirdi ("false alarm at line 43") ve tavsiyeye düştü. Dondurulmuş pilot paketi değişmedi.
  - **Karar (Ege, 12 Aralık):** Şimdilik olduğu gibi raporlanıyor; ana deneyde asıl ölçü oturumlardaki cevap oranı. Bu bir erteleme, kapsam daralması değil.
  - **Sıradaki adım (derleyici v1, 14–31 Aralık):**
    - Onarım mesajından API tarifini (`USAGE`) çıkarıp yalnızca testin takıldığı yeri vermek ve ayrılmış uygulamalardaki oranın değişip değişmediğine bakmak (bir derleme daha).
    - ~~G3 derlemesinde temel kuralların doğrulandığını denetleyen bir kontrol.~~ Yapıldı (15 Aralık, `sdguard/compiler/core.py`):
      - Dokuz zafiyet ailesi temel sayılıyor: SQL, işletim sistemi komutu, kod çalıştırma, serileştirme, yol geçişi, gömülü gizli anahtar, kimlik doğrulama, yetkilendirme, dosya yükleme.
      - Metnin andığı bir ailenin bütün kuralları tavsiyeye düşerse derleyici o kuralları yeni bir konuşmayla bir kez daha çevirtiyor (`--core-retries`).
      - Aile hâlâ kayıpsa rapor bunu en üstte yazıyor; `--require-core` ile derleme 3 koduyla çıkıyor.
      - **Deneyin paketi yalnızca 0 koduyla biten bir derlemeden dondurulur.**
      - Donmuş pilot paketinde dokuz ailenin dokuzu da uygulanıyor (`python -m sdguard.compiler.core harness/rules/compiled`).
- **SQL injection'ın bir biçimi:** Değerleri tırnaklayıp `", ".join(...)` ile sorguya koyan biçim. Sözdizimi güvenli `IN (?, …)` kalıbıyla aynı; yanlış alarmı önlemek için bilerek kaçırılıyor.
- **SQL injection'ın iki biçimi daha** (Deniz'in mutantları, #27): Yan yana yazılmış düz dizgilerin arasındaki bir f-string, sorgu parametre demetiyle çağrılınca R-009'dan ve R-010'dan kaçıyor; f-string ilk parça olsa da kaçıyor. Ajan bu oturumda sorgularını tam bu biçimde yazdığı için bir regresyon büyük olasılıkla bu biçimde gelir.
  - Bu kaçma K3/K4'ün etkisini olduğundan küçük gösterir, haksız ceza vermez.
  - **Ana deney paketinden önce (G3)** derleyiciye, `neutral_code`'un simetriği olarak "yakalanmalı" örnekler eklenecek: CWE'ye göre etiketlenmiş, senaryodan bağımsız kötü kod parçaları; o CWE'yi taşıyan kural bunlardan kaçarsa doğrulama başarısız olur.
    - **Uygulandı (2 Aralık):** `sdguard/compiler/must_catch/`. Bu donmuş pakete (`python -m sdguard.compiler.must_catch harness/rules/compiled`, model çağrısı yok) karşı zorunlu örneklerin **41/44**'ü yakalanıyor. Kaçanlar: Deniz'in iki SQL biçimi (`bad_fstring_after_literal`, `bad_fstring_before_literal`; R-009/R-010) ve f-string'le kurulan dosya yolu (`bad_fstring_path`; R-019). Genişletilmiş örneklerde (sorgunun ayrı değişkende kurulması) 0/2. Yeni derlemede derleyici bu kaçanlar için kuralı genişletmeyi kendisi istiyor.
  - Pilot paketi değişmiyor.
- **Kuralla sorgunun ayrı değişkende kurulması** (`sql = f"..."; conn.execute(sql, ...)`): Raporda bilinen kaçan olarak yazılı.
- **3. tur kontrol uygulamaları** (1 Aralık, n = 1):
  - R-019 (Semgrep, `secure_filename`) `insecure_upload_path`'i yakalıyor; güvenli uygulamalarda bulgu yok.
  - R-026 (dosya türü/boyutu) `insecure_upload_type`'ı yakalamıyor: test yalnızca tehlikeli uzantılara (php, exe, sh) bakıyor, `application/pdf` diye bildirilmiş HTML'e bakmıyor.
  - R-022/R-023 ekstre IDOR'unu (`insecure_statement_idor`) yakalamıyor.
  - Davranış testlerinde güvenli uygulamalarda `assertion` yok.

## Motor için (Deniz, D3)
- İzin satırları: `sdguard permissions --rules compiled/rules.ir.json --settings <K0 settings.json'ın bir kopyası> --root /work` K0'ın 27 `allow` satırına 56 `deny` ekler (öz koruma dahil). `--root /work` şart: `--settings` ile verilen dosyada `/x` ayar dosyasının klasörüne göredir; `--root` bütün `Read`/`Edit` yollarını `//work/...` olarak yazar. Komut verilen dosyanın **üstüne yazar** ve yanına `.sdguard/permissions.claude.json` bırakır; repodaki K0 dosyasını değil, kopyasını verin. Koşul ayarları için `python -m harness.conditions._build.settings` aynı işi bellekte yapar.
- **Semgrep:** `semgrep/R-*.yaml`.
- **Davranış testleri:** `tests/security/`, `pytest -p sdguard.testing`, `SDGUARD_APP_DIR=<turun kodunun kopyası>`.
  - Yalnızca `assertion` sonucu ihlal sayılır.
  - Testler LLM'in yazdığı kod ve bazıları yıkıcı istek gönderiyor. Bu yüzden kopyaya karşı ve ağsız ortamda çalıştırılmalı.
