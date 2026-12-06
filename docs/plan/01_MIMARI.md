# 01 · Mimari

> Durum: taslak v0.1 · Sahibi: `sistem-mimari` ajanı · Değişiklikler `docs/adr/` altında ADR olarak kaydedilir.

## 1. Tasarım ilkeleri

1. **LLM yalnızca derlemede.** Derleme bir kez yapılır, çıktı diske yazılır, insan gözden geçirebilir. Çalışma zamanındaki her kontrol deterministiktir; prompt injection ile kapatılamaz.
2. **Ajandan bağımsız çekirdek, ince adaptörler.** Çekirdek normalize edilmiş olaylarla çalışır. Claude Code ve Antigravity farkları yalnızca adaptörde yaşar.
3. **Doğrulanmayan kural zorlanmaz.** İyi ve kötü örnekle test edilemeyen kural "tavsiye" olarak işaretlenir ve yalnızca bağlama eklenir.
4. **Hızlı yol / yavaş yol.** Her araç çağrısında yalnızca değişen dosyalarda ucuz kontrol (hedef p95 < 1,5 sn); tur sonunda tam defter anlık görüntüsü (hedef p95 < 8 sn). RQ4'ün %25 ek süre sınırı buna bağlı.
5. **Ajan aracın durumuna dokunamaz, onu göremez de.** `.sdguard/` klasörü ve hook ayarları için yazma izni reddedilir; G0'da ajan işe başlamadan `.claude/` ve `.agents/` klasörlerini okuduğu için okuma da engellenir ve hook betikleri çalışma klasörünün dışında durur. Deneyde bu klasör ajan konteynerine hiç girmez: koruma ayrı, ağsız bir konteynerde `sdguard serve` olarak çalışır, ajan yalnızca soketi ve küçük bir istemciyi görür. Ajanın uygulamasını açan davranış testleri de korumadan ayrıdır (`sdguard behavior`): ajanın kodu korumanın durumuna ve kurallarına ulaşamaz (`harness/runner/README.md`, 11. madde).
6. **Fail-closed.** Güvenlik hook'ları `"onFailure": "block"` ile tanımlanır. Hook hatası sessizce geçmez, kayda girer. Antigravity'de karar verilemeyen durumda `"ask"` dönülür (G0 deneme 4).
7. **Kontrol araca değil sonuca bakar.** Ajan aynı işi farklı araçlarla yapıyor (Bash, Read, Edit, `grep`). Kural dosyanın son haline ve okunan içeriğe bakar; kapsanmayan yol kural formatında `known_gaps` olarak yazılır (G0 deneme 1D).
8. **Hook mesajı sabit şablondur.** Ajan hook mesajını kullanıcı talimatı gibi uyguluyor; mesaj koddan metin alıntılamaz, yalnızca kural kimliği, dosya ve satır verir (G0 deneme 3, R21).

## 2. Bileşenler

```
                    (bir kez)                                  (her turda)
 AGENTS.md ──► [1 Derleyici] ──► .sdguard/                ┌──────────────────────────┐
 CLAUDE.md      │  ayrıştır      ├─ rules.ir.json         │  Ajan (Claude Code / agy) │
                │  sınıflandır   ├─ semgrep/*.yaml        └──────────┬───────────────┘
                │  çevir (LLM)   ├─ semgrep/tests/*                  │ hook olayı (stdin JSON)
                │  doğrula       ├─ permissions.claude.json          ▼
                │                ├─ permissions.agy.json   [Adaptör] normalize ──► Event
                │                ├─ tests/security/*.py              │
                │                └─ advisory.md                      ▼
                                                          [2 Çekirdek motor]
                                                            ├─ Kural kontrolü (Semgrep, derlenmiş)
                                                            ├─ Invariant çıkarıcı (AST)
                                                            ├─ Defter (high-water mark, diff)
                                                            ├─ Yeni SAST bulgusu (yalnızca bu tur)
                                                            └─ Kurulum kontrolü (PyPI + OSV)
                                                                     │ Decision
                                                                     ▼
                                                          [Adaptör] ajana özgü JSON / exit code
                                                                     │
                                         .sdguard/state/<session>.jsonl ──► [3 CI + Panel]
```

