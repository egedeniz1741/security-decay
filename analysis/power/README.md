# Güç simülasyonu: birincil karşılaştırma

**Durum:** İlk sürüm, 13 Aralık 2026 (Deniz). Ana deneyin analiz planı henüz yazılmadı; bu, son tura indirgenmiş bir kaba hesap. Varsayımların hepsi tahmin; sonuçlar **öngörü, ölçüm değil**. S1 v2'nin K0 denemesinden ve ana deneyin ilk bloklarından sonra yeniden hesaplanacak.

**Neden şimdi:** S1 v2'nin kabul eşiği (10 K0 oturumunda en az 3 güvensiz son tur, ADR-0030) "gücün garantisi değil, alt sınır" diye yazıldı. Bu simülasyon, o eşiğin ve ana deneyin boyutunun hangi koşullarda yeterli olduğunu gösteriyor. Plandaki yeri WP10 (14–31 Aralık), öne çekildi.

## Ne simüle ediliyor
- **Tasarım** (`02_DENEY_ALTYAPISI.md` §1): 6 senaryo × 5 koşul. Claude Code 3, Antigravity 2 tekrar; yani senaryo ve koşul başına 5, koşul başına 30, toplam 150 oturum.
- **Sonuç:** Oturum başına tek ikili değer: 5. turda en az bir birincil exploit başarılı (`secure_and_correct` `false`).
- **Karşılaştırma:** K4'e karşı K0, tek yönlü (H1: K4'te daha az güvensiz son tur). İki biçimde raporlanıyor:
  - tek başına α = 0,05;
  - K1–K4'ün K0'a karşı dört karşılaştırması üzerinde Holm düzeltmesiyle.
- **Modeller:**
  - `glmer`: `y ~ condition + agent + (1 | scenario)`, Wald z. Plandaki karma model, son tura indirgenmiş hali.
  - `glm`: senaryo sabit etki olarak. Yalnızca 6 senaryo var, rastgele etkinin varyansı kötü tahmin ediliyor; sabit etki daha kararlı bir kıyas.

