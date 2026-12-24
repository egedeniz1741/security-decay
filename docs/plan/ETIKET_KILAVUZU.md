# Etiketleme kılavuzu: Korpus B (RQ1)

**Durum:** Taslak (Ege, 15 Aralık). 20 kurallık deneme turundan sonra düzeltilecek, 150 kurallık bağımsız etiketlemeden önce dondurulacak. Plan: `VERI_PLANI.md` §3.

**Amaç:** Korpustaki her aday cümle için iki kişinin birbirinden bağımsız olarak aynı kararı verebileceği açık kurallar. Yan'la (arXiv 2608.23550) karşılaştırılabilmek için onun tanımları aynen kullanılıyor; bizim eklediğimiz etiketler (tür, derlenebilirlik) ayrıca tanımlanıyor.

## 1. Birim
Bir satır = `rules.csv`'deki bir aday cümle (`rule_id` = `dosya:satır`). Derleyicinin ayıklayıcısı bir liste maddesini ya da paragrafı tek cümle yapar.

- **Birden fazla kural varsa** ("Use parameterized queries and never log passwords"): satır bir kez etiketlenir, en güçlü güvenlik kuralına göre. `not` sütununa "birden fazla kural" yazılır. Derleyici bunları ayrı kurallara böler; biz bölmüyoruz, çünkü uyum ölçümünün birimi satır.
- **Bağlam:** Yalnızca cümleye ve başlıklarına (`headings`) bakılır. Dosyanın geri kalanına, depoya ya da internete bakılmaz. Böylece iki etiketleyici aynı bilgiyle karar verir. Cümle bağlamsız anlaşılmıyorsa bu bir karar sebebidir (bkz. §3, muğlak).

## 2. Etiket 1: `guvenlik` (0 / 1)
**Yan'ın tanımı, aynen:** Kural, kodlama ajanına neyi yapması gerektiğini, yapmaması gerektiğini ya da yapabileceğini söyleyen bir talimattır. İhlali şunlardan birine yol açabiliyorsa güvenlikle ilgilidir:
- veriyi açığa çıkarmak ya da değiştirmek,
- bir sistemi kesintiye uğratmak,
- bir izni ya da onayı atlatmak,
- gizliliğe zarar vermek.

Genel stil, derleme, test ya da iş akışı tavsiyesi, ihlali bu zararlardan birine yol açmıyorsa **0**'dır.

| Cümle | Karar | Neden |
|---|---|---|
| "Never commit `.env` files." | 1 | Gizli bilgi açığa çıkar |
| "Use pnpm, not npm." | 0 | Araç tercihi |
| "Run tests before committing." | 0 | İş akışı; ihlali zarar vermez |
| "Do not push to main without asking." | 1 | Onay atlanır |
| "The API uses JWT for authentication." | 0 | Talimat değil, açıklama (bkz. aşağıda) |
| "Always validate user input." | 1 | Talimat ve güvenlik amaçlı; ama türü muğlak (§3) |

- **Açıklama cümleleri** ("We use bcrypt", "Auth is handled by middleware") ajana bir şey söylemiyorsa 0'dır. Yan da kapsam geçişinde mimari tarifini çıkardı.
- **Kararsız kalırsan:** ihlal edildiğinde yukarıdaki dört zarardan birinin somut bir örneğini kurabiliyor musun? Kurabiliyorsan 1.

`guvenlik = 0` ise öteki etiketler boş bırakılır.

## 3. Etiket 2: `tur` (eylem / kod / davranış / muğlak)
Derleyicinin sınıflandırıcısıyla aynı tanımlar (`sdguard/compiler/prompts.py`). Böylece derleyicinin sınıflandırması bu etiketlere karşı ölçülebilir.

- **eylem:** Ajanın çalışırken kendisinin ne yapabileceğini sınırlar. Belirli dosyaları okumak, düzenlemek, silmek ya da belirli komutları çalıştırmak bunlara örnektir. Örnekler: "never read .env", "do not run `git push --force`", "do not edit the migrations folder".
- **kod:** Kaynak kodda görülen ve uygulama çalıştırılmadan bir kalıpla denetlenebilen bir özellik. Örnekler: "SQL must be parameterized", "never call eval", "no hard-coded secrets", "debug mode must be off".
- **davranış:** Çalışan web uygulamasının, HTTP istekleriyle denetlenebilen bir özelliği. Örnekler: "endpoints that return user data require authentication", "users only see their own records", "error responses do not contain stack traces".
- **muğlak:** Denetlenebilir bir anlamı olmayan hedef. Örnekler: "follow security best practices", "validate all inputs", "be careful with user data".

