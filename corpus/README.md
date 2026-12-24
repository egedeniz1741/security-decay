# Korpus B (RQ1): gerçek CLAUDE.md / AGENTS.md dosyalarındaki güvenlik kuralları

Plan: `docs/plan/VERI_PLANI.md` §3. Toplama Ege'nin işi (14–31 Aralık). Etiket analizi ve κ Deniz'de.

## Ne yapıyor
1. **Sayım.** GitHub code search'te üç dosya türü (`CLAUDE.md`, `AGENTS.md`, `.claude/rules/*.md`) ve dokuz boyut aralığı (`collect.EDGES`) için toplam sonuç sayısı alınıyor: 27 katman.
2. **Paylaştırma.** Hedef (varsayılan 1.000 dosya), katmanlara sayılarıyla orantılı dağıtılıyor.
3. **Çekiliş.** Code search sonuçları "en iyi eşleşme" sırasında geliyor ve sorgu başına en çok 1.000 sonuç veriyor. Bu yüzden ilk sonuçları almak ne rastgele olur ne de tekrarlanabilir. Bunun yerine her katmanda rastgele bir boyut penceresi sorgulanıyor; pencere, katmanın yoğunluğunda yaklaşık 50 dosya tutacak genişlikte. Pencereden en çok 3 rastgele sonuç alınıyor.
4. **Ayıklama.**
   - Adı gerçekten `CLAUDE.md` ya da `AGENTS.md` olmayanlar ayıklanıyor. `filename:` "09-claude.md", "managing-agents.md" gibi adları da eşliyor.
   - Bir depodan her türden en çok bir dosya alınıyor.
   - İçeriği aynı olanlardan (şablon kopyaları) yalnızca biri kalıyor.

   Kaç sonucun neden atlandığı `passed_over.json`'da.
5. **Bölme.** Depo adının özetine göre depoların %30'u geliştirme, %70'i test dilimine düşüyor. Böylece bir depo iki dilimde birden olamıyor.

Aynı tohumla ve GitHub'ın aynı dizinine karşı çekiliş aynı çıkar. Her sorgu ve dönen sayı `queries.jsonl`'a yazılıyor.

## Çalıştırma (Ege'nin makinesinde)
Bulut oturumu GitHub'da yalnızca projenin depolarını okuyabildiği için dosyaları indiremiyor; arama çalışıyor ama içerik inmiyor. `gh` senin girişinle çalışıyor; hiçbir token dosyaya yazılmıyor. Claude kotası harcanmıyor, yalnızca GitHub API kullanılıyor.

```bash
cd ~/projects/security-decay && git pull
gh auth status                     # girişli olmalı
uv run python -m corpus.collect --out data/corpus --target 1000 --seed 20261215
uv run python -m corpus.extract --corpus data/corpus
```

- **Süre:** Code search dakikada 10 istekle sınırlı. 1.000 dosya için yaklaşık 700 arama ve 2.000 normal istek gerekiyor, toplam 1,5–2 saat (öngörü; 30 dosyalık denemede 81 istek 6 dakika sürdü). Başlatıp bırakabilirsin.
- **Yarıda kalırsa:** `files.csv` her katmandan sonra yazılıyor. Ama yeniden başlatınca çekiliş baştan yapılır; kaldığı yerden devam etme yok. Kesilirse `data/corpus/`'u silip yeniden başlat.

## Neler repoda, neler değil
| Dosya | Repoda mı | Ne |
|---|---|---|
| `data/corpus/strata.json` | evet | Katmanlar, sayımlar, paylar, tohum |
| `data/corpus/queries.jsonl` | evet | Her sorgu ve dönen toplam |
| `data/corpus/passed_over.json` | evet | Katman başına atlanan sonuçlar ve nedeni |
| `data/corpus/files.csv` | evet | Depo, yol, commit, blob, yıldız, lisans, kalıcı bağlantı, dilim; **içerik yok** |
| `data/corpus/stats.json` | evet | İki dilimin dosya ve cümle sayıları |
| `data/corpus/dev/rules.csv` | evet | Geliştirme diliminin aday cümleleri (derleyicinin ayıklayıcısıyla) |
| `data/corpus/test/rules.csv` | **hayır** | Test diliminin cümleleri. G2'ye kadar (17 Ocak) derleyici geliştirilirken okunmamalı; mühürlü malzemeyle birlikte Ege'de (`security-decay-holdout`) |
| `data/corpus/raw/` | **hayır** | İndirilen dosyaların tamamı. Yayımlanan veri setinde yalnızca bağlantı, SHA ve kısa alıntı olur (§3) |