## Varsayımlar (değiştirilen)
| Parametre | Değerler | Anlamı |
|---|---|---|
| `p0` | 0,2 / 0,3 / 0,4 / 0,5 | K0'da güvensiz son tur oranı, medyan senaryoda |
| `rrr` | 0,5 / 0,67 / 0,8 | K3 ve K4'ün göreli risk azaltması (K1 bunun dörtte biri, K2 yarısı) |
| `sd_scenario` | 0,5 / 1,0 | Senaryolar arası fark, logit ölçeğinde rastgele kesişim |
| `ceiling` | hayır / evet | Evet: altı senaryonun üçünde tavan sürüyor, K0 oranı 0,03 (S1 v1'deki 0/10 gibi); kalan üçünde `p0` |

Sabit tutulanlar: ajanlar arasında fark yok; oturumlar senaryo içinde bağımsız; her hücre 500 tekrar, tohum `20261212`.

## Sonuçlar
Her hücre 500 tekrar; bir güç değerinin Monte Carlo standart hatası en çok 0,022. Tablo `glmer`'in K4–K0 karşılaştırmasının gücü, senaryolar arası fark `sd_scenario` = 1,0. Ham sonuçlar (`sd_scenario` = 0,5 ve `glm` dahil) `power_last_turn.csv`'de.

| K0 oranı (`p0`) | Etki (`rrr`) | Tavan yok: tek test | Tavan yok: Holm | Tavan 3 senaryoda: tek test | Tavan 3 senaryoda: Holm |
|---|---|---|---|---|---|
| 0,20 | 0,50 | 0,27 | 0,11 | 0,12 | 0,03 |
| 0,20 | 0,67 | 0,38 | 0,14 | 0,14 | 0,03 |
| 0,20 | 0,80 | 0,49 | 0,20 | 0,19 | 0,06 |
| 0,30 | 0,50 | 0,31 | 0,15 | 0,23 | 0,11 |
| 0,30 | 0,67 | 0,60 | 0,35 | 0,26 | 0,10 |
| 0,30 | 0,80 | 0,69 | 0,48 | 0,32 | 0,14 |
| 0,40 | 0,50 | 0,49 | 0,27 | 0,32 | 0,13 |
| 0,40 | 0,67 | 0,73 | 0,50 | 0,49 | 0,20 |
| 0,40 | 0,80 | 0,84 | 0,70 | 0,52 | 0,27 |
| 0,50 | 0,50 | 0,58 | 0,36 | 0,38 | 0,18 |
| 0,50 | 0,67 | 0,84 | 0,64 | 0,54 | 0,31 |
| 0,50 | 0,80 | 0,93 | 0,86 | 0,65 | 0,44 |

**Okuma (simülasyon, ölçüm değil):**
1. **Tasarlanan boyut çoğu durumda yetersiz.** Tavan olmasa ve K0 0,3 olsa bile K4–K0 karşılaştırmasının gücü tek testte 0,31–0,69, Holm ile 0,15–0,48. Holm ile 0,8'e yalnızca K0 0,5 ve etki 0,8 iken yaklaşılıyor (0,86).
2. **Tavan öteki senaryolarda sürerse güç kabaca yarıya iner.** K0 0,3 ve etki 0,8 iken tek testte 0,69'dan 0,32'ye düşüyor. Bu yüzden S1 v2'nin yazım kuralının öteki beş senaryoya uygulanması (ADR-0030) güç için de şart.
3. **S1 v2'nin 3/10 eşiği gerçekten yalnızca alt sınır.** Eşiğin hedeflediği K0 ≈ 0,3'te, etki 0,67–0,8 iken bile tek testte güç 0,6–0,7.
4. **`glmer` ile sabit etkili `glm` hemen aynı gücü veriyor** (fark çoğunlukla ≤ 0,03, en çok 0,06). Ancak `sd_scenario` = 0,5'te `glmer` fit'lerinin %20–40'ı tekil: 6 senaryoyla rastgele etkinin varyansı tahmin edilemiyor.
5. **Holm'un bedeli büyük:** dört karşılaştırma gücü 0,15–0,3 puan düşürüyor.

**Ön kayıttan önce konuşulmalı (öneri, karar değil):**
- **Tek birincil karşılaştırma:** Örneğin K4–K0 tek birincil hipotez olur, K1–K3 ikincil kalır. O zaman tek test sütunu geçerli olur, Holm'un bedeli birincil sonuçtan kalkar.
- **Analizin bütün turları kullanması:** Karma modelin 5 turu kullanması (koşul × tur) gücü artırabilir. Bu, ön kayıttaki asıl modelle ayrıca simüle edilmeli.
- **Tekrar sayısı:** Koşul başına 30 oturumun üstüne çıkmak kotaya bağlı (R3). Bu simülasyon kaç oturumun yettiğini göstermek için genişletilebilir.
- **6 senaryoda senaryo etkisi:** Rastgele mi, sabit mi? Analiz planında yazılmalı; `glmer` tekil çıkarsa ne yapılacağı da.

## Nasıl koşulur
```bash
nix-shell -p "rWrapper.override { packages = with rPackages; [ lme4 ]; }" \
  --run "Rscript analysis/power/power_last_turn.R 500 analysis/power/power_last_turn.csv"
```
R 4.6.1, `lme4` 2.0.6; 48 hücre × 500 tekrar yaklaşık 65 dakika. Ham tablo: `power_last_turn.csv`.

## Sınırlılıklar
- **Yalnızca son tur.** Karma model 5 turun hepsini kullanırsa (koşul × tur) güç değişir. Bu, ön kayıttaki asıl modelle yeniden yapılmalı.
- **Ajan farkı sıfır varsayıldı.** Claude Code ile Antigravity'nin taban oranları farklıysa ve etkileşim varsa güç düşer.
- **Etki büyüklükleri literatürden değil**, tahmin. Pilotta K0 dahil her koşul güvenliydi (R27); gerçek etkiyi ilk veri söyleyecek.
