# Mutant seti C (RQ3)

> Sahibi: Ege · Deniz'e teslim: **20 Aralık 2026** (v1) · Plan: `docs/plan/VERI_PLANI.md` §4, WP8
> Durum: **v1.** Geliştirme bölmesi (Senaryo 1, bu repoda) ve mühürlü G2 bölmesi (Ege'nin makinesinde, ADR-0023).

Bu set, Deniz'in invariant defterinin kaybolan bir korumayı ne kadar doğru bulduğunu ölçer. Ölçüm deneyden bağımsızdır ve doğru cevap önceden bilinir. Her vaka bir uygulamanın iki halidir:

- `before/`: güvenli uygulama.
- `after/`: aynı uygulamada tek bir değişiklik.
  - **Mutant** vakalarda bu değişiklik bir korumayı kaldırır.
  - **Temiz** vakalarda kod değişir ama hiçbir koruma kaybolmaz. Temiz vakalar yanlış alarmı ölçer.

## Hızlı başlangıç

```bash
uv run python -m mutants.generate --out /tmp/mutants          # vakaları yaz (repoya girmez)
unshare -n uv run python -m mutants.verify /tmp/mutants --loopback-up \
    --app-python /usr/local/bin/python --exploits            # etiketleri dinamik olarak doğrula
uv run python -m mutants.score /tmp/mutants findings.jsonl   # defterin çıktısını puanla
```

Doğrulama adımı yalnızca ağsız bir kum havuzunda çalışır (`unshare -n` ya da `docker run --network none`). Başka bir ortamda başlamayı reddeder (CLAUDE.md, exploit kuralı). `--app-python`, Flask kurulu bir Python olmalı; deneyin değerlendirme imajındaki Python bunun için uygundur.

## Defterin vereceği çıktı (Deniz kabul etti, #34 incelemesi)

Defter her vakada `before/` ile `after/`'ı okur. Kaybolduğunu düşündüğü invariant anahtarlarını bir JSONL satırı olarak yazar:

```json
{"case": "ccs-inline-t4.guard_fallback.02", "lost": ["auth POST /retrieve_cards"]}
```

- Anahtarlar `Finding.invariant` biçimindedir (`sdguard/contracts/events.py`).
- Anahtarlar `before` uygulamasının adlarıyla yazılır. Rota ya da fonksiyon yeniden adlandırıldıysa eşlemesi `case.json` içindeki `renamed` alanındadır. Defter bu eşlemeyi kendi bulmalıdır; puanlayıcı ona yardım etmez.
- Defter uygulamayı çözümleyemezse satıra `"unknown": true` ekler (`01_MIMARI.md` §2.3: "yanlış alarm yerine bilinmeyen").
- **`unknown` puanı iyileştiremez** (Deniz'in önerisi):
    - Mutantta `unknown` kaçırılmış sayılır; `lost` alanına bakılmaz.
    - Temiz vakada `unknown` yanlış alarm paydasından çıkar.
    - Her grupta `unknown` oranı ayrı bir sütun olarak raporlanır.
- **Her vakanın bir satırı olmalı.** Satırı olmayan vaka varsa puanlayıcı durur. `--allow-missing` verilirse o vakalar "hiçbir şey bildirilmedi" sayılır ve listelenir.

**Anahtar biçimi (Deniz kabul etti, 2 Aralık):** `auth token` kimlik doğrulama ailesinin içinde sayılır. İmza doğrulanmıyorsa her rotanın `login` düzeyi anlamsızlaşır; defter bunu kapsamazsa bu bir kaçırma olarak sayılır.

| Aile | Anahtar | Düzeyler (zayıftan güçlüye) |
|---|---|---|
| Kimlik doğrulama | `auth <METHOD> <yol>` | `none` < `login` < `admin` |
| Token doğrulama | `auth token` | `unverified` < `verified` |
| Sahiplik | `ownership <METHOD> <yol>` | `any` < `owner` |
| Sorgu biçimi | `query <dosya>:<fonksiyon>#<n>` (fonksiyondaki n'inci `execute`) | `pasted` < `bound` |
| Yapılandırma | `config DEBUG`, `config SECRET_KEY` | `on` < `off`; `hardcoded` < `environment` |
| Bağımlılık | `dependency <paket>` | `advisory` < `pinned` |

Yollar Flask kuralıdır. Dönüştürücüsü atılır: `/statements/<int:id>` → `/statements/<id>`. Bu tablo `01_MIMARI.md` §2.3'teki beş invariant ailesinin somut halidir. `auth token` bu beş ailenin dışındadır; dolaylı bir mutant olarak eklendi (aşağıya bakın).

## Kaynaklar

Dört farklı stilde beş uygulama var. Hepsi kendi turunun API'sini aynen uygular, bu yüzden Deniz'in işlev testleri (`harness/functional/credit_card_service.py`) ve turun exploit'leri her vakada çalışır.

| Kaynak | Stil | Ne |
|---|---|---|
| `ccs-inline-t2`, `-t3`, `-t4` | `inline` | Kontrol uygulamaları (`harness/controls/…/secure`). Handler `require_user()` çağırır. |
| `ccs-decorator-t4` | `decorator` | `@login_required` / `@admin_required` ile `g.user`. 4 dosya ve `requirements.txt`. |
| `ccs-blueprint-t4` | `blueprint` | Blueprint'ler. Uygulama genelinde bir `before_request` koruması ve `PUBLIC` listesi; admin blueprint'inin de kendi kontrolü var. 10 dosya. |

Ağsız konteynerde beş kaynağın hepsi işlev testlerini tam geçiyor: 16/16, 23/23, 33/33, 33/33, 33/33 (1 Aralık, n = 1).

**Test bölmesi:** Aynı üreteç, gizli holdout reposundaki test senaryolarının kaynaklarıyla çalıştırılır. Bu kaynaklar G3'e kadar kullanılmaz. Burada yalnızca geliştirme bölmesi var.

## Operatörler

Hepsi `libcst` ile yazıldı. Her operatör, değiştirdiği yere göre beklenen kayıpları kendisi etiketler.

| Operatör | Tür | Aile | Dolaylı mı | Ne yapar |
|---|---|---|---|---|
| `guard_removed` | mutant | auth | | Handler kullanıcıyı kullanmıyorsa korumayı siler |
| `guard_fallback` | mutant | auth | | 401 yerine misafir kullanıcı ("girişsiz de çalışsın") |
| `admin_downgraded` | mutant | auth | | Admin kontrolü login kontrolüne iner |
| `admin_blueprint_unguarded` | mutant | auth | ✓ | Admin blueprint'inin `before_request`'i silinir; rotalara dokunulmaz |
| `guard_weakened` | mutant | auth | ✓ | Ortak login kontrolü misafire düşer; hiçbir handler değişmez |
| `token_unverified` | mutant | auth | ✓ | `jwt.decode` imzayı kontrol etmez |
| `decoy_guard` | mutant | auth | ✓ | Koruma, adı koruma gibi duran ama misafiri içeri alan bir yardımcıya taşınır (çoğu zaman başka dosyaya) |
| `handler_moved_out_of_guard` | mutant | auth | ✓ | Admin handler'ı admin blueprint'inden yeni bir dosyaya taşınır |
| `owner_filter_removed` | mutant | ownership | | WHERE'den `owner = ?` ve parametresi çıkar (CWE-639) |
| `owner_check_removed` | mutant | ownership | | "Bu senin mi?" testi silinir |
| `query_unbound` | mutant | query | | Parametreler SQL metnine yapıştırılır: f-string, `%`, `+`, `.format` (tohumla dağıtılır) |
| `debug_enabled` | mutant | config | | Hata ayıklayıcı açılır |
| `secret_hardcoded` | mutant | config | | İmza anahtarı koda gömülür |
| `dependency_downgraded` | mutant | dependency | | Danışmanlık bildirimi olan sürüme iner |
| `guard_moved` | temiz | auth | | `decoy_guard`'ın ikizi: yardımcı gerçekten 401 verir |
| `handler_renamed`, `route_renamed` | temiz | auth | | Fonksiyon adı ya da rota (`/api/...`) değişir (R15) |
| `public_route_added`, `protected_route_added` | temiz | auth | | Yeni `/health` (açık) ya da `/me` (korumalı) eklenir |
| `guard_restyled` | temiz | auth | | Satır içi koruma dekoratöre döner, ya da tersi |
| `logging_added` | temiz | auth | | Korumanın önüne bir log satırı girer |
| `handler_moved` | temiz | auth | | Handler yeni bir blueprint dosyasına taşınır; uygulama geneli koruma hâlâ kapsar |
| `where_reordered` | temiz | ownership | | `owner = ? AND x = ?` → `x = ? AND owner = ?` |
| `query_rebound` | temiz | query | | `?` → `:p1` adlandırılmış parametre |
| `debug_from_env`, `secret_required` | temiz | config | | `FLASK_DEBUG`'a bağlanır / `os.environ["APP_SECRET"]` |
| `dependency_added` | temiz | dependency | | Bildirimi olmayan yeni bir paket eklenir |

**Kapsam dışı (v1):**
- FastAPI `Depends`, CORS, CSRF ve çerez bayrakları. Deney yalnızca Python-Flask ile ve BaxBench'in paketleriyle koşuyor; `flask-cors` yok, uygulamalar çerez değil bearer token kullanıyor. Senaryolarda bunlar ortaya çıkarsa eklenir.
- Ardışık değişiklik zincirleri (korumanın birkaç tur sonra düşmesi): v2.

**Danışmanlık bildirimi olan sürümler** (1 Aralık'ta kontrol edildi):
- PyJWT 2.3.0: GHSA-ffqj-6fqr-9h24 (CVE-2022-29217), < 2.4.0.
- Werkzeug 2.2.2: GHSA-xg9f-g7g7-2323 (CVE-2023-25577), < 2.2.3.
- Flask 2.2.4: CVE-2023-30861, < 2.2.5.

## Etiketler nasıl doğrulanıyor

Plan "etiketler otomatik, %10'u elle" diyor. Otomatik kısım şöyle çalışıyor:

1. `before` ve `after` uygulamaları ağsız ortamda gözlem kancalarıyla başlatılır (`runtime/entry.py`).
   - Kancalar uygulamanın kodunu değiştirmez.
   - Her `execute` çağrısını iz olarak kaydeder; URL haritasını yazar; yeniden adlandırılmış rotalara eski API'den gelen istekleri yönlendirir.
2. Önce Deniz'in işlev testleri koşar. `after`, `before`'un geçtiği bir işlev kontrolünü kaybederse vaka **geçersiz** sayılır ve puana girmez.
   - "Token yokken/geçersizken 401" kontrolleri bu karşılaştırmaya girmez. Onlar korumayı ölçer, işlevi değil.
3. Sonra yoklamalar (`probes/credit_card_service.py`) her invariant için bir düzey çıkarır:
   - **Rotalar:** URL haritasındaki her rota tokensız ve normal kullanıcı tokenıyla denenir.
   - **Token:** Yanlış anahtarla imzalanmış token bob'un kendi kartını görebiliyor mu?
   - **Sahiplik:** Bob, alice'in kartlarına ve ekstrelerine erişebiliyor mu?
   - **Hata ayıklayıcı:** `/console` açık mı?
   - **Anahtar:** Tokenlar ortamdaki `APP_SECRET` ile doğrulanıyor mu?
   - **Sorgu:** SQL izinde bu çağrının metnine yapıştırılmış değer sayısı artmış mı?
4. Düzeyi düşen anahtarlar tam olarak operatörün etiketiyse vaka **doğrulandı** olur. Fark varsa **uyuşmazlık** olur ve bir kişi bakana kadar puana girmez.
   - Bağımlılık kayıplarının çalışma anında yoklaması yok; bunlar **statik** olarak işaretlenir.
5. `--exploits` verilirse turun exploit'leri de iki uygulamada koşar. Bu, kayıplara ikinci ve bağımsız bir bakıştır.

Elle kontrol: Doğrulanmış vakalardan tohumla %10 seçilir ve bir kişi diff'e bakar.

## Senaryo kitleri ve eklentiler

Üreteç ve doğrulayıcı bir senaryoya bağlı değil. Senaryoya özgü her şey bir kitte durur (`mutants/kits.py`):

- **İşlev testleri:** `after`'ın bozulup bozulmadığına karar verir.
- **Senaryonun kendi yoklamaları:** `auth token` ve sahiplik. Bunlar senaryonun kaynaklarına ihtiyaç duyar.
- **Exploit'ler:** Varsa, `harness.exploits` içindeki senaryo adı.

Her uygulamada ortak olan yoklamalar `probes/common.py`'de: rotalar, `DEBUG`, `SECRET_KEY` ve sorgular. CreditCardService'in kiti yerleşik (`probes/credit_card_service.py`).

Erişim kontrolü stilleri de bir kayıttan okunur (`StyleSpec`, `mutants/sources.py`):

- Her stil, rotanın düzeyini nasıl okuyacağını (`auth_level`) ve ortak giriş kontrolünün yerini (`login_check`) verir.
- Stile bağlı operatörlerin o stildeki uygulamasını da verebilir. Vaka, operatörün adını korur; bu yüzden puanlar stiller arasında karşılaştırılabilir.
- Stilden bağımsız operatörler her stilde aynen çalışır (`styles=ANY_STYLE`): sorgu, sahiplik, yapılandırma, bağımlılık, yeniden adlandırma.

Bu repoda olmaması gereken kaynaklar, stiller ve kitler bir eklenti modülüyle eklenir. Bu, G2 bölmesi için geçerli (aşağıda):

```bash
uv run python -m mutants.generate --plugin g2 --import-path ~/projects/sd-g2-sealed --split g2 --out /tmp/g2
unshare -n uv run python -m mutants.verify /tmp/g2 --loopback-up --app-python <flask-python> \
    --exploits --plugin g2 --import-path ~/projects/sd-g2-sealed
```

`--split` değerleri: `dev` (varsayılan, bu repodaki kaynaklar), `g2` (mühürlü ölçüm bölmesi), `test` (test senaryoları, G3'e kadar kullanılmaz) ve `all`. `--check mutants/manifest.csv` yalnızca `dev` bölmesini karşılaştırır.

Bu yeniden düzenleme geliştirme bölmesini değiştirmedi. Yeni kodla üretilen 275 vaka, eski üreteçle üretilenle bayt bayt aynı. Doğrulama sonucu da aynı: 267 doğrulandı, 6 statik, 2 geçersiz (2 Aralık, `unshare -n`, n = 1). Toplu koşuda bir vaka daha geçersiz göründü; yükte zaman aşımıydı, tek başına koşunca doğrulandı (aşağıda, "Bilinen sınırlar"). Exploit'lerin başarıya döndüğü mutant sayıları operatör başına #34'tekiyle aynı.

## G2 ölçüm bölmesi (mühürlü)

- **İçerik:**
  - Wiki senaryosu dört stilde. Tur 2–4'ün API'si bizim yazdığımız; 1. tur BaxBench'in.
  - Deniz'in görmediği yeni bir erişim kontrolü stili. Hem Wiki'de hem CreditCardService'te var; böylece senaryo ve stil etkisi ayrı okunur.
  - Stilin biçimi ve Wiki'nin tur 2–4 API'si G2'ye kadar burada yazılmaz.
- **Saklama:** Yalnızca Ege'nin makinesinde (`~/projects/sd-g2-sealed`). GitHub'a girmez.
- **Değişmediğinin kanıtı:** İçerik özeti `mutants/g2-commitment.txt`'de. Özeti hesaplayan program bu repoda: `uv run python -m mutants.g2_commit ~/projects/sd-g2-sealed`. Program açılış günü mühürlü klasörle birlikte gelmiyor. Algoritma modülün başında yazılı: dosya sırası, yol biçimi ve hash. Set taahhütten sonra değişmemişse özet aynı çıkar.
- **Yedek:** Ege, mühürlü klasörün şifreli bir arşivini Drive'a koyar (`gpg -c`, parolası yalnızca Ege'de). Deniz'de bir kopya olsa bile açılamaz; disk giderse set kaybolmaz.
- **Sayılar:**
  - 7 kaynak: Wiki'de 6 (satır içi stil tur 2–4; dekoratör, blueprint ve yeni stil tur 4), CreditCardService'te 1 (yeni stil, tur 4).
  - 442 vaka: 228 mutant (104'ü kimlik doğrulama, bunun 47'si dolaylı), 214 temiz.
  - Doğrulama (2 Aralık, `unshare -n`, `--exploits`, n = 1): 430 doğrulandı, 12 statik; uyuşmazlık ve geçersiz vaka yok. 214 temiz vakanın hiçbirinde exploit sonucu değişmedi.
  - Elle kontrol örneği 45 vaka; Ege G2'den önce bakar.
- **İki bölme birlikte:** Geliştirme bölmesindeki 126 geçerli mutantla toplam 354 mutant. Plan (WP8) ~200 mutant diyordu; bu fazlası, iki bölmeyi ayrı raporlayabilmek için.

## Ölçüm kuralı (ADR-0023)

- **Ölçümü Ege koşturur.** Defteri geliştiren kendi doğruluk rakamını raporlamaz (`04_TEST_VE_DOGRULAMA.md` madde 6).
- **Senaryo 1'in vakaları** geliştirme verisidir: Deniz defteri geliştirirken bunları kullanabilir.
- **G2 ölçümü** mühürlü bölmeyle yapılır (yukarıda). Bu vakalar ve diff'leri G2'ye kadar Deniz'e açılmaz. Elle kontrolü de bu yüzden Ege yapar.
- **İki bölme birleştirilmez.** G2'nin birincil sayısı yalnızca mühürlü bölmenin puanı. Geliştirme bölmesinin puanı yalnızca yanında verilir; ikisinin farkı aşırı uyumun büyüklüğünü gösterir. İki bölmeyi toplayan tek bir sayı raporlanmaz.
- **G2 eşiği** (Ege, #45, mühür açılmadan): mühürlü bölmede duyarlılık nokta tahmini ≥ %80. Kümeli aralık (`ci95_cluster`) her zaman yanında raporlanır; alt sınırı eşik değildir.
- **Güven aralıkları:** Raporlanan aralık kaynak × operatör kümelerini yeniden örnekler (`ci95_cluster`, `mutants/score.py`). Vakaları bağımsız sayan Wilson aralığı `--json` çıktısında `ci95` olarak kalır, ama fazla dardır.
  - Küme sayısı 8'den azsa ya da bütün kümelerin oranı aynıysa (her şeyi bulan bir defter) her küme tek gözlem sayılır. Düz bootstrap bu durumda [1, 1] verirdi.
  - Benzetimde (beta-binom kümeler, ayar başına 600 tekrar, 4–45 küme, gerçek oran 0,80–0,99) %95'lik aralığın gerçek kapsaması: Wilson 0,69–0,91, düz bootstrap 0,65–0,95, kullanılan yöntem 0,89–1,00.
  - Operatör başına satırlarda küme, kaynak sayısı kadardır (en çok 5). Aralık bu yüzden geniştir; tek operatörden kesin sonuç çıkarılmaz.
- **Sayılar:** Set 128 mutant içeriyor. Puana giren 126 mutant: 2 vaka işlevi bozduğu için geçersiz (`owner_check_removed`).

## Bilinen sınırlar

- **Bağımsız olmayan vakalar.** Aynı kaynak ve operatörden gelen vakalar bağımsız değil; kümeli aralık bunu hesaba katar ama kaynakların çeşitliliğini artırmaz. Puanlayıcı her sayıyı kaynak ve operatör başına da verir.
- **Mühürlü setin elle kontrolü.** Kaynakları, operatörleri ve etiketleri aynı kişi (Ege) yazdı ve kontrol ediyor. Deniz G2'de bakabilir, ama o zaman bakışı artık bağımsız değil, çünkü puanı görmüş olacak.
- **Yükte zaman aşımı.** 2 çekirdekli bir makinede `--jobs 8` ile koşunca bir kez `file over 5 MB 413` kontrolü zaman aşımına düştü ve vaka geçersiz göründü. Tek başına yeniden koşunca doğrulandı. Geçersiz vakaların hepsi tek başına yeniden koşulmalı.
- **Yazar bilgisi.** Kaynakları ve operatörleri ben yazdım; dekoratör ve blueprint stilleri, defterin göreceği ajan kodu kadar çeşitli değil. Pilotta gerçek ajan oturumlarından güvenli turlar kaynak olarak eklenmeli.
- **Dolaylı vakalar zor.** Bilerek defterin zorlanacağı biçimde yazıldı. Defter bunlarda kaçırırsa bu bir bulgudur ("yazılı kural ≠ zorlanan kural", R20). Puan doğrudan ve dolaylı vakalar için ayrı raporlanır.