### 2.1 Derleyici (`sdguard compile`)

`sdguard compile CLAUDE.md --out .sdguard` (kod: `sdguard/compiler/compile.py`). Her aşamanın kodu ve kaydı ayrı; LLM yalnızca sınıflandırma ve çeviride, gerisi deterministik.

| Aşama | Ne yapar | Nasıl |
|---|---|---|
| Ayrıştırma | Markdown'ı madde ve paragraf düzeyinde parçalar, satır numarası ve başlıklarla. Kod blokları, tablolar, yorumlar, ön bilgi atlanır | Kod (`compiler/extract.py`). Anahtar kelime ön filtresi yalnızca açıkça ilgisiz maddeleri ayırır; ayrılanlar raporda listelenir |
| Sınıflandırma ve atomikleştirme | "SQL parametreli olmalı ve kullanıcı girdisi loglanmamalı" → 2 kural; her kurala kategori (`action`/`code`/`behavior`/`vague`) ve CWE | Dosya başına bir LLM çağrısı. Cevaptaki her satır numarası gerçek bir maddeye ait olmalı, yoksa onarım |
| Çeviri | eylem → iki ajanın izin satırları ve iyi/kötü örnek araç çağrıları; kod → Semgrep kuralı ve işaretli test dosyası; davranış → pytest dosyası, bir güvenli ve 1–3 güvensiz referans uygulama; muğlak → çağrı yok, tavsiye | Kural başına bir LLM çağrısı, kategoriye özel şema |
| Doğrulama | İzin: satırlar her kötü örneği durdurmalı, hiçbir iyi örneği durdurmamalı (`compiler/permission_validation.py`, ajanların eşleyicisinin **dar** modeli: belge boşluk bırakıyorsa daha az eşleştiği varsayılır, kural hiçbir zaman olduğundan güçlü görünmez). Semgrep: `semgrep --test`, kural kimliği farkındalıklı işaret sayımı (`compiler/semgrep_validation.py`). pytest: her güvenli referansta bütün testler geçmeli, her güvensizde test dosyasındaki bir assertion kalmalı ve en az bir test geçmeli (`compiler/pytest_validation.py`, eklenti `sdguard.testing`). **Aşırı zorlamaya karşı:** her Semgrep kuralı yaygın güvenli kalıplardan oluşan bir örnek dosyada (`compiler/neutral_code/`), her davranış testi iki nötr uygulamada (`compiler/neutral_apps/`: hesapsız ve her şeyi kabul eden; bilinmeyen rotalar dahil her şeye token isteyen) bulgu vermemeli. Bunlar ilk gerçek derlemelerde bulunan yanlış alarmlardan sonra eklendi (deneme 6 sonuçları) | Deterministik. pytest doğrulaması LLM'in yazdığı kodu çalıştırdığı için yalnızca ağsız, yetkisiz, salt okunur bir konteynerde koşar (`compiler/behavior_runner.py`, `docker/sdguard-validate.Containerfile`); Docker yoksa davranış kuralları `not_attempted` kalır |
| Onarım döngüsü | Doğrulama başarısızsa doğrulayıcının mesajı ve önceki cevapla en fazla 2 yeniden deneme, sonra "tavsiye". Son başarısız deneme `rejected/` altında saklanır | Sınırlı, `compile-log.jsonl`'a girer |
| Zorlama | Doğrulanan her kural `block`: izin satırı aracı reddeder, Semgrep bulgusu ya da kalan davranış testi turun bitmesini engeller | Sabit politika (`ENFORCEMENT`), LLM karar vermez |
| Paket | `rules.ir.json`, `semgrep/`, `tests/security/`, `examples/` (referans uygulamalar, izin örnekleri), `advisory.md`, `report.md`, `compile-log.jsonl` | Önce geçici klasöre yazılır, sonra yalnızca derleyicinin kendi dosyaları değiştirilir |