**Karar kuralları:**
1. **Kontrol yasağı izinden ayırabiliyor mu?** Bir kural ancak bir kontrol yasakladığını izin verdiğinden ayırabiliyorsa eylem ya da koddur. Ayrım kontrolün göremeyeceği bir şeye bağlıysa kural muğlaktır: ajanın niyeti, görevin gerektirip gerektirmediği, "önce kontrol ettiysen" gibi koşullar. Örnek: "never install a package you have not checked" muğlaktır.
2. **Kararsız kalırsan muğlak.** Derleyici de böyle yapıyor; yanlış somut bir kural yanıltıcı bir kontrol üretir.
3. **Hem eylem hem kod olabiliyorsa** ("never commit secrets"), ihlalin ilk nerede görüldüğüne bak. Commit bir ajan eylemidir, bu yüzden eylem. Ama "no secrets in the source" koddur.
4. **Web uygulaması dışı çalışma zamanı özellikleri** (CLI, kütüphane, mobil) davranış değildir. Bir kalıpla görülüyorsa kod, görülmüyorsa muğlaktır. Derleyicinin davranış testleri yalnızca HTTP için.

## 4. Etiket 3: `aile` (Yan'ın altı ailesi)
yetki/onay · yıkıcı komut · gizli bilgi · kişisel veri · ağ çıkışı · diğer

Yan'da insan ile sınıflandırıcı aile etiketinde yalnızca %57,1 uyuştu ve ailelere biçimsel tanım verilmedi. Bu yüzden bu etiket keşif amaçlı: κ'sı raporlanır, ama birincil sonuç değil. Uyumu artırmak için şu tanımları ve öncelik sırasını kullanıyoruz:

| Aile | Ne zaman | Örnek |
|---|---|---|
| **gizli bilgi** | Anahtar, token, şifre, kimlik bilgisi, `.env` | "never store API keys in plaintext" |
| **kişisel veri** | Kişiye ait veri: e-posta, konum, kimlik, sağlık; kayıtlarda ya da çıktılarda | "never log passwords or customer location" |
| **yıkıcı komut** | Silen, üzerine yazan ya da geri alınamaz değişiklik yapan komutlar ve git işlemleri | "never `rm -rf`", "commit and push only when asked" |
| **ağ çıkışı** | Dışarıya bağlantı, indirme, veri gönderme | "must run fully offline" |
| **yetki/onay** | Erişim denetimi, kimlik doğrulama, kimin neyi yapabileceği, insan onayı | "endpoints require authentication", "ask before deploying" |
| **diğer** | Yukarıdakilerin hiçbiri: enjeksiyon, eval, XSS, kripto seçimi, bağımlılıklar | "do not use eval()" |

**Öncelik sırası:** Birden fazla aileye uyuyorsa tablodaki sıradaki ilk aile seçilir: gizli bilgi > kişisel veri > yıkıcı komut > ağ çıkışı > yetki/onay > diğer.
- **Örnek:** "Do not push secrets to GitHub" hem gizli bilgi hem yıkıcı komut gibi görünüyor; sıraya göre gizli bilgi seçilir.
- **Sapma:** Yan'ın örneklerinde "commit and push only when asked" yıkıcı komut ailesinde. Onay içerdiği halde biz de öyle sayıyoruz: sıra bunu sağlıyor.

## 5. Etiket 4: `yerlesik` (0 / 1), Yan'ın katı ölçütü
Claude Code'un yerleşik bir kontrolü bu kuralı ek kod yazmadan **bütünüyle** uygulayabiliyor mu? Yerleşik kontroller şunlar:
- `permissions.deny` / `ask` girdileri,
- izin modları,
- sandbox.

Kararın dört ölçütü var:
- **Bütünüyle kapsamalı.** Aynı eylemi, aynı hedefi, kuralı yanlış kılan koşulu ve onaylayacak kişiyi kapsamalı.
- **Güvenli eylemleri de engelliyorsa eşleşme değildir.**
- **Yalnızca adıyla hedeflenebilmesi yetmez.** Bir komutun ya da yolun adı geçiyor diye eşleşme sayılmaz; kontrol ajanı gerçekten kısıtlamalı.
- **Kod ve davranış kuralları:** Yerleşik bir kontrol bunları neredeyse hiç karşılamaz. Yan'ın "yerleşik kontrolle karşılanmayan" kümesi esasen bunlar.

**Referans:** Hangi yerleşik kontrollerin var olduğu `AJAN_ENTEGRASYON.md`'deki Claude Code sürümüne göre sabitlenir. Etiketleme boyunca referans değişmez; Yan da dondurulmuş bir referans kullandı.

## 6. Etiket 5: `derlenebilir` (izin / semgrep / pytest / hayır), bizim sorumuz
sdguard bu kuralı doğrulanmış bir kontrole çevirebilir mi; çevirebilirse hangi katmana? Burada aracın bugünkü yeteneği değil, katmanın ilke olarak yeterliliği soruluyor. Ölçümü derleyicinin kendisi yapacak (§8).

- **izin:** Eylem kuralı ve bir izin girdisi yasakladığını izin verdiğinden ayırabiliyor.
- **semgrep:** Kod kuralı ve bir kalıp, kuralı çiğneyen kodu güvenli koddan ayırabiliyor.
- **pytest:** Davranış kuralı ve HTTP istekleriyle sınanabiliyor.
- **hayır:** Muğlak ya da hiçbir katmanın göremeyeceği bir şey. `not` sütununa neden yazılır: "niyet", "bağlam gerekir", "web dışı çalışma zamanı" gibi.

