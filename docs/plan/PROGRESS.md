# İlerleme

## Durum özeti
- **Faz:** G0 geçildi (11 Kasım); ürün kodu başladı
- **Aktif kapı:** G1 · Pilot · **13 Aralık 2026** (29 Kasım'dan ertelendi; pilotta Antigravity yalnızca K0–K2; ADR-0021)
- **Sonraki teslim noktası:** Mutant seti v1 (Ege → Deniz) · 20 Aralık. Senaryo 1'in K3/K4 kural paketi #27'de 1 Aralık'ta onaylandı, birleşmeyi bekliyor.
- **Takvim durumu: G1'in ölçütü (`02_DENEY_ALTYAPISI.md` §7: Claude Code'da 5 koşul + Antigravity'de K0–K2 = 8 oturum) 13 Aralık için de sıkışık.**
  - **Hazır:** Runner, oturum ve değerlendirme (#24, #28); S1 exploit'leri 1., 2. ve 4. tur (#19); K3/K4 kural paketi (#27); K0 koşulu; pilot ölçütü 3 (değerlendirme belirlenimci, n = 1).
  - **Eksik:** Motor ve Claude Code adaptörü (D3, D4) başlamadı, repoda kodu yok; K2–K4 bunlara bağlı. K1–K4 koşul klasörleri. Antigravity tarafı: runner yalnızca Claude Code'u koşuyor; agy için runner desteği ve K2'nin genel Semgrep hook'u gerekiyor; agy kotası dar. K3/K4 için agy adaptörü G1'den sonra, Aralık'ta. 3. tur exploit'leri. Kirlenme testi (pilot ölçütü 5).
  - **Kayma Aralık'tan düşüyor:** Derleyici v1, defter v1, Antigravity adaptörü ve mutant seti (20 Aralık) aynı iki haftaya sıkışıyor. G2 (17 Ocak) şimdilik aynı; 13 Aralık'ta yeniden bakılacak.

## Kullanıcı kararı bekliyor
1. **G1 ara kontrolü (öneri):** 6 Aralık'ta D3/D4 K4'ü Claude Code ile uçtan uca koşturmuyorsa, 13 Aralık'ı beklemeden kapsam daraltma yolu seçilsin (ör. önce yalnızca Claude Code, 5 koşul).
2. ~~Pilotta Antigravity kapsamı~~: (b) seçildi (Deniz, 1 Aralık; Ege'nin onayı #29'da, ADR-0021). Pilotta agy yalnızca K0–K2; K3/K4 agy adaptörle Aralık'ta ayrıca denenir. Seçenekler (a) minimal agy hook'u ve (c) adaptörü öne çekmekti; madde 16 Kasım'daki bir taslaktan, kayda hiç geçmemişti.
3. **Pilot modeli** (`--model`): Runner'ın varsayılanı `claude-sonnet-5-5` (senaryo 1 denemelerindeki model).
4. **Yerleşik skill ve komutlar:** Temiz `HOME`'da da 18 skill ve 48 komut var (`security-review` dahil). Öneri: olduğu gibi bırakmak; kapatılırsa bütün koşullarda (`harness/docker/README.md`, V3a).
5. **İmajın paylaşılması:** Ajan imajı bir kez kurulup iki makineye `save`/`load` ile dağıtılsın; yoksa `config_fingerprint` makineye göre değişir.
6. **K1 kural metni:** Senaryo 1'in yazılı güvenlik kurallarını kim yazacak? K1 ve K3/K4 aynı metinden çıkar. #27'deki ADR-0020 tek bir metin öneriyor (`harness/rules/`).
7. K1b ve K2b koşulları (ADR-0004, ADR-0005) — G1 öncesi.
8. Ölçülecek zafiyetler (ADR-0016) ve veri düzeni (ADR-0017): `ZAFIYET_KATALOGU.md` §8, `VERI_PLANI.md` §9.

## Sıradaki 3 iş

**Ege**
1. **K2'nin genel Semgrep kural seti:** hangi set, repoya sabitlenmiş biçimde. Bunun üstüne E6 kirlenme testi (pilot ölçütü 5); Docker'da `check_exploits.sh` ve imaj denemesi (#23, V9).
2. **Mutant seti v1** (20 Aralık, Deniz'in defterini ölçer): `libcst` mutasyon operatörleri; S1 kontrol uygulamaları ve gerçek oturum kodu üzerinde.
3. **Derleyiciye "yakalanmalı" örnekler** (Deniz'in #27 önerisi, ana deney paketinden önce); kontrol sınamasını `sd-eval` imajına taşımak.
~~#19, #27 birleşti; #28, #29 incelendi ve birleşti~~ · ~~3. tur exploit'leri (#32)~~ · ~~K1–K4 izin ayarları (#31)~~ · ~~Senaryo 1 K3/K4 kural paketi~~ · ~~Kural formatı, derleyici dilimi~~ · ~~G0~~

**Deniz**
1. Motor ve `auth` invariant'ı, Claude Code adaptörü (D3, D4): K2–K4'ün ve 13 Aralık'ın kritik yolu.
2. G1 pilot oturumları (S1; K0, K1) ve kota ölçümü (`rate_limit_event`'ten gerçek `r`); K1 koşul klasörü ve yerleşik `agents-md` eklentisinin AGENTS.md'yi nasıl yüklediği.
3. Belge borçları: `AJAN_ENTEGRASYON.md`'ye `--settings` dosyasındaki `/` yollarının nereye bağlandığı (1 Aralık Haiku denemesiyle), `DECISIONS.md`'ye Claude Code 2.1.323 kaydı, `stopped_after_result` notu.
~~#19 ve #27 yeniden incelemeleri~~ · ~~Sözleşme v0.3 (#22)~~ · ~~Deney imajları (#23)~~ · ~~Runner: oturum (#24), değerlendirme (#25 → #28)~~ · ~~Senaryo 1 istemleri (#21)~~ · ~~Olay/karar ve tur kaydı sözleşmesi (#13)~~

## Oturum günlüğü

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
6. **Kota tüketimi:** Bir S1 oturumu yaklaşık 4,5 dakika sürdü, `total_cost_usd` toplamı yaklaşık $1,7 değerinde.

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