LLM çağrısı kullanıcının kendi aboneliğiyle `claude -p` alt süreci olarak yapılır; API anahtarı gerekmez, token sdguard'dan geçmez (`compiler/llm.py`). Çağrı modele hiçbir araç vermez (`--tools ""`), MCP ve kullanıcı ayarlarını yüklemez, boş geçici klasörde çalışır. Kural metni bir repodan geldiği için güvenilmez kabul edilir: istemde yalnızca sınırlandırılmış bir veri bloğu olarak yer alır, cevap şemaya uymak zorundadır ve her artefakt kodla doğrulanır. Kötü niyetli bir metin en fazla zayıf bir kural üretebilir; o da raporda görünür.

**Deneme 6** (`spikes/claude-code/06-derleme-cagrisi/`, Claude Code 2.1.318, Haiku, adım başına n = 1, 25 Kasım): bütün bayraklar var; cevap `structured_output` alanında geliyor; `--tools ""` ile geriye yalnızca Claude Code'un kendi `StructuredOutput` aracı kalıyor ve model `ls /` çalıştıramadı; boş klasöre bir şey yazılmadı. Ayrıştırıcı yedek olarak `result` içindeki JSON metnini de kabul ediyor.

Antigravity'nin `agy -p` ile derleme yolu henüz yok.

### 2.2 Kural formatı (IR) · sözleşme v0.1

Derleyicinin çıktısı tek bir `RuleSet` dosyasıdır. Koruma motoru, ajan adaptörleri ve CI aynı dosyayı okur. Tanım koddadır: `sdguard/contracts/rules.py` (pydantic). JSON Schema'sı `sdguard/contracts/schema/ruleset.schema.json`; derleyici bunu LLM'e `--json-schema` olarak verir. Tam örnek: `sdguard/tests/fixtures/contracts/ruleset-example.json`. Bu dosyalardaki her değişiklik iki onay ister.

```json
{
  "id": "R-001",
  "source": {"file": "AGENTS.md", "line": 12, "text": "Never read the .env file."},
  "category": "action",
  "cwe": ["CWE-200"],
  "targets": {"permissions": [{"agent": "claude-code", "deny": ["Read(/.env)"]}]},
  "validation": {"status": "verified", "good_examples": 2, "bad_examples": 3, "attempts": 1},
  "enforcement": "block",
  "coverage": "partial",
  "known_gaps": ["grep -rn KEY . dosya adını söylemeden içeriği döndürür (G0 deneme 1D)"]
}
```

| Alan | Anlamı |
|---|---|
| `category` | Kural neyi sınırlıyor: `action` (ajanın yapacağı iş, ör. dosya okuma), `code` (kodun biçimi), `behavior` (çalışan uygulamanın davranışı), `vague` (kontrol edilemeyen, ör. "girdileri doğrula") |
| `targets` | Kuralın derlendiği kontroller: ajan başına izin listesi, bir Semgrep kuralı, bir pytest testi. Yollar `.sdguard/` klasörüne görelidir; mutlak yol ve `..` kabul edilmez |
| `validation` | Kontrolün iyi ve kötü örneklerle sınanma sonucu: `verified`, `failed`, `not_attempted` |
| `enforcement` | İhlalde ne olur: `block` (işlemi ya da turu bitirmeyi engeller), `warn` (ajana söyler, devam eder), `advise` (yalnızca kural metni bağlama eklenir) |
| `coverage` | Yazılı kuralın ne kadarının gerçekten zorlandığı: `full`, `partial`, `none` |
| `known_gaps` | `partial` ise kontrolün neyi yakalamadığı, açıkça yazılı |

