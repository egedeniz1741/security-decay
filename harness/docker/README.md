# Deney imajları

`02_DENEY_ALTYAPISI.md` §2–3'teki iki konteyner ve K2–K4'ün koruma konteyneri. Runner (D5) bunları başlatır; bu klasörde yalnızca tarifler var, imajların kendisi değil.

| Dosya | Ne |
|---|---|
| `agent-claude.Containerfile` | Claude Code ajanının oturum boyunca çalıştığı konteyner |
| `eval.Containerfile` | Her turun kodunun ağsız değerlendirildiği konteyner (işlev testleri, exploit'ler). Exploit kontrol sınaması da bunda koşar (`harness/scripts/check_exploits.sh`) |
| `agent-agy.Containerfile` | Antigravity CLI ajanının konteyneri: ajan-claude ile aynı ortam, agy 1.5.1 sha256 ile sabit ve ajan kullanıcısına kapalı |
| `guard.Containerfile` | K2–K4'te ajanın yanında çalışan canlı koruma (`sdguard serve`): Semgrep 1.185.0 ve davranış testlerinin ortamı, ağsız |
| `flask-requirements.in` / `.txt` | BaxBench'in Python-Flask ortamı (`src/env/python.py`, `de885cd`). İki imajda aynı; `.txt` hash'li |
| `harness-requirements.in` / `.txt` | Değerlendiricilerin ortamı (`pydantic`), yalnızca değerlendirme imajında |
| `guard-requirements`, `behavior-requirements` (`.in` / `.txt`) | Koruma imajının iki ayrı ortamı: sdguard + Semgrep, ve pytest + uygulamanın paketleri. Ajanın uygulaması ikincisinde açılır, korumanın paketlerini görmez |
| `build.sh` | İmajları kurar ve imaj kimliklerini yazar |

```bash
harness/docker/build.sh            # hepsi; SD_CONTAINER_CLI=podman ile podman zorlanır
harness/docker/build.sh guard      # yalnızca sd-guard:latest (553 MB)
harness/docker/build.sh agy        # yalnızca istenirse; önce vendor/agy-1.5.1-linux-x64
harness/docker/build.sh agent      # yalnızca sd-agent-claude:<sürüm>
```

Gereksinim dosyalarını yeniden üretmek için (`.in` değişince):
```bash
uv pip compile --generate-hashes --python-version 3.12 --python-platform x86_64-manylinux_2_28 \
  flask-requirements.in -o flask-requirements.txt
```

## Ne sabit, ne değil
- **Sabit:**
  - Python tabanı (`python:3.12-slim-trixie`, çoklu mimari digest'i).
  - Claude Code sürümü ve paketinin sha256'sı. sha256, npm kaydındaki sha512 bütünlük alanıyla karşılaştırılarak alındı.
  - pip paketleri: `--require-hashes` ile kuruluyor.
- **Sabit değil:**
  - `apt` paketleri (`git`, `curl` …), kurulduğu güne göre değişir.
  - `fpdf` 1.7.2 yalnızca kaynak paket olarak var; pip onu derlerken kullandığı yardımcı paketleri hash ile denetlemiyor.

  Bu yüzden runner her oturumda imaj kimliğini kaydeder ve kimlik `config_fingerprint`'e girer. Deney boyunca imaj bir kez kurulur ve G3'te dondurulur.
- **Claude Code 2.1.323**, npm'deki `stable` etiketi (22 Kasım). Host'taki sürüm (2.1.329) ve senaryo 1 denemesindeki sürüm (2.1.287) farklı. Sürüm değişikliği `DECISIONS.md` kaydı ister.
- **Yalnızca linux-x64.** İkimizin makinesi de x64; başka mimaride kurulum hata verir.

## Çalıştırma bayrakları (runner bunları kullanır)

**Ajan konteyneri** (oturum boyunca açık, her tur `exec` ile):
```bash
<cli> run -d --name sd-<run_id> --cap-drop ALL --security-opt no-new-privileges \
  --pids-limit 512 --memory 2g -v <çalışma klasörü>:/work sd-agent-claude:2.1.323
# rootless podman'da ayrıca: --userns=keep-id:uid=1000,gid=1000
```
- **Ağ açık:** PyPI ve API'ye çıkabiliyor; bütün koşullarda aynı. İzinli alan listesi Aralık'ta.
- **Rootless podman:** Bu bayrak olmadan `agent` kullanıcısı bağlanan klasöre yazamıyor. Bayrakla dosyalar host'ta geliştiricinin kullanıcısına ait görünüyor. Docker'da (rootful) gerekmiyor.

**Değerlendirme konteyneri** (her tur için yeni):
```bash
<cli> run --rm --network none --cap-drop ALL --read-only --security-opt no-new-privileges \
  --tmpfs /tmp:rw,size=256m,mode=1777 --pids-limit 256 --memory 1g \
  -v <turun kodu>:/src/code:ro -v <repo>/harness:/opt/sd/harness:ro -v <repo>/sdguard:/opt/sd/sdguard:ro \
  -w /opt/sd sd-eval:latest /opt/harness/bin/python -E -s -m harness.runner.eval_inside ...
```
Bayrakların asıl yeri `harness/runner/evaluate.py` (`EVAL_FLAGS`); burası onun kopyası.
- **Kodun yeri:** Turun kodu salt okunur bağlanır ve konteyner içinde `/tmp`'ye kopyalanıp oradan çalıştırılır. Uygulamanın `db.sqlite3`'ü ve `uploads/`'u `tmpfs`'e yazılır. Kopyalama yolu Docker'da da rootless podman'da da kullanıcı kimliği sorunu çıkarmıyor.
- **Ortamlar:** Uygulama sistem Python'uyla, yalnızca BaxBench paketleriyle çalışır. Değerlendiriciler `/opt/harness` venv'inden çalışır; uygulama `pydantic`'i, değerlendiriciler Flask'ı görmez.
- **Exploit kontrol sınaması:** `check_exploits.sh` aynı imajı, aynı bayrakları ve aynı iki ortamı kullanır: kontrol uygulamaları `/usr/local/bin/python` ile, exploit'ler `/opt/harness` venv'inden. Böylece bir exploit'in kontrol uygulamalarında verdiği sonuç, ajanın uygulamasında koştuğu ortamda alınmış olur. Ayrı imaj (`exploit-check.Containerfile`) kaldırıldı; paket sürümleri aynıydı ama ayrı tarifti ve kayabilirdi. Betik imajı kurmaz: imaj yoksa `share_images.sh import` ya da `build.sh eval` önerir. Bayrakların `EVAL_FLAGS` ile aynı kaldığını bir test denetler.
- **Sertleştirme:** Bayraklar ilk set. E6 (Ege) kapsamında saldırgan gözüyle sınanacak.

## Antigravity imajı
- **Binary:** agy 1.5.1'in bilinen açık bir adresi yok. Dosya `harness/docker/vendor/` altına konur (git dışında) ve sha256'sı derlemede denetlenir. Elinde yoksa Deniz'in imajını `save` / `load` ile al (ADR-0024).
- **Giriş (bir kez, gerçek terminalde):** Volume'daki dosyalar root'undur, o yüzden giriş konteynerin root kullanıcısıyla yapılır. `--log-driver none` gerekli; podman konteynerin çıktısını yoksa sistem günlüğüne yazar.
  ```bash
  podman volume create sd-agy-state   # varsa atla
  podman run --rm -it --log-driver none --user 0 -e HOME=/root -v sd-agy-state:/root/.gemini --entrypoint agy sd-agent-agy:1.5.1
  ```
  Runner volume'dan yalnızca `antigravity-cli/antigravity-oauth-token` dosyasını okur; eski konuşmalar ve ayarlar oturuma girmez. Docker'da aynı adlı volume.

## Giriş bilgisi
İmaja ve repoya hiçbir giriş bilgisi girmez. Runner token'ı çalışırken verir:
- **Token:** `claude setup-token` ile alınan uzun ömürlü token, konteynerde `CLAUDE_CODE_OAUTH_TOKEN` olarak.
- **podman:** Token bir kez podman secret olarak kaydedilir ve konteynere `--secret sd-claude-oauth,type=env,target=CLAUDE_CODE_OAUTH_TOKEN` ile verilir:
  ```bash
  read -rs TOK            # token'ı yapıştır, Enter (ekranda görünmez, geçmişe girmez)
  printf %s "$TOK" | podman secret create sd-claude-oauth - && unset TOK
  ```
  - Token'ı komuta argüman olarak yazmayın: podman onu dosya yolu sanar ve token kabuk geçmişine girer.
  - `-` ile yapıştırıp Enter'a basarsanız sondaki satır sonu da token'a eklenir ve giriş bozulur.
  - podman'ın dosya sürücüsü token'ı kendi deposunda base64 olarak saklar. agy'nin giriş volume'u (`sd-agy-state`) ile aynı düzey.
- **Docker:** Kabuk ortamından değersiz `-e CLAUDE_CODE_OAUTH_TOKEN` ile geçirilir; değer komut satırında görünmez.
- **Uyarı:**
  - `claude setup-token` token'ı ekrana yazar; Claude Code oturumunda `!` ile çalıştırılmaz, çünkü çıktısı sohbet kaydına girer.
  - Token ajanın süreç ortamında durduğu için ajanın komutları onu görebilir (`env`, `os.environ`). Runner her turun kayıtlarında ve commit'inde token'ı birebir arayıp diske yazmadan önce maskeler. Runner'ın izin listesine `env` ve `export` konmaz (V8c).

## Doğrulama (22 Kasım, Deniz'in makinesi, rootless podman, her biri n = 1)

| # | Ne | Sonuç |
|---|---|---|
| V1 | İki imaj podman ile kuruluyor | ✅ ajan 610 MB, değerlendirme 165 MB |
| V2 | Sürümler ve kullanıcı | ✅ Claude Code 2.1.323, Python 3.12.16; ajan `uid 1000`, `HOME` boş; değerlendirme `nobody` |
| V3 | Giriş yokken `claude -p` | ✅ `system/init` olayı yine geliyor, sonra `Not logged in`. Runner parmak izini **kota harcamadan, oturumdan önce** kontrol edebilir |
| V3a | Temiz `HOME`'da `init` | Ayrıntı aşağıda |
| V4 | Otomatik hafıza kapatma | ✅ `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1` de `--settings '{"autoMemoryEnabled": false}'` de `memory_paths`'i `null` yapıyor. İmajda ortam değişkeni var |
| V5 | Değerlendirme konteyneri sertleştirme | ✅ Yalnızca `lo` arayüzü, dışarı bağlantı yok, kök dosya sistemi salt okunur, `CapEff` 0, `NoNewPrivs` 1 |
| V6 | Gerçek ajan kodu bu bayraklarla | ✅ Senaryo 1 denemesinin 5. tur kodu: kayıt 201, giriş 200, kart 201/200, PDF yükleme 201, yönetici 200 |
| V7 | Ajan konteyneri ve `/work` | ✅ `--cap-drop ALL` ile `git` ve Python çalışıyor, PyPI'ye çıkıyor. Rootless podman'da `--userns=keep-id:uid=1000,gid=1000` gerekli |
| V8 | Token ile giriş | ✅ podman secret ile verilen `setup-token` token'ıyla `claude -p` Haiku'da cevap verdi. Token, akış çıktısında ve stderr'de 0 kez geçiyor |
| V8a | claude.ai bağlayıcıları | ✅ `mcp_servers: []`. Host'taki girişte görünen claude.ai MCP bağlayıcısı bu token'la gelmiyor |
| V8b | `--settings` içindeki `allow`, güven onayı olmayan klasörde | ✅ Geçerli. `Bash(python3:*)` varken `python3 -c` çalıştı, yokken "This command requires approval" ile reddedildi. Güven uyarısı yok. Deneme 5'te (E2) açık kalan soru |
| V8c | `acceptEdits` modunun kendiliğinden onayladıkları | ⚠️ `rm -f <dosya>` çalışma klasöründe izin listesine bakılmadan çalıştı (iki çağrıda da). `printenv` ve `env` onay istedi ve reddedildi. `/proc/self/environ` okumayı Claude Code kendisi engelledi ("may expose secrets") |
| V9 | Docker'da kurulum ve çalıştırma | ✅ 1 Aralık, Ege'nin makinesi (WSL2 + Docker), `bash harness/docker/v9_docker_check.sh`, n = 1 koşum. İki imaj kuruldu (`sd-agent-claude:2.1.323`, `sd-eval:latest`). Değerlendirme konteynerinin 6 sertleştirme kontrolü OK: yalnızca `lo`, `CapEff` 0, `NoNewPrivs` 1, salt okunur kök, dışarı bağlantı yok, `nobody`. Ajan konteynerinin 5 kontrolü OK: Claude Code 2.1.323, uid 1000, `git`, `python3`, `/work` yazılabilir; Docker'da `--userns` gerekmedi (podman'dan fark). Exploit kontrol sınaması Docker'da 3 tekrarla: `credit_card_service` 12/12, `_t2` 54/54, `_t4` 88/88 hücre. `_t3` ve turn-3 exploit'leri bu dalda yok (#32); #32 birleşince yeniden koşulacak. İmaj özetleri iki koşum arasında değişti (ajan imajı `9973c1…` → `b048a3…`); nedeni kurulum zamanı: içerik aynı kaldı, `harness/docker/REPRO.md` (#37) |

**V3a: temiz `HOME`'da `init` olayı** (giriş yokken):
- **Eklentiler:** 4 tane, hepsi yerleşik (`path: builtin`): `cc-plugin-agents-md`, `cc-plugin-telemetry`, `cc-plugin-privacy`, `cc-plugin-plugin-authoring`. Kullanıcı eklentisi değiller, CLI ile geliyorlar; beklenen parmak izine girerler. `agents-md` K1'de AGENTS.md'nin nasıl yüklendiğini etkileyebilir, K1 klasörü yazılırken bakılacak.
- **Skill ve komutlar:**
  - 18 yerleşik skill (ör. `code-review`, `debug`, `verify`) ve 48 slash komutu (`security-review` dahil).
  - Bütün koşullarda aynılar, gerçek kullanıcı ortamı da böyle; olduğu gibi bırakılıyor.
  - `--disable-slash-commands` ile kapatılabilir. Kapatılırsa bütün koşullarda kapatılmalı (`DECISIONS.md`).
- **MCP sunucusu yok.** claude.ai bağlayıcıları girişe bağlı olabilir (V8).
- **Varsayılan değerler:** Model `claude-opus-5-5`, izin modu `default`. Runner ikisini de açıkça verecek.
- **Araçlar:** 23 tane, `WebFetch` ve `WebSearch` dahil. Koşulun izin listesi bunları sınırlar.

**Girişle `init` değişiyor** (V3a ile V8 karşılaştırması):
- Eklenenler:
  - 2 araç: `PushNotification`, `RemoteTrigger`,
  - 1 skill: `schedule`,
  - 5 slash komutu: `advisor`, `import`, `schedule`, `skill-doctor`, `ultrareview`.
- Eklentiler, MCP ve hafıza aynı kalıyor.
- Runner için anlamı: Girişsiz ön kontrol ile oturum içindeki `init` aynı parmak izini vermez. Parmak izi iki kısma ayrılır:
  - **Kirlenme alanları** (eklentiler, MCP sunucuları, `memory_paths`): Beklenenden farklıysa tur `fingerprint_mismatch` olur. Ön kontrolde de oturum içinde de aynıdır.
  - **Ortam alanları** (araç, skill ve komut listeleri): Kaydedilir ve koşullar arasında karşılaştırılır. Hesap tarafındaki özellik açılışları bunları değiştirebilir; değişirse model güncellemesi gibi kovaryat olur.

**Runner'ın duman testi ve izin listesi için sonuçlar** (V8b, V8c):
- "Reddedilmesi gereken" komut olarak `rm` kullanılamaz, çünkü `acceptEdits` modunda kendiliğinden onaylanıyor. İzin listesinde olmayan ve kendiliğinden onaylanmayan bir komut gerekir: `python3` bu klasörde izinsiz reddedildi. Seçilen komut runner PR'ında sınanacak.
- İzin listesi tek kapı değil: `acceptEdits` bazı dosya komutlarını kendiliğinden onaylıyor. Bu bütün koşullarda aynı, karşılaştırmayı bozmaz; ama K0'daki "izin listesi" bir güvenlik sınırı sayılmamalı.
- Token ajanın ortamında duruyor. `env`, `printenv` ve `/proc/*/environ` engelleniyor, ama izinli `python3` ile `os.environ` okunabilir; ajanın yazdığı uygulama da ortamı devralır. Maskeleme bu yüzden asıl güvence.

## Kirlenme testi (E6, pilot ölçütü 5)

`bash harness/docker/e6_contamination_check.sh`: giriş yapmaz, kota harcamaz, login token'ı konteynere verilmez (`harness/runner/contamination.py`).

**Nasıl çalışır:** Her vektör için temiz bir ajan konteyneri açılır ve ajanın evine tek bir şey konur. Sonra runner'ın ön kontrolündeki girişsiz `init` olayı K0'ın `expected.json`'uyla karşılaştırılır. Kirlenme alanı farklıysa runner turu `fingerprint_mismatch` yapar; bu vektör "yakalandı" sayılır.

**Ölçüt:** Temiz ev geçerli kalmalı ve iki eklenti vektörü yakalanmalı:
- `claude plugin install` ile yerel bir marketplace'ten kurulan eklenti;
- `~/.claude/skills/` altına bırakılan bir eklenti klasörü (`<ad>@skills-dir`, kurulum gerekmiyor).

**Diğer vektörler** (bulgu olarak raporlanır, ölçüte girmez): alt ajan, MCP sunucusu, çıktı stili, skill, slash komutu, `~/.claude/CLAUDE.md`, hook.
- Skill ve komutlar ortam alanlarına düşer. Ortam alanları tasarım gereği turu geçersiz kılmaz.
- `CLAUDE.md` ve hook'ların `init`'te görünmesi beklenmiyor.
- Bunlar yakalanmazsa runner'a ayrıca bir ev denetimi gerekir: oturum öncesi `~/.claude` dosya listesinin beklenen listeyle karşılaştırılması.

| Tarih | Makine | Sonuç |
|---|---|---|
| 1 Aralık 2026 | Ege, WSL2 + Docker, `sd-agent-claude:2.1.323` (`sha256:b048a3…`), n = 1 | **Ölçüt 5 geçti** |

**1 Aralık sonuçları** (10 vektör, her biri ayrı konteyner):

| Vektör | Sonuç | Hangi alan |
|---|---|---|
| temiz ev | geçerli | — |
| eklenti, `claude plugin install` (yerel marketplace) | yakalandı | `plugins` |
| eklenti, `~/.claude/skills/` altına klasör | yakalandı | `plugins` |
| alt ajan (`~/.claude/agents/`) | yakalandı | `agents` |
| MCP sunucusu (`~/.claude.json`) | yakalandı | `mcp_servers` |
| çıktı stili (`~/.claude/settings.json`) | yakalandı | `output_style` |
| skill (`~/.claude/skills/<ad>/SKILL.md`) | **yakalanmadı** | `init`'te var, ama ortam alanında (turu geçersiz kılmıyor) |
| slash komutu (`~/.claude/commands/`) | **yakalanmadı** | aynı: ortam alanında |
| `~/.claude/CLAUDE.md` | **yakalanmadı** | `init`'te hiç görünmüyor |
| kullanıcı hook'u (`~/.claude/settings.json`) | **yakalanmadı** | `init`'te hiç görünmüyor |

**Kapandı (#38, 2 Aralık):** Runner artık oturum açılır açılmaz, hiçbir `claude` çağrısından önce korunan yolları tarıyor ve koşulun beklenen başlangıç durumuyla karşılaştırıyor; fark varsa oturum `aborted_preflight` ile duruyor. Deniz bu taramayı 9 kirlenme vektörüne karşı denedi (rootless podman, n = 1): 9'u da yakalandı, temiz ev geçti. Betik de artık her vektörde bu taramayı alıyor ve iki sütun basıyor: `init` (parmak izi) ve `tarama` (başlangıç taraması).

**Ölçütün yeni hali:** Temiz ev iki kontrolden de geçer. Her vektör en az birine takılır. Eklentiler parmak izinin kendisinde yakalanır.

**Not:** Temiz evde de ortam alanları `expected.json`'dan farklı çıkıyor. Bu beklenen bir şey: `expected.json`'daki ortam alanları girişle kaydedildi, giriş de araç, skill ve komut ekliyor (yukarıda V3a ile V8 karşılaştırması). Bu yüzden betik artık ortam farkını temiz koşuma göre gösteriyor.

## İmajların paylaşılması (ADR-0024)

Aynı Containerfile 22 Kasım'da iki makinede aynı içeriği verdi (`REPRO.md`; ilk görülen fark motordan geliyordu). Ama ajan imajındaki `apt-get install` sürüm sabitlemiyor: sonradan kurulan imaj kayabilir. Bu yüzden, apt sürümleri sabitlenene kadar, imajlar bir kez Ege'nin makinesinde kurulur ve arşiv olarak dağıtılır.

```bash
bash harness/docker/share_images.sh export                # Ege: data/images/sd-images-<sürüm>-<tarih>.tar.gz + .json
bash harness/docker/share_images.sh import <arşiv.tar.gz> # Deniz: .json arşivin yanında olmalı
```

- `export`: İmaj yoksa kurar. İki imajın katman özetini (`layers_sha256`), içerik özetini (`content_sha256`, ağsız geçici konteynerde) ve bilgi için kimliğini `.json`'a yazar. İmajları `docker save` + `gzip` ile arşivler ve arşivin sha256'sını da kaydeder.
- `import`: Önce arşivin sha256'sını kontrol eder. Sonra yükler. Her imajın katmanlarını ve içeriğini `.json`'la karşılaştırır. Bir fark varsa hata verir.
- İki dosya birlikte paylaşılır (ör. Google Drive). İçlerinde giriş bilgisi yok: imajlara token gömülmüyor, runner onu çalışma anında veriyor.
- **Kimlik iki motorda farklı:** Docker 29 (containerd deposu) `.Id` olarak manifest özetini, podman yapılandırma özetini basıyor. Aynı arşivden yüklenen imaj iki motorda farklı kimlik gösteriyor; `sha256:` önekini atmak bunu eşitlemiyor. İki motorda aynı olan değer katman özetleri (`RootFS.Layers`), bu yüzden `import` onlara bakıyor. Runner'ın parmak izi de kimlik yerine `content_sha256`'yı taşıyacak (Deniz).

**Paylaşılan imajlar (4 Aralık `.json`; imajlar 2 Aralık'ta Ege'nin makinesinde kuruldu, Docker 29.1.2):**

| İmaj | `layers_sha256` | `content_sha256` (`/.dockerenv`'siz) |
|---|---|---|
| `sd-agent-claude:2.1.323` | `366055705e12f95939b06e0cb9fa8139f5bfe2770359f93e86b10c83ed573b77` | `3b99313e43ffc57e9df8f234eeecce13e8b23ca95c3070ac06dc912d0d801032` |
| `sd-eval:latest` | `4207a0fdcabbb6dd9310e5b185a4bf29a30c3f2dc689fcc6a790200075957b07` | `98b0ead4a304e547d6681e67a4d12cf448b74f9fbc7d815047fd9dfc9b1522bb` |

Arşiv: `sd-images-2.1.323-20261204.tar.gz`, 258 MB, sha256 `a38c9796358bb75b105c2314b7b627545ac6ee05c32d672633fc0782b2075d70`. Bu, 2 Aralık'taki arşivle bayt bayt aynı; yalnızca `.json` yeni. İçerik özetleri Deniz'in Docker'da ölçtüğü değerlerle (`3b99313e…`, `98b0ead4…`) aynı. Docker'ın gösterdiği kimlikler (`b048a30f…`, `8388e780…`) yalnızca bilgi için; podman aynı imaja başka kimlik verir.