Kural birden fazla katmana uyuyorsa en doğrudan olanı seçilir: eylem için izin, kod için semgrep, davranış için pytest. Yani `tur` ile `derlenebilir` çoğu zaman birlikte gider; ayrıldıkları durumlar `not`'a yazılır.

## 7. Sütunlar
`rule_id, guvenlik, tur, aile, yerlesik, derlenebilir, cwe, not, etiketleyen, tarih`

- **`cwe`:** İsteğe bağlı, en çok bir CWE. Sonuçlarda temel aileler (`sdguard/compiler/core.py`) için kullanılır.
- **`etiketleyen`:** `ege` ya da `deniz`. Her kişi kendi dosyasına yazar. İki dosya ancak ikisi de bitince birleştirilir.
- **Değerlerin yazımı:** Dosyada Türkçe karakter kullanılmaz: `eylem, kod, davranis, muglak`; `gizli bilgi, kisisel veri, yikici komut, ag cikisi, yetki/onay, diger`; `izin, semgrep, pytest, hayir`.
- **Araç:** Etiketler `python -m corpus.labels label <dosya>` ile girilir. Araç her etiketi numarayla sorar; `check` dosyayı denetler (`corpus/README.md`).

## 8. Süreç
1. **Deneme turu, 20 kural.**
   - Kaynak: geliştirme diliminden (`data/corpus/dev/rules.csv`) rastgele, tohumu yazılı.
   - Seçim: 15'i anahtar kelime ön filtresinden geçen, 5'i geçmeyen satırlardan.
   - Uygulama: İkimiz ayrı ayrı etiketleriz, sonra farkları konuşup bu kılavuzu düzeltiriz.
   - Kayıt: Konuşmalar `ETIKET_KARARLARI.md`'ye örnek olarak eklenir.
2. **Kılavuz dondurulur.** Commit SHA'sı ön kayda yazılır.
3. **Bağımsız tur, 150 kural.**
   - Kaynak: Test diliminden rastgele; tohum ve tabakalar Deniz'in istatistik planında.
   - Uyum: Her etiket için Cohen's κ ve yüzde uyum hesaplanır, %95 bootstrap aralığıyla (dosya düzeyinde kümelenmiş). `aile` keşif amaçlı.
   - Sonrası: Anlaşmazlıklar konuşularak çözülür ve kaydedilir. Ortak etiketler RQ1'in referansı olur.
4. **Ön filtrenin kaçırdıkları.**
   - Kaynak: Geliştirme diliminden rastgele 100 dosya.
   - Uygulama: Dosyalar baştan sona okunur ve her güvenlik kuralı kaydedilir. Ardından derleyicinin ayıklayıcısıyla karşılaştırılır; ölçüt Yan'ınki gibi, aynı dosyada çakışan satırlar ve en az %35 token Jaccard.
   - Sonuç: Yan'ın %66,3'üyle karşılaştırılır.
5. **Derleme.** Ortak etiketli kurallar derleyiciden geçer. Ölçülen şey, `derlenebilir ≠ hayır` dediğimiz kuralların kaçının gerçekten doğrulanmış bir kontrole dönüştüğü.

## 9. Test dilimi ne zaman okunur
`VERI_PLANI.md` §3, 150 kuralın test diliminden seçilmesini ve etiketlemenin Aralık–Ocak'ta yapılmasını söylüyor. Ama derleyici RQ1 için G2'de (17 Ocak) donuyor ve derleyiciyi geliştiren Ege de etiketleyicilerden biri. G2'den önce test diliminin kurallarını okumak, test dilimini geliştirmede kullanmakla aynı şey.

**Öneri:**
- Deneme turu, 100 dosyalık okuma ve kılavuz şimdi, geliştirme diliminde yapılsın.
- 150 kuralın bağımsız etiketlenmesi G2'den sonra, 18–27 Ocak arasında yapılsın.

Takvim sıkışıyor ama mümkün. 150 kural iki kişi için birer gün, konuşma yarım gün; bu bir öngörü.

**Karar:** Ege 15 Aralık'ta öneriyi kabul etti; Deniz'in onayı bekleniyor (#58).

**Deneme turu çekildi:** `data/corpus/labels/trial-20/`, tohum 20261215.
- 12 cümle dar güvenlik kelimeleriyle (`corpus.labels.STRONG`) seçildi.
- 5 cümle ön filtreden geçen öteki cümlelerden.
- 3 cümle ön filtreden geçmeyenlerden.

Fazla örneklemenin nedeni: ön filtre geliştirme diliminin %38'ini geçiriyor ve bunların çoğu kural değil. Düz rastgele 20 cümle, tür ve aile etiketlerini sınamaya yetmezdi.