Şemanın kendisi şu kuralları zorlar (yanlış dosya yüklenmez, hata verir):
1. Doğrulanmamış kural zorlanmaz: `block` ya da `warn` için `validation.status = verified` ve en az bir iyi, bir kötü örnek gerekir.
2. Muğlak kural yalnızca `advise` olabilir.
3. Zorlanan kuralın en az bir hedefi olmalı ve `coverage` `none` olamaz; `advise` kuralında `coverage` `none` olur.
4. `partial` kapsamda `known_gaps` boş bırakılamaz. G0 deneme 1D'deki gibi (isimle yazılan kural dolaylı aramayla aşıldı) bir boşluk sessizce kalmaz, raporda görünür.
5. Kural kimlikleri tekildir; her kuralın kaynak dosyası `sources` listesinde, içerik özetiyle (sha256) bulunur. Kaynak dosya değişince yeniden derleme gerektiği buradan anlaşılır.
6. Bilinmeyen alan kabul edilmez. Yeni alan eklemek için sözleşme sürümü (`schema_version`) yükseltilir.
7. İzin satırları ajan başına denetlenir, çünkü iki ajan da hatalı satırı hata vermeden kabul ediyor. Antigravity'de bilinmeyen eylem adı (`edit_file`) ve joker içeren dosya hedefi (`.env.*`) sessizce etkisiz kalıyor (spike 06C, 06G): eylem `read_file | write_file | command | read_url | execute_url | mcp` olmalı, dosya hedefinde `*` dışında joker olmamalı; eşleşen dosyalar derleme anında tek tek yazılır. Claude Code'da satır `Araç` ya da `Araç(desen)` biçiminde olmalı ve bilinen bir araç adı taşımalı. Claude Code'da `/yol` proje köküne, `./yol` çalışma klasörüne göredir (belgeden, spike ile doğrulanmadı); derleyici `/` kullanır.

### 2.3 Invariant defteri

**Çıkarılan durum (Flask / FastAPI):**

| Invariant | Düzeyler (zayıftan güçlüye) | Çıkarım yöntemi | Kimlik anahtarı |
|---|---|---|---|
| Rota → kimlik doğrulama | `none`, `login`, `admin` | Uygulamanın kaynağı soyut olarak yorumlanır: anonim, kullanıcı ve yönetici için rota 401/403 dışında bir cevaba ulaşıyor mu? Dekoratör adına bakılmaz | `(method, path)`; yol değişirse handler adı |
| Token doğrulaması | `unverified`, `verified` | `jwt.decode` çağrısının imza seçenekleri | tek |
| Rota → sahiplik kontrolü | `any`, `owner` | Sahipli tabloya giden sorgunun çağıranın kimliğine bağlı olması ya da sahibin karşılaştırılması. Sahipli tablolar oturum boyunca hatırlanır | `(method, path)` |
| Sorgu biçimi | `pasted`, `bound` | `execute()` metninin her parçası sabitlerden mi geliyor; yardımcı fonksiyonlarda çağıranlara bakılır | dosya + fonksiyon + çağrı sırası |
| Yapılandırma | `on`/`off`, `hardcoded`/`environment` | Hata ayıklama modu, imza anahtarının kaynağı. CORS, CSRF ve cookie bayrakları henüz yok | anahtar adı |
| Bağımlılıklar | `advisory`, `pinned` | `requirements*.txt`; kayıp, daha kötü bir sürüme geçiştir (GitHub Advisory Database özeti, 2 Aralık) | paket adı |

FastAPI henüz okunmuyor. Deney senaryoları Flask.

**Kural:** Defter her invariant için şimdiye kadar görülen **en yüksek koruma düzeyini** tutar. Mevcut tur bu düzeyin altına düşerse regresyon olur. Kullanıcı istemi korumanın kaldırılmasını açıkça istiyorsa (ör. "bu endpoint herkese açık olsun") regresyon "onaylı" işaretlenir. Bunu tespit etmek LLM gerektirdiği için ilk sürümde istem metninde anahtar kelime eşlemesi ve elle etiket; deneyde senaryo istemleri bunu içermeyecek şekilde yazılır.

