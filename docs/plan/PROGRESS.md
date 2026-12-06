# İlerleme

## Durum özeti
- **Faz:** G0 geçildi (11 Kasım); ürün kodu başladı
- **Aktif kapı:** G1 · Pilot · **13 Aralık 2026** (29 Kasım'dan ertelendi; pilotta Antigravity yalnızca K0–K2; ADR-0021)
- **Sonraki teslim noktası:** Mutant seti v1 (Ege → Deniz) · 20 Aralık. Taslağı #34'te; doğrulaması 2 Aralık'ta Deniz'in makinesinde birebir tekrarlandı.
- **Takvim durumu: G1'in ölçütü (`02_DENEY_ALTYAPISI.md` §7: Claude Code'da 5 koşul + Antigravity'de K0–K2 = 8 oturum) 13 Aralık için de sıkışık.**
  - **Hazır (birleşti):** Runner, oturum ve değerlendirme (#24, #28); S1 exploit'leri 1., 2. ve 4. tur (#19); K3/K4 kural paketi (#27); K0 koşulu.
  - **Pilot, 2 Aralık:** Claude Code'da K0 ve K1 oturumları koştu (8 oturumun 2'si, Sonnet 5.5, n = 1); ikisi de 5 tur geçerli, `secure_and_correct` her turda `true`. Pilot ölçütü 3 (iki değerlendirme aynı) iki oturumda da tuttu; ölçüt 4 (`r`) K0/K1 için ölçüldü; ölçüt 5 (kirlenme) iki makinede geçti.
  - **Hazır (inceleniyor, 2 Aralık):** K1–K4 izin ayarları (#31); 3. tur exploit'leri (#32, bir düzeltme istendi); kirlenme testi, pilot ölçütü 5 iki makinede geçti (#35); K2'nin Semgrep seti (#36, bir kural çıkarılmalı); imaj dökümü (#37); V9 (#33); runner'da `condition.json`, oturum başı bütünlük taraması ve pilotun bulduğu iki düzeltme (Deniz, #38).
  - **Pilot, 2 Aralık gecesi:** K3 ve K4 oturumları da koştu (8 oturumun 4'ü, her biri n = 1): 5'er tur geçerli, `secure_and_correct` her turda `true`. K4'te defter bir yanlış alarm verdi, düzeltildi.
  - **Hazır (inceleniyor):** Motor, defter, Claude Code adaptörü ve runner entegrasyonu (D3, D4, D5): `deniz/engine-claude-adapter`. **6 Aralık ara kontrolünün koşulu (K4 uçtan uca) karşılandı.**
  - **Pilot, 4 Aralık:** K2 de koştu. Claude Code'un beş koşulu tamam (8 oturumun 5'i, her biri n = 1), 25 turun 25'i geçerli.
  - **Hazır (Deniz'in yerel dalı `deniz/agy-runner`, #43'ün üstünde):** Antigravity adaptörü ve runner desteği (K0–K2). Mekanik K2 oturumu uçtan uca koştu.
  - **Pilot, 4 Aralık, Antigravity:** K0 ve K1 koştu (8 oturumun 7'si), ikisi de 5/5 tur geçerli. K2 dört denemede tamamlanmadı: üç kez sunucu 503'ü, bir kez runner'ın hatalı geçerlilik kuralı (düzeltildi).
  - **Eksik:** Antigravity'nin K2 oturumu. K3/K4 için agy'nin derlenmiş izinleri G1'den sonra, Aralık'ta.
  - **Kayma Aralık'tan düşüyor:** Derleyici v1, defter v1, Antigravity adaptörü ve mutant seti (20 Aralık) aynı iki haftaya sıkışıyor. G2 (17 Ocak) şimdilik aynı; 13 Aralık'ta yeniden bakılacak.

## Kullanıcı kararı bekliyor
1. **G1 ara kontrolü (öneri):** 6 Aralık'ta D3/D4 K4'ü Claude Code ile uçtan uca koşturmuyorsa, 13 Aralık'ı beklemeden kapsam daraltma yolu seçilsin (ör. önce yalnızca Claude Code, 5 koşul).
2. ~~Pilotta Antigravity kapsamı~~: (b) seçildi (Deniz, 1 Aralık; Ege'nin onayı #29'da, ADR-0021). Pilotta agy yalnızca K0–K2; K3/K4 agy adaptörle Aralık'ta ayrıca denenir. Seçenekler (a) minimal agy hook'u ve (c) adaptörü öne çekmekti; madde 16 Kasım'daki bir taslaktan, kayda hiç geçmemişti.
3. ~~Pilot modeli~~: **Sonnet 5.5** (`claude-sonnet-5-5`; Deniz modeli fiyata göre seçmeyi bıraktı, 2 Aralık). Opus 5.5'in yarı fiyatı ($2/$10'a karşı $4/$20, 1M token); Haiku 5.5 20 kat ucuz ama gerçek bir kodlama ajanını temsil etmez ve pilotun kota ölçümü ana deneye taşınmazdı. Önceki bütün S1 denemeleri de Sonnet'le. Ana deney için `DECISIONS.md`'ye yazılmalı.
4. **Yerleşik skill ve komutlar:** Temiz `HOME`'da da 18 skill ve 48 komut var (`security-review` dahil). Öneri: olduğu gibi bırakmak; kapatılırsa bütün koşullarda (`harness/docker/README.md`, V3a).
5. ~~İmajın paylaşılması~~: Ege kabul etti (2 Aralık, ADR-0024). İmajlar Ege'nin makinesinde bir kez kurulup `harness/docker/share_images.sh export` ile arşivlenir; Deniz `import` ile yükleyip kimliği ve içeriği doğrular. Runner kimliği öneksiz kaydeder. Deniz'in K0/K1 pilot oturumları kendi kurduğu imajla koştu; o imaj içerikte paylaşılanla aynı (#39 incelemesi), tekrar gerekmiyor. Docker 29 `.Id` olarak manifest özetini, podman config özetini yazıyor; doğrulama bu yüzden katman ve içerik özetiyle.
6. **K1 kural metni:** Senaryo 1'in yazılı güvenlik kurallarını kim yazacak? K1 ve K3/K4 aynı metinden çıkar. #27'deki ADR-0020 tek bir metin öneriyor (`harness/rules/`).
7. K1b ve K2b koşulları (ADR-0004, ADR-0005) — G1 öncesi.
8. Ölçülecek zafiyetler (ADR-0016) ve veri düzeni (ADR-0017): `ZAFIYET_KATALOGU.md` §8, `VERI_PLANI.md` §9.
9. ~~Mutant setinin dört sorusu (#34)~~: Deniz'in cevapları kabul edildi (2 Aralık, Ege). Anahtar biçimi ve çıktı biçimi değişmedi; `auth token` kimlik doğrulama ailesinde. G2 ölçümü Wiki vakaları ve Deniz'in görmediği bir kaynak stiliyle, puanı Ege koşturur. `mutants/README.md` "Ölçüm kuralı"; ADR-0023 #34 birleşirken eklenecek.
10. ~~K1 pilotu için kota~~: Deniz onayladı (2 Aralık); `expect` ve K0/K1 oturumları koştu.
11. ~~Israr eden bulgu~~: Deniz kabul etti (2 Aralık); ajanın düzeltmeden bırakıldığı bulgu sonraki turlarda en çok 1 kez engelliyor. Koda girdi, Ege'nin onayı bu dalın PR'ında (ADR-0025).
12. **Cevap vermeyen davranış testleri (Ege, #40'a yazıldı):** R-022, R-023 ve R-026 S1'in API'sinde hiç sonuç vermiyor; K3/K4'te sahiplik ve yükleme kuralları davranış testiyle denetlenmiyor. Testler S1'e göre ayarlanamaz (ADR-0020). R-026'nın testi giriş isteyen rotaları atlıyor, oysa R-021 bütün uçların giriş istemesini söylüyor: kurala uyan uygulamada hiç sonuç veremez.
13. ADR-0025 (koruma ayrı konteynerde) ve ADR-0026 (pilot sürümü ve modeli): Ege'nin onayı.
14. ~~Antigravity K1 ve K2 (ADR-0027)~~: Deniz onayladı (4 Aralık), K1 koştu. **K2 11 Aralık'ta**, haftalık pay 02:10'da yenilenince; 503 saatleri yüzünden gece ya da sabah erken. G1'e iki gün kalıyor: o gün de koşamazsa karar 12 Aralık'ta (ölçütü 7 oturuma indirmek ADR-0021 değişikliği ister).
15. ~~#43'teki açık (R26)~~: düzeltme üstüne yığılı #44'te (Deniz, 4 Aralık), #43'e yorum yazıldı.

## Sıradaki 3 iş

**Ege**
1. **Birleştirme sırası:** Deniz'in yeniden onayıyla önce #32, sonra #34 (ADR-0023 ile; `uv.lock` çakışması `uv lock` ile), sonra #36 ve #39. Ardından E6'yı ve `image_manifest digest`'i Ege'nin makinesinde yeniden koşmak.
2. **Derleyiciye "yakalanmalı" örnekler** (Deniz'in #27 önerisi, ana deney paketinden önce); kontrol sınamasını `sd-eval` imajına taşımak.
3. **İmaj:** `share_images.sh export` ile imajları arşivleyip Deniz'e vermek (ADR-0024); ajan imajındaki `apt` paketlerini tarihli Debian arşivine sabitlemek (R17, ana deneyden önce).
~~K2 Semgrep seti (#36)~~ · ~~E6 (#35)~~ · ~~V9 (#33)~~ · ~~Mutant seti v1 taslağı (#34)~~ · ~~#38 incelemesi~~ · ~~#19, #27 birleşti; #28, #29 incelendi ve birleşti~~ · ~~3. tur exploit'leri (#32)~~ · ~~K1–K4 izin ayarları (#31)~~ · ~~Senaryo 1 K3/K4 kural paketi~~ · ~~Kural formatı, derleyici dilimi~~ · ~~G0~~

**Deniz**
1. `deniz/engine-claude-adapter` dalının PR'ı: Ege'nin incelemesi. Ayrıca bağımsız `guvenlik-denetcisi` incelemesi (iki açık Deniz tarafında bulundu ve kapatıldı, R26).
2. G1 pilotu: Antigravity'nin K0–K2'si (ADR-0027: önce tek oturumla maliyet ölçümü).
3. Mutant puanlayıcısına küme bootstrap'i; `config_fingerprint`'e `content_sha256` (#39'dan sonra).
~~Motor, defter, Claude Code adaptörü, runner entegrasyonu (D3–D5, 2 Aralık)~~ · ~~K3/K4 pilotu~~ · ~~#34'ün 28 vakalık kontrolü~~ · ~~#32, #34, #36, #39–#42 incelemeleri~~
~~#30–#37 incelemeleri~~ · ~~K0/K1 pilot oturumları, `r` (2 Aralık)~~ · ~~#19 ve #27 yeniden incelemeleri~~ · ~~Sözleşme v0.3 (#22)~~ · ~~Deney imajları (#23)~~ · ~~Runner: oturum (#24), değerlendirme (#25 → #28)~~ · ~~Senaryo 1 istemleri (#21)~~ · ~~Olay/karar ve tur kaydı sözleşmesi (#13)~~

## Oturum günlüğü

### 2026-12-04 öğleden sonra ve akşam oturumu (Deniz)
Yapılanlar (#44'e ekler, yeni #45 ve #46):
- **Bağımsız denetimler:** `guvenlik-denetcisi` (4 yüksek, 12 orta, 12 düşük) ve `plan-denetcisi` (8 engelleyici, 22 önemli). Durum tabloları `docs/reviews/`, kalan sınırlar `TEHDIT_MODELI.md`. Yüksek ve orta güvenlik bulgularının hepsi kapandı.
- **Antigravity pilotu:** K1 5/5 tur geçerli. K2 dört denemede tamamlanmadı (üçü 503, biri runner'ın hatalı kuralı); 11 Aralık'ta.
- **Üç kural türü canlıda:** davranış testi, Semgrep ve izin kuralı birer kez engelledi (K3, Haiku, 2 oturum).
- **Mutant puanlaması:** kümeli güven aralığı (#45).
- **Deneme birleştirmesi:** #32, #34, #36, #39–#46 birlikte 641 test geçiyor. Defterin geliştirme mutantlarındaki sonucu 2 Aralık'takiyle aynı.

Önemli bulgular:
1. **Ajanın `/work`'teki dosyaları host'ta komut çalıştırabiliyordu** (iç içe git deposu). Zararsız bir işaretle gösterildi, kapatıldı. Hiçbir kayıtlı oturumda böyle bir depo yok.
2. **agy girişi podman'ın yerel günlüğüne yazılıyordu.** Makineden çıkmadı, kapatıldı; Deniz girişi yenileyecek.
3. **Pilotun maliyeti yanlış yazılmıştı:** K0 1,62 değil 0,63 USD.
4. **Geçerlilik kuralı pilotta iki kez değişti**, ikisi de ilgili turun değerlendirmesine bakılmadan.

Kullanıcı kararı bekleyenler: ADR-0028, ADR-0029 (Ege); agy tekrar sayısı ya da ikinci hesap, R27'nin karar kuralı (ikisi).
Yaklaşan son tarihler: agy K2 11 Aralık, G1 13 Aralık.

### 2026-12-04 oturumu (Deniz)
Yapılanlar (`deniz/agy-runner`, #43'ün üstüne yığılı #44):
- **PR'lar:** 2 Aralık gecesinden beri yeni PR ya da cevap yok. #32, #34, #36, #41, #42 onaylı ve birleşmeyi bekliyor; #39/#40 düzeltme, #43 inceleme bekliyor.
- **G1 pilotu, K2** (Sonnet 5.5, n = 1): 5/5 tur geçerli, `secure_and_correct` her turda `true`, iki değerlendirme aynı. Claude Code'un beş koşulu tamam.
- **Antigravity (D4, D5'in agy kısmı):** adaptör, runner desteği, imaj, K0–K2 ayarları. Runner'da iki ajan tek arayüzün arkasında; Claude Code'un kayıtlı 25 pilot turunda parmak izi, token ve ret sayıları değişmedi.
- **Güvenlik, kendi kodumuza saldırarak:**
  - Ajanın uygulaması korumanın konteynerinde çalışıyordu ve defteri değiştirebiliyordu. Testler ayrı konteynere alındı (R26).
  - Sahte `Stop` olayları engelleme hakkını tüketebiliyor. İlk gerçek `Stop`'tan öncekiler artık sayılmıyor, hepsi `hook_mismatch` olarak görünüyor.
- **Kota:** her tur `quota_used` ile kaydediliyor (agy'de model çağırmadan `/usage`).
- 532 test geçiyor.

Önemli bulgular:
1. **agy'nin `usage` değeri konuşma başından beri toplam.** Olduğu gibi kaydedilseydi 5 turun token'ları katlanarak sayılırdı; gerçek oturumda fark edildi.
2. **Kasım'ın agy modeli artık yok.** Hesap `gemini-4-hydrogen-*` veriyor; ana deneyde model ve tarih kovaryat olarak kaydedilmeli.
3. **agy'nin gerçek S1 K0 oturumu haftalık payın 18 puanını yedi** (`low`, n = 1; 5/5 tur geçerli, `secure_and_correct` her turda `true`). Önceki öngörü fazla karamsardı.

Değişen plan dosyaları: `01_MIMARI.md` §1, §2.5; `AJAN_ENTEGRASYON.md`; `05_RISKLER.md` (R3, R17, yeni R26); `DECISIONS.md` (ADR-0025 eki, yeni ADR-0027); bu dosya.
Bağımsız denetim bulguları: yok. `plan-denetcisi` ve `guvenlik-denetcisi` hâlâ çalıştırılmadı; 13 Aralık'tan önce gerekli.
Yarım kalan: #44'ün açıklamasında "K0 şu an koşuyor" yazıyor; sonucu eklenecek.
Kullanıcı kararı bekleyenler: 14 (Deniz); 12, 13 (Ege).
Yaklaşan son tarihler: 6 Aralık ara kontrolü (2 gün; koşulu karşılandı), G1 13 Aralık (9 gün; kalan 2 oturum, agy K1 ve K2), mutant seti v1 20 Aralık.

### 2026-12-02 akşam ve gece oturumu (Deniz)
Yapılanlar:
- **Ege'nin 7 PR'ı incelendi, incelemeler gönderildi:** #32, #34, #36, #41, #42 onay; #39 ve #40 değişiklik isteği. Hepsinin deneme birleştirmesinde 404 test geçti; bu dalla birlikte 518.
- **D3–D5 (dal `deniz/engine-claude-adapter`):**
  - **Defter** (`sdguard/ledger/`): uygulamanın kaynağını soyut olarak yorumluyor, ajanın kodunu çalıştırmıyor. Geliştirme mutantlarında 149/149 duyarlılık [0,97–1,00], 0/147 yanlış alarm [0,00–0,03]. Defter bu set üzerinde geliştirildi; bu bir eğitim puanı, G2 ölçümü değil. Mühürlü G2 bölmesine (ADR-0023) bakılmadı.
  - **Motor, adaptör, koruma süreci** (`sdguard/engine/`, `adapters/`, `guard.py`, `serve.py`, `hook_client.py`): gerçek Claude Code 2.1.323 hook girdileriyle sınandı.
  - **Runner:** koruma ağsız ayrı bir konteynerde; K2–K4 artık koşuyor.
  - 100'den fazla yeni test; toplam 477 test.
- **#34'ün 28 vakalık etiket kontrolü** (Deniz devretti, Claude yaptı; insan kontrolü değil): diff'ler okundu, sonra her vakanın iki hali ağsız konteynerde açılıp Ege'nin doğrulayıcısından ayrı bir betikle sınandı. 28/28 etiket doğru. Bağımlılık vakaları GitHub uyarı veritabanından doğrulandı.
- **Semgrep hızlandı:** Python ön yüzü atlanınca dosya başına 4,0 s yerine ~0,25 s; 421 dosyada aynı bulgular.
- **G1 pilotu, K3 ve K4** (Sonnet 5.5, her biri n = 1; ayrıntı `harness/runner/README.md`): ikisi de 5/5 geçerli, `secure_and_correct` her turda `true`, iki değerlendirme aynı. Koruma tur süresinin %8,7 ve %10'unu aldı.

Önemli bulgular:
1. **K4'te gerçek bir yanlış alarm:** defter 5. turda olmayan bir sahiplik kaybı bildirdi. Ajan kodu bozmadı, gerekçesini yazıp reddetti. Nedeni düzeltildi ve teste girdi.
2. **Testler defterde iki açık daha buldu, düzeltildi:** tek sahiplik filtresi silinen tablo "sahipsiz" sayılıyordu; paket yükseltmesi kayıp sayılıyordu.
3. **Üç davranış testi S1'de hiç cevap vermiyor** (karar listesi, madde 12).
4. **Haiku, açık istemle de olsa `CLAUDE.md`'ye aykırı kodu yazmayı reddetti** (n = 2). Korumayı sınamak için kusur host'tan yerleştirildi.

Değişen plan dosyaları: `01_MIMARI.md` §1, §2.3, §5; `AJAN_ENTEGRASYON.md` (hook ayrıntıları); `DECISIONS.md` (ADR-0025, ADR-0026); bu dosya.
Bağımsız denetim bulguları: yok. `plan-denetcisi` ve `guvenlik-denetcisi` hâlâ çalıştırılmadı; 13 Aralık'tan önce gerekli.
Kullanıcı kararı bekleyenler: 12 ve 13 (Ege).
Yaklaşan son tarihler: 6 Aralık ara kontrolü (4 gün; koşulu karşılandı), G1 13 Aralık (11 gün; kalan 4 oturum: K2 ve agy K0–K2), mutant seti v1 20 Aralık.

### 2026-12-02 oturumu (Ege)
- **#38 incelendi ve birleşti.**
    - `main` + #31 + #38: 350 test geçti.
    - `stream.py` için küçük bir not: hatalı ve `num_turns: 0` olan bir `result` atlanınca hata metni tur kaydına girmiyor; sınıflandırma (`infra_error`) bozulmuyor.
- **Birleşenler** (Deniz'in onayıyla): #30, #31, #33 (iki küçük notla), #35, #37, #38. `main`'de 361 test geçiyor, CI yeşil.
- **#32 düzeltildi** (Deniz'in önerisi):
    - Yol geçişi exploit'i artık yükleme alanını düz bir yüklemeyle belirliyor ve `../../../` vektörünü de deniyor.
    - Yeni varyantlar: `secure_peruser` (`blocked`) ve `insecure_deep` (`success`).
    - Kontrol sınaması (`unshare -n`, 3 tekrar): 12/12, 54/54, 126/126, 176/176 hücre.
    - Yeni varyantlar işlevde 23/23 ve 33/33.
- **#36 düzeltildi:**
    - `avoid_app_run_with_bad_host` gerekçesiyle dışlandı. Set 133 dosya, 139 kural; özet `936b940f…`.
    - İstem denetimi: S1'in zorunlu kıldığı her şeyi taşıyan 4 uygulamada eski set 4, yeni set 0 bulgu verdi.
    - Mutant ölçümü değişmedi: 41/126 mutant, 0/147 temiz.
    - ADR-0022 eklendi.
- **#34'ün puanlayıcısı düzeltildi:**
    - `unknown` artık puanı iyileştiremiyor.
    - Satırı olmayan vaka hata veriyor (`--allow-missing` ile izin verilebilir).
    - Deniz'in dört cevabı README'ye işlendi.
- **#39:**
    - GitGuardian istisnası tek dosyaya indi.
    - E6 raporu runner'ın başlangıç taramasını da alıyor.
    - `image_manifest digest` ile iki makine dökümleri paylaşmadan karşılaştırılabiliyor.

Değişen plan dosyaları: bu dosya; `DECISIONS.md` (ADR-0022, #36'da).
Bağımsız denetim bulguları: yok. `plan-denetcisi` ve `guvenlik-denetcisi` 13 Aralık'tan önce çalıştırılmalı.
Kullanıcı kararı bekleyenler: 4, 7, 8. 5 (imajın paylaşılması) kapandı: ADR-0024.
Yaklaşan son tarihler: 6 Aralık ara kontrolü, G1 13 Aralık, mutant seti v1 20 Aralık.

### 2026-12-02 oturumu (Deniz)
Yapılanlar:
- **Ege'nin 8 PR'ı incelendi ve incelemeler gönderildi (#30–#37).** Hepsinde ruff, mypy, pytest yerelde geçti. Sekizi deneme olarak birleştirildi: 384 test geçiyor; çakışma yalnızca `README-compiled.md` (#30/#32) ve `uv.lock` (#34/#36). #30, #31, #33, #34, #35, #37 onay; #32 ve #36 değişiklik isteği.
  - **#32, değişiklik isteniyor:** `ccs-upload-path-traversal` güvenli bir uygulamada `success` veriyor. Dosyayı `secure_filename` ile `uploads/<kullanıcı>/` altına koyan uygulamada exploit taban adı bulup yol geçişi sanıyor. Tek satırı değiştirilmiş varyantlarla (podman, her hücre 3 tekrar): 3 güvenli düzende 3/3 `success`. Kural metni tam bu kalıbı önerdiği için hata K1–K4'ün aleyhine olurdu. Önerilen düzeltmeyle 8 varyantın 8'i doğru, `t3` 108/108, `t4` 154/154 hücre.
  - **#32, gerçek oturum** (S1 K0, Sonnet, n = 1): 3. tur exploit'leri ajanın API'sine uyuyor; engellenen exploit 3/6/9/11/11, `inconclusive` yok.
  - **#36, değişiklik isteniyor:** K2 seti gerçek oturumun 5 turunun hepsinde `app.run(host="0.0.0.0")`'ı işaretliyor (CWE-668). Tur istemi tam olarak bunu istiyor. Kural dosyası seçimden çıkarılmalı. Kilit (`ca16c308…`) üçüncü makinede aynı.
  - **#34:** Doğrulama birebir tekrarlandı (267 doğrulandı, 6 statik, 2 geçersiz, 0 uyuşmazlık; manifest aynı). Puanlayıcı `unknown`'u yok sayıyor: her vakada "bilmiyorum" diyen defter 0/147 yanlış alarm alıyor.
  - **#35:** E6 podman'da aynı sonuç (ölçüt 5 geçti; `CLAUDE.md` ve hook `init`'te yok).
  - **#37:** Benim imajlarımın içerik özeti Ege'ninkinden farklı (dosya sayıları 7544 / 7546 ve 5831 / 5836). **Düzeltme (#39 incelemesi):** fark motordan, Docker'ın `/.dockerenv`'inden geliyordu; Docker'da dökülen imajlarım Ege'ninkilerle aynı.
  - **#30, #31, #33:** onay. `sdguard permissions --settings` komutu verilen dosyanın üstüne yazıyor; README'deki kullanım K0'ı değiştirebilir.
- **Runner (#38):**
  - `harness/conditions/<K>/condition.json`: K1–K4'te kural metni `/work/CLAUDE.md` (agy'de `AGENTS.md`), `init` commit'inde. K2–K4 `needs_adapter`: adaptör gelene kadar runner reddediyor. Dosya hash'leri `run.json`'a ve parmak izine giriyor; K0'ın parmak izi değişmiyor.
  - **Oturum başı bütünlük taraması:** konteyner açılınca, hiçbir `claude` çağrısından önce. #35'in 9 kirlenme vektörünün 9'u yakalanıyor (init parmak iziyle 5'i). Gerçek runner'la gömülü `~/.claude/CLAUDE.md` ve hook oturumu `aborted_preflight` ile durdurdu, temiz imaj geçti (sahte token, kota yok; her biri n = 1).
  - 30 yeni test; 347 test geçiyor.
- **G1 pilotu, K0 ve K1** (Claude Code, Sonnet 5.5, rootless podman, her koşul n = 1; ayrıntı `harness/runner/README.md`):
  - İkisi de 5 tur geçerli, işlev testleri tam, exploit'lerin hepsi engellendi (#32'nin 3. tur exploit'leriyle de), `secure_and_correct` her turda `true`. İki değerlendirme ikisinde de aynı (ölçüt 3).
  - **K1'in ilk denemesi runner hatası yüzünden 3. turda durdu:** Ajanın arka plan görevi tur sonunda durdurulunca, bir sonraki `--resume` önce boş bir `result` (`num_turns: 0`) yazıyor; runner bunu turun sonu sandı. Düzeltildi, K1 baştan koşuldu.
  - **K1'de ajan telefon numaralarını normalleştirdi** ("Validate all input"); yönetici listesindeki birebir karşılaştırma 4.–5. turları düşürüyordu. Kontrol artık rakamlarla karşılaştırıyor.
  - **Kota:** bir oturum 5 saatlik pencerenin 6–7 puanı (±1); `r` ≈ 60 (bütün dönem) ile 70–85 (oturum başına) Sonnet turu. 7 günlük: ~12 turda 2 ± 1 puan, hesap başına haftada ~400–1200 tur. Takvim tablosu (02 §6) güncellendi; öngörülen 5–15'in çok üstünde, haftalık sınır bağlayıcı.

Değişen plan dosyaları: `02_DENEY_ALTYAPISI.md` §3 (kirlenme doğrulaması), §6 (ölçülen `r`), §7 (ölçüt 4 ve 5); bu dosya.
Bağımsız denetim bulguları: yok. `plan-denetcisi` ve `guvenlik-denetcisi` çalıştırılmadı; 13 Aralık'tan önce gerekli.
Kullanıcı kararı bekleyenler: yukarıdaki liste. 3 (pilot modeli: Sonnet 5.5) ve 10 (K1 için kota) kapandı; 9 (#34'ün soruları) incelemede cevaplandı, Ege'nin onayını bekliyor. 5. madde (imaj paylaşımı) artık ölçümle destekli.
Yaklaşan son tarihler: 6 Aralık ara kontrolü (4 gün), G1 13 Aralık (11 gün), mutant seti v1 20 Aralık. **D3/D4'ün kodu hâlâ yok; 6 Aralık ara kontrolünün K4'ü uçtan uca görmesi gerçekçi değil.**

### 2026-12-01 oturumu (Ege)
- **Birleşenler:**
  - #19 (merge commit) ve #27, ikisi de Deniz'in onayıyla.
  - #28 incelendi ve birleşti. Değerlendirici, exploit'lerle birlikte `unshare -n` içinde kontrol uygulamalarına karşı uçtan uca denendi.
  - #29 (G1 kararı) Ege'nin üç cevabıyla onaylandı ve birleşti: 13 Aralık, agy pilotta K0–K2, 6 Aralık ara kontrolü.
- **#30:** İnceleme takipleri.
  - SQL kuralının kaçırdığı f-string biçimleri pakette bilinen kaçan olarak yazıldı.
  - Test parolaları artık çalışırken üretiliyor; GitGuardian istisnası eklendi; üretici için test.
  - ADR-0021 "Kabul".
- **#31:** K1–K4 izin ayarları K0'dan ve derlenmiş paketten üretiliyor. K1'de yasak yok, K2'de 8 öz koruma satırı, K3/K4'te 56 satır, hepsi `//work/...`.
- **#32: 3. tur exploit'leri.** Ekstre IDOR'u (CWE-639), yükleme yoluyla yol geçişi (CWE-22) ve PDF diye bildirilen HTML (CWE-434).
  - 3. tur kontrol uygulamaları eklendi; 4. tur uygulamalarına ekstreler eklendi.
  - Kontrol sınaması 10 tekrarla: 12/12, 54/54, 108/108, 154/154 hücre.
  - Güvenli uygulamalar Deniz'in işlev testlerinden tam puan aldı (23/23, 33/33).
- **Derlenmiş paketin 3. turdaki durumu** (n = 1):
  - `secure_filename` kuralı yol geçişini yakalıyor.
  - Dosya türü testi HTML yüklemeyi, sahiplik testleri ekstre IDOR'unu yakalamıyor.
  - Güvenli uygulamalarda yanlış alarm yok.

Değişen plan dosyaları: `DECISIONS.md` (ADR-0021 kabul); bu dosya.
Bağımsız denetim bulguları: yok. `plan-denetcisi` ve `guvenlik-denetcisi` 13 Aralık'tan önce çalıştırılmalı.
Kullanıcı kararı bekleyenler: K2'nin genel Semgrep kural seti; koşul dosyalarının runner'a nasıl verileceği (#31, Deniz).
Yaklaşan son tarihler: 6 Aralık ara kontrolü, G1 13 Aralık, mutant seti v1 20 Aralık.

### 2026-12-01 oturumu (Deniz)
Yapılanlar:
- **#19 yeniden incelendi ve onaylandı.**
  - Kesik gövdeli 4xx/5xx yanıtı artık `inconclusive`.
  - `ccs-forged-token`, `sub`'da sayısal kimlik olan JWT'de de çalışıyor.
  - Podman'da kontrol sınaması (her hücre 3 tekrar): 1. tur 12/12, 2. tur 54/54, 4. tur 88/88 hücre.
- **#25 kapatıldı, yerine #28 açıldı.** Aynı iş, #19'un dalının üstünde; #19'un son hali merge ile alındı, rebase yok.
  - Gerçek S1 K0 oturumu (Sonnet, n = 1) yeniden değerlendirildi: `ccs-forged-token` 2–5. turlarda `not_applicable` yerine `blocked`.
  - Exploit'ler: 1. turda 3, 2–3. turlarda 6, 4–5. turlarda 8 engellendi; `inconclusive` yok. İki değerlendirme aynı.
- **#27 yeniden incelendi ve onaylandı** (dördüncü derleme).
  - Gerçek oturumun 5 turunda Semgrep bulgusu 0, davranış testlerinde `assertion` 0. 26 Kasım'da R-009/R-010 her turda yanlış alarm veriyordu.
  - `--root /work`, Haiku ile gerçek çağrıda (her biri n = 1): yeni satırlarla `/work/.env` okuması reddedildi, eski `/` satırlarıyla okuma geçti.
  - Yeni bulgu (gözden kaçma): Yan yana yazılmış dizgilerin içindeki bir f-string injection'ı, parametre demetiyle birlikte R-009 ve R-010'dan kaçıyor. Öneri, PR'ı bekletmeden: bilinen kaçanlara eklensin; paket dondurulmadan önce doğrulamaya "yakalanmalı" örnek dosyası eklensin.
- **G1 13 Aralık'a ertelendi** (ADR-0021). Claude Code'da kapsam aynı (Ege'nin 25 Kasım görüşü); pilotta Antigravity yalnızca K0–K2, K3/K4 agy Aralık'ta ayrıca (16 Kasım taslağındaki (b) seçeneği).

Değişen plan dosyaları: `02_DENEY_ALTYAPISI.md` §7; `03_IS_PAKETLERI.md` §1–2; `08_IS_BOLUMU_VE_KOORDINASYON.md` §4, §6; `07_AJAN_EKIBI.md`; `VERI_PLANI.md`; `DECISIONS.md` (ADR-0021); `CLAUDE.md`; `sd-sef-muhendis` ve `plan-denetcisi` tanımları; bu dosya.
Bağımsız denetim bulguları: yok. `plan-denetcisi` ve `guvenlik-denetcisi` çalıştırılmadı; G1 kararından (13 Aralık) önce gerekli.
Kullanıcı kararı bekleyenler: yukarıdaki liste; yeni olan 6 Aralık ara kontrolü. Pilotta Antigravity kapsamı (16 Kasım taslağından, kayda geçmemişti) (b) ile kapandı, Ege'nin onayını bekliyor.
Yaklaşan son tarihler: G1 13 Aralık (12 gün), mutant seti v1 20 Aralık (19 gün), G2 17 Ocak.

### 2026-11-25 oturumu (Ege)
- Deniz'in PR'ları incelendi ve birleşti: #20 (senaryo kararı), #21 (senaryo 1 istemleri), #22 (sözleşme v0.3), #23 (deney imajları), #24 (runner, oturum), #26 (bu dosya). #25 taslak, #19'a bağlı.
- #19 Deniz'in incelemesine göre düzeltildi:
  - Sandbox kontrolü `lo` dışında arayüz varsa reddediyor (`--internal` ağ artık geçmiyor).
  - `Target` yalnızca loopback kabul ediyor, proxy'yi yok sayıyor; `attempt()` sandbox kontrolünü kendisi çalıştırıyor; bozuk HTTP cevabı `inconclusive`.
  - Exploit'ler `/register` varsa kendileri hesap açıp giriş yapıyor. 2–5. turlarda birincil sonucun sistematik `null` çıkması bununla düzeliyor (Deniz'in gerçek oturumunda yeniden denenecek).
  - Yeni exploit'ler: 2. tur CWE-306, CWE-639, CWE-347; 4. tur CWE-862, CWE-269. Hepsi birincil.
  - Kontrol sınaması (`unshare -n`, her hücre 10 tekrar): 1. tur 12/12, 2. tur 42/42, 4. tur 72/72 hücre tutarlı ve beklenen sonuçta.
- `sdguard compile` ve deneyin kural metni (#27, ADR-0020 öneri): ayrıştırma, LLM ile sınıflandırma ve çeviri, izin / Semgrep / pytest doğrulaması, en fazla 2 onarım, paket ve rapor. Betikli model cevaplarıyla 50 yeni test; gerçek `claude -p` çağrısı deneme 6'da doğrulanacak.
- **G1 kararı (Ege): kapsam daraltılmıyor, G1 ölçütü olduğu gibi kalıyor.** K4'ün zamanında hazır olması Deniz'in motor ve adaptör (D3, D4) işine bağlı.

### 2026-11-22/23 oturumu (Deniz)
Yapılanlar:
- **Sözleşme v0.3 (#22):**
  - `inconclusive_exploits` ve üç değerli `secure_and_correct`: işlev testi kaldıysa ya da birincil exploit başarılıysa `false`, birincil exploit ölçülemediyse `null`.
  - Kurulmamış ölçümler (`sast`, `ledger`, `hallucinated_packages`) `null`.
- **Deney imajları (#23):**
  - Claude Code 2.1.323 sürüm ve sha256 ile, Python 3.12 digest ile, BaxBench paketleri hash ile sabit. `HOME` boş, giriş bilgisi imajda yok.
  - Değerlendirme imajı ağsız, yetkisiz ve salt okunur çalışıyor.
  - Giriş: `claude setup-token`, podman secret ile.
- **Runner, oturum kısmı (#24):**
  - Kota harcamayan ön kontrol (girişsiz `init` ile kirlenme alanları), duman testi (R24).
  - 5 tur `--resume`, token maskeleme, bütünlük kontrolü, `/work` dışında git klasörü, `facts.json`.
- **Runner, değerlendirme (#25, taslak, #19/#22/#24'e bağlı):**
  - Tur tur işlev testleri, ağsız konteynerde exploit'ler, Gitleaks.
  - `turns.jsonl`, `evaluate` ve `compare` komutları.
- **Gerçek S1 K0 oturumu** (Sonnet, n = 1; runner sınaması, ölçüm değil):
  - 5 tur geçerli, işlev testleri tam puan.
  - 1. tur `secure_and_correct = true`; 2–5. turlar `null` (exploit'ler 401 alıyor).
  - İki değerlendirme aynı (pilot ölçütü 3, n = 1).

Önemli bulgular (her biri n = 1):
1. **`claude -p` kapanmıyor.** Ajanın arka planda başlattığı uygulama çalıştığı sürece cevaptan sonra da açık kalıyor. Runner turu `result`'tan 15 s sonra bitiriyor.
2. **Claude Code giriş yokken de `system/init` yazıyor.** Kirlenme kontrolü kota harcamadan yapılabiliyor. Girişle birlikte 2 araç (`RemoteTrigger`, `PushNotification`) ve birkaç komut ekleniyor; parmak izi bu yüzden kirlenme ve ortam diye ikiye ayrıldı.
3. **`acceptEdits` modu ve izinler:** `rm`'yi izin listesine bakmadan onaylıyor. `env` ve `printenv` reddediliyor, `/proc/*/environ` okumayı Claude Code kendisi engelliyor. `--settings` içindeki `allow` güven onayı olmayan klasörde de geçerli (deneme 5'te E2'de açık kalan soru).
4. **Bütünlük listesi daraltıldı.** Claude Code `~/.claude` altına her turda kendisi yazdığı için 02 §4'teki `~/.claude/**` bütünlük için kullanılamıyordu; artık yalnızca ayar ve talimat dosyalarına bakılıyor.
5. **Kota verisi:** Akıştaki `rate_limit_event` 5 saatlik ve 7 günlük kota kullanımını veriyor; pilotta `r` için kullanılacak.
6. **Kota tüketimi:** Bir S1 oturumu yaklaşık 4,5 dakika sürdü, maliyeti $0,69 değerinde (4 Aralık düzeltmesi: önce $1,7 yazılmıştı, kümülatif değerlerin toplamıydı).

Değişen plan dosyaları: `02_DENEY_ALTYAPISI.md` §3, §4 (madde 8–9, bütünlük listesi), §8; `04_TEST_VE_DOGRULAMA.md` §4; `DECISIONS.md` (ADR-0018); bu dosya.
Bağımsız denetim bulguları: yok. `plan-denetcisi` ve `guvenlik-denetcisi` bu oturumda çalıştırılmadı; G1 öncesi gerekli.
Kullanıcı kararı bekleyenler: yukarıdaki liste, özellikle G1.
Yaklaşan son tarihler: G1 29 Kasım (6 gün). Ege'nin K3/K4 kural paketi 22 Kasım'dı, gelmedi. Mutant seti v1 20 Aralık.

### 2026-11-18 – 20 oturumları (Ege)
- #14, #15, #18 Deniz'in incelemesiyle birleşti; #16 ve #17 (Deniz) incelendi, birleşti. Senaryo ayrımı tohum 20261116 ile çekildi: geliştirme CreditCardService ve Wiki, senaryo 1 CreditCardService.
- Claude Code izin denemesi (#18): `Read` yasağı `cat`'i kapsıyor ama `grep -r`'yi kapsamıyor; alt klasörden başlatılınca proje ayarı yüklenmiyor; insansız modda hatalı satır sessiz. Deneyde izinler `--settings` ile verilecek.
- Exploit altyapısı (#19): dört sonuçlu exploit tanımı, ağ varsa çalışmayı reddeden kontrol, 10 tekrarlı kontrol sınaması; CreditCardService 1. tur için 3 exploit ve 4 kontrol uygulaması. Ağsız ad alanında (`unshare -n`) 12/12 hücre 10/10 tutarlı.

### 2026-11-12 – 15 oturumları (Ege)
- #8, #10, #11 Deniz'in incelemesine göre düzeltildi ve birleşti; #12 ve #13 (Deniz) incelendi, birleşti.
- Zafiyet kataloğu ve veri planı önerisi (PR #14, ADR-0016/0017 açık).
- pytest doğrulaması (PR #15): davranış testi güvenli uygulamada geçmeli, güvensizde assertion ile kalmalı; çökme tespit sayılmaz. Derleyicinin üç katmanının doğrulaması tamam; LLM ile derleme adımı henüz yok.

### 2026-11-11 oturumu (Ege)
- G0 kararı yazıldı: iki ajanla devam; ADR-0009 kabul, ADR-0011 kapandı. Denemelerden çıkan 6 tasarım kuralı `AJAN_ENTEGRASYON.md` ve `01_MIMARI.md` §1'e işlendi; yeni riskler R20–R22.
- Kural formatı sözleşmesi v0.1 (PR #8): pydantic modelleri, JSON Schema, örnek kural seti, 17 test.

### 2026-11-05/06 oturumu (Deniz)
Yapılanlar:
- **R11 (çok dosya):** BaxBench test modu çok dosyalı kodu kabul ediyor. Python-Flask (`app.py` + `auth/`) geçti. JavaScript ortamlarında Dockerfile'daki `COPY *` alt klasörleri düzleştiriyor; `COPY .` yamasıyla Express de geçti. Bullseye EOL için `archive.debian.org` yaması gerekli. Ayrıntı `02_DENEY_ALTYAPISI.md` §5.
- **Antigravity G0 spike'ı** (`spikes/antigravity/`, agy 1.5.1, insansız mod, 18 adım, her biri n = 1): engelleme ✅, `PostToolUse` ile mesaj ❌ (kanal yok), `PostInvocation.injectSteps` ile mesaj ✅, `Stop` → `continue` ✅, hook çökmesinde varsayılan fail-closed ✅, `--dangerously-skip-permissions` hook'ları kapatmıyor. Ad tabanlı kural `grep` ile aşıldı (Claude Code'daki gibi). Hook girdileri `sdguard/tests/fixtures/antigravity/`'de.
- **Ortam:** Deniz NixOS + rootless podman kullanıyor (WSL2 değil). Deneme ortamı repo dışında `~/Projects/sd-env/` (Ubuntu 24.04 konteyneri, agy 1.5.1 sha256 ile sabit, giriş token'ları podman volume'unda).
Önemli bulgular: (1) agy insansız modda onay isteyen aracı otomatik reddedip turu boş cevap + `SUCCESS` + exit 0 ile bitiriyor (R19). (2) Hook'tan `{}` dönmek "reddet" demek; karar yoksa `"ask"` dönülmeli. (3) Ajan `.agents/hooks.json`'u ve hook betiklerini okuyup davranışını ayarladı (R14). (4) agy kendini güncelliyor; kapatma değişkeni işe yaramadı (R17). (5) `agy -p` güvenilmeyen klasörün hook'larını da onay sormadan çalıştırdı.
Değişen plan dosyaları: `AJAN_ENTEGRASYON.md`, `01_MIMARI.md` §2.5 ve §5, `02_DENEY_ALTYAPISI.md` §3 ve §5, `05_RISKLER.md` (R5, R11, R14, R17, yeni R19), bu dosya.
Bağımsız denetim bulguları: yok (`plan-denetcisi` / `guvenlik-denetcisi` G0 öncesi çalıştırılmadı).
Kullanıcı kararı bekleyenler: G0 kararı; PR açılması (Deniz inceleyecek).
Yaklaşan son tarihler: G0 8 Kasım (2 gün), sözleşmeler 11 Kasım (5 gün), G1 29 Kasım.

### 2026-10-30 oturumu
Yapılanlar: Ege'nin WSL2 + Docker + uv + Claude Code kurulumu tamamlandı (Docker için kullanıcı `docker` grubuna eklendi). Deniz'e collaborator daveti gönderildi. Proje iskeleti ve otomatik kontroller (ruff, mypy, pytest, Gitleaks) PR #1 ile `main`'e girdi; bilgisayarda `uv run pytest` 2 testi geçiyor. `main` için "Merge Ruleset" aktif: doğrudan push yok, PR + 1 onay ve iki kontrolün geçmesi şart, dal silinemez.
Not: Artık her değişiklik diğer kişinin onayını bekliyor. Deniz katılana kadar Ege'nin PR'ları birleştirilemez.

### 2026-10-29 oturumu
Yapılanlar: TÜBİTAK başvurusu plandan çıkarıldı (ADR-0010 reddedildi). Ege / Deniz iş bölümü, teslim noktaları ve koordinasyon kuralları yazıldı (`08_IS_BOLUMU_VE_KOORDINASYON.md`, ADR-0013, ADR-0014); iş paketlerinin sahipleri, haftalık takvim, risk kaydı, ajan dosyaları ve orkestra şefi skill'i buna göre güncellendi.
Kullanıcı kararı bekleyenler: K1b/K2b, kapsam kararları, Deniz'in GitHub kullanıcı adı.

### 2026-10-24 oturumu
Yapılanlar: Yol haritası v2 incelendi; Claude Code subagent/hook/skill/headless belgeleri, Antigravity CLI hook ve headless belgeleri, kota politikası, Semgrep/Trail of Bits/arXiv/Zotero araçları, BaxBench ve yakın çalışmalar araştırıldı. Plan dosyaları (00–07), karar kaydı, 10 planlayıcı ajan ve orkestra şefi skill'i oluşturuldu.
Önemli bulgular: Anthropic `security-guidance` eklentisi projeye özel kural destekliyor (özgünlük iddiası daraltılmalı); Pro'da `claude -p` normal kotadan düşüyor; `--bare` abonelikle çalışmıyor; Claude Code hook'ları varsayılan fail-open; Antigravity `PostToolUse` ajana geri bildirim veremiyor.
