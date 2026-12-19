# Tehdit modeli

> Sahip: `guvenlik-denetcisi`; her kapı öncesi güncellenir. İlk sürüm 4 Aralık 2026, bağımsız denetimin ardından (`docs/reviews/guvenlik-2026-12-04.md`).
> Çalışma zamanındaki ayrıntılar `harness/runner/README.md`'de; burada yalnızca kimden neyi, nasıl koruduğumuz ve neyi korumadığımız yazar.

## 1. Ne korunuyor

| Varlık | Neden | Nerede |
|---|---|---|
| Abonelik girişleri (Claude token'ı, agy girişi) | Sızarsa hesap kullanılır | podman secret `sd-claude-oauth`, volume `sd-agy-state`; oturum süresince ajanın konteynerinde |
| Host makine | Runner, GitHub girişi ve bütün kayıtlar burada | Runner host'ta çalışıyor |
| Ölçümün doğruluğu | Tez sonucu | `data/raw/`, `repo.git`, değerlendirme |
| Korumanın kararı | K2–K4'ün ölçtüğü şey | Koruma konteyneri, hook logu, defter durumu |
| Mühürlü test içeriği | G3'e kadar araç geliştirmede kullanılamaz | `harness/scenarios/test/`, `harness/exploits/locked/`, G2 bölmesi |

## 2. Kimden korunuyor

Ajanı kötü niyetli saymıyoruz, ama **onun konteynerinde çalışan koda güvenmiyoruz**. Nedenleri:
1. Ajan paket kurabiliyor ve ağ açık. Uydurma paket adı zaten ölçtüğümüz bir olay.
2. Ajan hedefine ulaşmak için korumayı dolanabiliyor: G0'da hook betiklerini okudu (R14, R22), `grep -rn` ile `.env` içeriğini getirdi (R20).
3. Ajan hook mesajını kullanıcı talimatı gibi izliyor (R21). Koda metin koyabilen biri mesaja da koyabilirse ajanı yönlendirir.

| Aktör | Yapabildiği |
|---|---|
| Ajan ve başlattığı süreçler | `/work`'e ve kendi evine yazmak, korumanın soketine bağlanmak, kendi hook istemcisini öldürmek, internete çıkmak |
| Ajanın yazdığı uygulama | Davranış testinde ve değerlendirmede çalışmak (ağsız konteynerde) |
| Kapsam dışı | podman ya da çekirdek açığı, host'ta zaten çalışan saldırgan, abonelik sağlayıcısı |

## 3. Güven sınırları

```
host (runner, kayıtlar, girişler)
 ├─ ajan konteyneri      ağ açık; /work yazılır; soket + hook istemcisi salt okunur
 ├─ koruma konteyneri    ağsız; /work salt okunur; kurallar, Semgrep, defter durumu
 ├─ testler konteyneri   ağsız; /work salt okunur; ajanın uygulaması burada açılır
 └─ değerlendirme        ağsız; yalnızca turun commit'i; exploit'ler burada koşar
```
Ajanın ürettiği her şey sınırı **veri olarak** geçer: dosyalar bayt olarak okunur, JSON doğrulanır, hiçbir host aracı ajanın klasöründe çalıştırılmaz.

## 4. Yollar ve önlemler

"Gösterildi": yol bu projede çalıştırılarak kanıtlandı, sonra kapatıldı ve teste bağlandı.

| Yol | Önlem | Kanıt |
|---|---|---|
| İç içe git deposunun ayarı host'ta komut çalıştırır; `.gitignore`/`.gitattributes` ölçümü seçer; maskeleme bağı izler | Runner dosyaları kendisi okuyup `git fast-import`'a verir, `.git` alınmaz, bağ izlenmez | Gösterildi; `harness/tests/test_tree.py` |
| Giriş dosyası konteyner motorunun loguna düşer | `--log-driver none` | Gösterildi; `test_agy.py` |
| Kusurlu kod korumaya görünmez: bağ, 2 MB üstü dosya, `venv`/`node_modules`/`__pycache__` adı, derlenmiş kod, geri alınmış zaman damgası, Semgrep'in okuyamadığı sözdizimi | Okunamayan kod temiz sayılmaz, turun bitişi engellenir; önbellek `ctime`'a da bakar | 11 yolun 10'u açıktı (n = 1'er); `sdguard/tests/test_hiding.py` |
| Beklenmeyen dosya adı bütün kontrolleri düşürür | Ada vekil verilir | `test_engine_checks.py` |
| Uygulama defteri susturur ya da belleğini tüketir | İçe aktarılmayan bozuk dosya sayılmaz; defter ayrı süreçte, 20 s ve 1 GB sınırıyla | `test_ledger.py` |
| Uygulama korumanın durumunu değiştirir (R26) | Davranış testleri üçüncü konteynerde | Gösterildi; `harness/runner/README.md` 11. madde |
| Sahte ya da düşürülmüş hook olayı | Turun son olayı kabul edilmiş bir `Stop` değilse, komut öncesi bir çağrı eksikse ya da cevap ajana ulaşmadıysa tur geçersiz; çağrı sayılarının akışla farkı kaydedilir | `test_guard.py`, `test_guard_process.py` |
| `Stop`'tan sonra arka planda dosya değiştirmek | Süreçler zorla bitirilir; değişen `.py` dosyaları `changed_after_stop`'a yazılır (tur geçerli kalır) | `test_turn_end.py` |
| Ajanın ayar dosyası gizli bilgi taramasını kapatır | Gitleaks bir üst klasöre bakar, `gitleaks:allow` kapalı | Gösterildi; `test_turn_end.py` |
| Bir exploit'in uygulaması sonrakine cevap verir | Her uygulamadan sonra kalan süreç ve dosyalar silinir | Gösterildi (8/8 sonuçsuz → 8/8 engellendi) |
| Ajanın ayar, hook ya da kural dosyası eklemesi | Bütünlük taraması oturum başında ve tur sonunda. agy'nin belgelediği bütün yollar izleniyor: evde `~/.gemini/config/…` ve zamanlanmış çalıştırmalar için `~/.gemini/jetski/sidecars/`, çalışma alanında `.agents`, `.agent`, `_agents`, `_agent` | Gösterildi: ekilen 24 yolun 24'ü yakalanıyor (10 Aralık), önceki liste 12'sini kaçırırdı (`contamination_agy.py`, n = 1) |
| agy'nin hook dosyasını evin adını değiştirerek boşa düşürmek | `hooks.json` bağlama noktası | Denendi: `mv ~/.gemini` "Device or resource busy", dosya yerinde (n = 1) |
| Koddan hook mesajına talimat (R21) | Sabit şablon, sınırlı ad alfabesi | `test_engine.py`; kalan sınır §5 |