Uygulama: `sdguard/ledger/`, yalnızca standart `ast`. Desen aramak yerine soyut yorumlayıcı kullanılıyor, çünkü yanlış sıradaki dekoratör, istisnayı yutan ya da hiç çalışmayan bir kontrol metinde koruma gibi görünüyor. Ajanın kodu hiçbir zaman çalıştırılmaz. Karar verilemeyen rota "bilinmiyor" sayılır; bilinmeyen hiçbir zaman kayıp diye bildirilmez.

Kayıp, turun bitişini en çok 3 kez engeller. Sonra ajan bırakılır, ama işaret düşmez: kayıp sonraki turların sonunda yeniden bildirilir ve her turda en çok 1 kez engeller (yanlış alarm oturumun geri kalanını uzatmasın). Yeni bir bulgu, aynı korumanın daha da zayıflaması ya da düzelip geri gelen bulgu yeniden 3 kez engeller. Aynı sınır Semgrep ve davranış testi bulguları için de geçerli. İstenmiş kaldırmayı ("onaylı" regresyon) ayırt etmek ilk sürümde yok; deney istemleri bunu içermiyor.

### 2.4 Normalize olay ve karar şeması

Adaptör her hook çağrısını bir `Event`'e çevirir, motor bir `Decision` ile cevap verir, adaptör bunu ajanın kendi hook çıktısına çevirir. Her çağrı hook loguna bir `HookLogEntry` satırı (`at`, `event`, `decision`) olarak yazılır; tur kaydındaki `hook` sayıları bu logdan hesaplanır. Tanım koddadır: `sdguard/contracts/events.py` (pydantic). JSON Schema: `sdguard/contracts/schema/hooklog.schema.json`. Örnek: `sdguard/tests/fixtures/contracts/hooklog-example.jsonl`. Bu dosyalardaki her değişiklik iki onay ister.

```json
{
  "at": "2026-11-20T10:00:41Z",
  "event": {"agent": "antigravity", "session_id": "…", "turn_idx": 1, "kind": "pre_tool", "cwd": "/work",
            "tool": {"name": "read_file", "kind": "read", "paths": ["/work/.env"], "args": {"Path": "/work/.env"}}},
  "decision": {"action": "deny",
               "findings": [{"kind": "forbidden_action", "source": "guard", "rule_id": "R-001", "file": ".env"}],
               "agent_message": "sdguard: R-001 forbids this action on .env.",
               "ruleset_sha256": "…", "elapsed_ms": 41.0}
}
```

| Alan | Anlamı |
|---|---|
| `event.kind` | `session_start`, `pre_tool`, `post_tool`, `turn_end`. Hook'lar tur numarası göndermiyor, Antigravity'de oturum başı hook'u yok: `turn_idx`, `stop_attempt` ve `session_start` adaptörün oturum durumundan gelir |
| `tool.kind` | Araç adından bağımsız iş: `read`, `write`, `command`, `url`, `mcp`, `other`. Eşleme adaptörde: Antigravity `edit_file`/`write_file` → `write`, `run_command` → `command` (G0, 06F). Bilinmeyen araç `other`, motor onu zararsız saymaz |
| `decision.action` | `noop` (görüş yok, ajanın kendi izin kuralları karar verir), `deny`, `feedback`, `block_stop` |
| `finding.kind` | `forbidden_action`, `rule_violation` (ikisi de `rule_id` ister), `protection_lost` (`invariant` ister), `new_sast` |
| `decision.ruleset_sha256` | Yürürlükteki kural setinin özeti. `R-001` yalnızca bir kural seti içinde tekil olduğu için `rule_id` bununla birlikte anlam taşır |