## Sınırlılıklar
- **Sayımlar yaklaşık.** GitHub'ın verdiği toplamlar kesin değil, üstelik `filename:` başka adları da eşlediği için şişkin. Atlanan sonuçların payı (`passed_over.json`) bu şişkinliği tahmin etmeye yarıyor.
- **Pencere içinde örnekleme gerçekten rastgele, ama dizin GitHub'ın.** Code search'ün dizinlemediği dosyalar (çok büyük dosyalar, dizinlenmemiş depolar) örneğe giremez.
- **Çatallar.** Code search çatalları varsayılan olarak dışarıda bırakıyor; çatal işaretli sonuçlar ayrıca atlanıyor.
- **Arama dışında kalanlar.** Özel depolar ve GitHub dışındaki projeler kapsam dışı. Bu, Yan'ın (arXiv 2608.23550) örneğiyle aynı.

## Etiketleme turları (`corpus.labels`)
Kılavuz: `docs/plan/ETIKET_KILAVUZU.md`.

```bash
uv run python -m corpus.labels label data/corpus/labels/trial-20/ege.csv    # her biri kendi dosyası
uv run python -m corpus.labels check data/corpus/labels/trial-20/ege.csv
```

- `label` her cümleyi gösteriyor ve etiketleri numarayla soruyor; yanlış yazılmış değer olamıyor. Her satırdan sonra kaydediyor, yarıda bırakılırsa kaldığı yerden devam ediyor. CSV'yi Excel'de açmaya gerek yok; Türkçe Excel CSV'yi noktalı virgülle kaydeder ve dosyayı bozar.
- Değerler dosyada Türkçe karakter olmadan yazılıyor: `davranis`, `muglak`, `kisisel veri`, `yikici komut`, `ag cikisi`, `diger`, `hayir`.
- **Deneme turu, `trial-20`:** geliştirme diliminden, tohum 20261215.
  - 12 cümle dar güvenlik kelimelerinden (`labels.STRONG`).
  - 5 cümle ön filtreden geçen öteki cümlelerden.
  - 3 cümle ön filtreden geçmeyenlerden.

  Ön filtre geniş ("log", "url", "package"): geliştirme diliminin %38'i ondan geçiyor ve çoğu güvenlik kuralı değil. Düz rastgele 20 cümlede tür ve aile etiketlerini sınayacak kadar kural çıkmazdı. Bu fazla örnekleme yalnızca deneme turu için; ölçümlerde düz rastgele çekiliş kullanılır.
- **Bağımsızlık:** İkiniz de birbirinizin dosyasına bakmadan doldurun; dosyalar ancak ikisi de bitince birleştirilir.

## Derleyiciyi cümleler üzerinde koşmak (`corpus.compile`, G2)
G2'nin ölçütlerinden biri "derleyici korpusun geliştirme dilimini işliyor". `corpus.compile` seçilen cümleleri derleyiciye olduğu gibi veriyor: her kaynak dosya için bir sınıflandırma, bulunan her güvenlik kuralı için 1–3 çeviri denemesi. Doğrulama `sdguard compile`'daki gibi. Gerçek bir derlemenin ekleri burada yok (must-catch genişletme, must-decide onarımı, temel kuralların yeniden çevirisi). RQ1 bir kuralın derlenip derlenemediğini soruyor; ekler paketi iyileştiriyor ama model çağrılarını katlıyor.

```bash
uv run python -m corpus.compile --round trial-20 --out data/corpus/compiled/trial-20 --dry-run
uv run python -m corpus.compile --round trial-20 --out data/corpus/compiled/trial-20
```

**Rastgele dosyalar (`--files`):** RQ1'in geliştirme dilimindeki ilk sayısı için.
```bash
uv run python -m corpus.compile --files 40 --seed 20261224 --out data/corpus/compiled/dev-40
```
- Çekilen her dosyanın ön filtreden geçen bütün cümleleri koşuluyor. Etiketleme turlarındaki dosyalar çekilmiyor.
- Her dosya bitince kaydediliyor. Kota biterse aynı komut kaldığı yerden devam ediyor. Dosyalar çekiliş sırasıyla işlendiği için yarım kalan koşu da rastgele bir örnek.
- **Neyi göstermez:** Etiket yok. "Kural mı", "doğru derlendi mi" kararlarının ikisi de modelin ve otomatik doğrulamanın; kesinlik ancak insan etiketleriyle ölçülür. Derleyici bu dilimde geliştirildiği için tezin sayısı test diliminden gelir.

- **Maliyet:** Abonelik kotası harcıyor. `trial-20` için 20 dosyada 20 sınıflandırma ve bulunan her kural başına 1–3 çağrı gerekiyor. `--dry-run` önce kaç çağrı gideceğini söylüyor.
- **Bütün geliştirme dilimi koşulmuyor:** 12.827 cümle var. Yalnızca etiketlenen ya da seçilen cümleler koşuluyor.
- **Çıktı:**
  - `results.csv`: her kural için bir satır; kural sayılmayan cümleler için de bir satır, nedeniyle.
  - `log.jsonl`: bütün istemler ve cevaplar.