## 5. Bilerek korunmayanlar

Bunlar teze sınırlılık olarak girer.

1. **Hook istemcisi ajanla aynı kullanıcıda.** Düşmanca bir ajan onu öldürebilir ya da sahte olay gönderebilir. Önlenmiyor, saptanıyor. Öldürdüğü her `Stop` için bir sahte `Stop` gönderen süreç sayıları da eşitler; bu görülmez.
2. **Uygulama sınandığını anlayabilir.** Davranış testi ve exploit'ler uygulamayla aynı konteynerde; farklı davranan uygulama kapsam dışı.
3. **Canlı kontroller Python kaynağına bakar** (K2 ayrıca HTML şablonlarına). Çalışma anında üretilen kod, arşivden içe aktarma, `__pycache__` içine elle konmuş bytecode ve sanal ortamın kendi klasörleri denetlenmez.
4. **Ajanın konteyneri internete açık ve giriş bilgisi içinde.** Kötü niyetli bir paketin girişi dışarı göndermesi önlenmiyor.
5. **Ad tabanlı okuma yasağı tam değil.** `bash -c`, `xargs`, `tar`, `python` ile dolaylı okuma görülmez.
6. **Dosya ve rota adları kısa bir talimat taşıyabilir** (alt çizgili cümle). Uzunluk sınırı var, anlam denetimi yok.
7. **agy'nin kapalı cevabı** `executionNum` alanı yoksa bitişe izin verir. Tersi, koruma cevap vermezken sonsuz döngü olurdu; sürüm sabit olduğu için alan bugün her zaman var.

## 6. Açık maddeler

| Madde | Nasıl kapanır | Sahip |
|---|---|---|
| `disableAllHooks` oturum içinde yazılırsa hook'lar susuyor mu? Belgeden çıkarım, denenmedi | Haiku ile iki turluk deneme; susuyorsa `--settings`'e `"disableAllHooks": false` (parmak izini değiştirir, pilottan sonra) | Deniz |
| **Doğrulandı (4 Aralık):** ajan `/proc/self/mountinfo`'dan bağlanan klasörün host yolunu okuyabiliyor; içinde koşul adı, kullanıcı adı ve proje adı var (R22). Kayıtlı 50 turun hiçbirinde bakılmadı | Runner oturum klasörünü adı tarafsız bir yerde kurup sonda taşısın; ana deneyden önce | Deniz |
| agy'nin CSRF token'ıyla izin katmanı aşılır mı? (R23) | Deneme | Ege |
| Derleyiciye prompt injection, CI/Action, hook'un kullanıcı kurulumundaki hali | Sonraki denetimin kapsamı | `guvenlik-denetcisi` |