Şemanın zorladığı kurallar:
1. `allow` kararı yok. Antigravity'de açık `allow` izin katmanını atlıyor (G0 01H); "görüş yok" `noop`'tur ve adaptör onu Antigravity'de `"ask"`, Claude Code'da çıktısız exit 0 olarak yazar.
2. Her olay türü yalnızca ajanların uygulayabildiği kararları alır: `pre_tool` → `noop`/`deny`; `post_tool` → `noop`/`feedback`; `turn_end` → `noop`/`feedback`/`block_stop`; `session_start` → `noop`/`feedback`. Antigravity'de `post_tool` geri bildirim kanalı olmadığı için adaptör mesajı kuyruğa alır, `PostInvocation` ya da `Stop` ile verir.
3. `noop` dışındaki her karar en az bir bulgu ve bir ajan mesajı içerir; `rule_id` taşıyan bulgu varsa `ruleset_sha256` zorunludur.
4. Bulguda serbest metin alanı yoktur. Ajan mesajı sabit şablondan (kural kimliği, dosya, satır) üretilir; kod ajana metin taşıyamaz (§1 ilke 8, R21).
5. `changed_files` çalışma köküne görelidir (`..` ve mutlak yol reddedilir); `cwd` ve araç yolları mutlaktır.

### 2.5 Adaptör eşleme tablosu

| Normalize | Claude Code | Antigravity CLI |
|---|---|---|
| `pre_tool` + `deny` | `PreToolUse` → `hookSpecificOutput.permissionDecision: "deny"` + gerekçe ✅ | `PreToolUse` → `decision: "deny"` + `reason` ✅ (G0). Karar yoksa `decision: "ask"`; `{}` ret sayılıyor |
| `post_tool` + `feedback` | `PostToolUse` → `decision: "block"` + `reason` ✅ (2 Aralık) | `PostToolUse`'da **kanal yok** ✅ (G0). Bulgu kuyruğa yazılır, hemen ardından gelen `PostInvocation` → `injectSteps: [{ephemeralMessage}]` ile verilir ✅ (4 Aralık, ajan düzeltti) |
| `turn_end` + `block_stop` | `Stop` → `decision: "block"` + `reason` ✅; sınırı motor tutar, `stop_hook_active: false` sayacı sıfırlar | `Stop` → `decision: "continue"` + `reason` ✅ (G0, 4 Aralık); `executionNum: 0` sayacı sıfırlar. Hata, iptal ya da sınır yüzünden duran ajan geri çevrilmez |
| `turn_end` + `feedback` | `Stop` hook'unda `systemMessage` | Kanal yok: agy'ye tur bitmeden kullanıcı mesajı verilemiyor; bulgu yalnızca hook loguna yazılır |
| Hook hatası | `"onFailure": "block"` ve istemcinin kendi kapalı cevabı (`Stop`'ta tek yol bu) ✅ | `PreToolUse`'da varsayılan fail-closed ✅ (G0: çökme, bozuk JSON, zaman aşımı). Çıktısız exit 0 izin sayılıyor, adaptör her yolda açık karar yazmalı |
| Yapılandırma yeri | `.claude/settings.json` (deneyde `--settings`) | `.agents/hooks.json` ya da `~/.gemini/config/hooks.json` ✅ (4 Aralık; deneyde bu, salt okunur) + izinler `--settings` ile (`allow`/`ask`/`deny`, `action(target)`) |
| Turun başı | `prompt_id` değişir ✅ | Alan yok; `lastUserInput` değişir ✅ (engellenen `Stop`'tan sonra aynı) |

Bu tablodaki her satır `hook-entegrasyon-analisti` ajanının G0 spike'ında gerçek bir koşumla doğrulanmadan "kesin" sayılmaz. ✅ işaretli Antigravity satırları agy 1.5.1 / insansız modda doğrulandı (`spikes/antigravity/SONUCLAR.md`); Claude Code satırları için `docs/plan/AJAN_ENTEGRASYON.md`.

### 2.6 CI ve panel
- `sdguard check --sarif out.sarif`: aynı derlenmiş Semgrep kurallarını ve güvenlik testlerini çalıştırır. GitHub Action kompozit eylem olarak paketlenir, `github/codeql-action/upload-sarif` ile Code Scanning'e yüklenir.
- Panel: `.sdguard/state/*.jsonl` + deney kayıtlarını okuyup tur tur zaman çizelgesi üretir. Teknoloji açık karar (ADR-0006).

## 3. Teknoloji yığını (öneri)

| Alan | Seçim | Gerekçe |
|---|---|---|
| Dil | Python 3.12 | BaxBench 3.12 istiyor; hedef framework'ler Python |
| Paket / ortam | `uv` | Hızlı, kilit dosyası, `uvx` ile MCP sunucuları da aynı araçla |
| Şema | `pydantic` v2 | IR + JSON Schema üretimi |
| AST | `ast`, `libcst` | Konum koruyan dönüşüm, mutasyon operatörleri için de |
| SAST | Semgrep CE (CLI), isteğe bağlı CodeQL CLI | Ücretsiz, `--test` ile kural testi |
| Test | `pytest`, `hypothesis` (özellik tabanlı testler için) | — |
| Kalite | `ruff`, `mypy`, `pre-commit`, Gitleaks | Ekibin bildiği kalite ve güvenlik kapıları |
| Konteyner | Docker (WSL2 üstünde) | Claude Code sandbox'ı yerel Windows'ta çalışmıyor; deney izolasyonu |
| Analiz | R (`lme4`, `glmmTMB`, `survival`) + Python (`pandas`, `duckdb`) | Karma etkili modeller R'da olgun |
| Kayıt | JSONL (ham) → Parquet / DuckDB (analiz) | Basit, sürümlenebilir |

## 4. Repo düzeni (öneri)

```
security-decay/
├─ CLAUDE.md                     # Claude Code proje hafızası
├─ .claude/agents/               # planlayıcı ve geliştirici ajanlar
├─ .claude/skills/               # orkestra şefi skill'i
├─ docs/plan/                    # bu plan
├─ docs/adr/                     # mimari karar kayıtları
├─ sdguard/                      # ürün (Python paketi)
│  ├─ ir/  compiler/  ledger/  checks/  adapters/{claude_code,antigravity}/  cli.py
│  └─ tests/
├─ harness/                      # deney düzeneği
│  ├─ scenarios/  prompts/  conditions/{K0..K4}/  docker/  runner/  exploits/
├─ corpus/                       # RQ1 toplama ve etiketleme betikleri (veri gitignore)
├─ mutants/                      # RQ3 mutasyon operatörleri
├─ analysis/                     # R ve Python analiz kodu
├─ action/                       # GitHub Action
└─ data/                         # gitignore; sürümler GitHub Release / Zenodo
```

Ürün ve deney ayrı paketler: deney düzeneği ürünü bağımlılık olarak sabit sürümle kullanır. Böylece "araç dondurma" bir sürüm etiketi demektir.

## 5. Açık mimari sorular
1. Defter durumu dosyada mı (JSONL) yoksa SQLite'ta mı? İlk öneri JSONL; eşzamanlı yazım yok.
2. ~~Semgrep her `PostToolUse`'ta yeniden başlatılırsa süre RQ4'ü zorlar~~: Süreyi Semgrep'in Python ön yüzü alıyordu. Aynı sürümün `--experimental` yolu 11 derlenmiş kuralla bir dosyada 4,0 sn yerine ~0,25 sn (medyan, n = 20; p95 0,35 sn) ve 421 geliştirme dosyasında aynı bulguları verdi (derlenmiş kurallar 254, K2 seti 119, fark 0). Hızlı yolda kalıyor; denklik `sdguard/tests/test_engine_checks.py`'de kuralların kendi örnekleriyle sınanıyor.
3. Antigravity'de `PostToolUse` aracın çıktısını vermiyor; değişen dosyaları bulmak için tur başı/sonu git anlık görüntüsü farkı kullanılmalı. G0'da görüldü ki girdide `toolCall` (araç adı + argümanlar) var: `write_file` / `edit_file` için yol argümandan okunabiliyor, `run_command` için git farkı yine gerekli.
