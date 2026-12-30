# Öneri: `t_fail_s` ve rastgele kayıp eşleştirmesi

- Yazan: yangın tarafı · Tarih: 2026-12-24 · Karar: ekip
- İlgili açık kararlar: `schemas/schemas.yaml`, `fire_trace.t_fail_s` ve `fire_trace` notu (`TODO(decision)`)
- Veri: `data_fire_v0_hourly_refmask_warp/` @ `4c188d9` (Marmaris, D1, 239 düğüm)

## İstenen kararlar

1. **`t_fail_s` = yangının düğüme ulaştığı an** (pay yok). Pay parametresi (`fail_margin_s`) duyarlılık
   analizi için kalır.
2. **Ana rastgele kontrol bugünkü kural olarak kalır:** aynı sayıda düğüm, aynı ölüm zamanları, düğümler
   sensörler arasından rastgele, sink'in kaderi yangın senaryosundakiyle aynı.
3. **Tek rastgele kura yerine birden fazla kura (ör. 20).** Bunun için şema değişikliği gerekiyor (bölüm 3).
4. Mekânsal kümeli rastgele kontrol sonraya bırakılır; RQ1'de fark çıkarsa eklenir.
5. Dağıtım yoğunluğu ve menzil bu kararlarla birlikte yeniden konuşulur (bölüm 4).

## 1. `t_fail_s`: düğüm ne zaman ölür?

Bugün: `t_fail_s = max(0, t_arrival_s − fail_margin_s)`, `fail_margin_s = 0`.

| Seçenek | Kural | Artı | Eksi |
|---|---|---|---|
| A | Varış anı | Basit, parametresiz, doğrulanabilir | Isının cepheden önce etkisini yok sayar |
| B | Varış − sabit pay (ör. 10 dk) | Kodda var, tek parametre | Payın değeri için veri yok |
| C | Varış − c · L / R (alev boyu L, yayılma hızı R: cephe c·L mesafedeyken ölür) | Fiziksel olarak anlamlı | Hasar eşiği c için veri yok; R'nin dışa aktarılması gerekir |
| D | Düşük şiddetli yangında hayatta kalma (L < eşik) | Gerçekçi olabilir | Düğümün montaj yüksekliği ve kutusu belli değil; eşik uydurma olur |

**Öneri: A.**

- Modelin zaman hatası saatler mertebesinde. Marmaris'te VIIRS penceresinde ilk geçiş hücreleri hariç ortalama
  mutlak hata 2,9 saat, Milas'ta 16,8 saat. Dakika düzeyindeki bir pay bu hatanın çok altında kalır, sonucu
  değiştirmez ama bir parametre ekler.
- C ve D için düğüm hasar eşiği verimiz yok; seçilecek değer uydurma olur.
- Cephe gelmeden önceki etkiler (duman, ısı, sinyal zayıflaması) ağ tarafında modelleniyor: Faz 3'teki S1
  senaryosu ve `WildfirePathLoss` içindeki ek zayıflama. Böylece `t_fail_s` sadece ölüm anını, bozulma ise ağ
  modelini anlatır; ikisi aynı şeyi iki kez saymaz.
- Duyarlılık için `fail_margin_s` = 600 s ve 1800 s ile iki ek senaryo üretilebilir; bir komutla çalışır.

Kabul edilirse şemaya yazılacak cümle: *"`t_fail_s = max(0, t_arrival_s − fail_margin_s)`; v0'da
`fail_margin_s = 0`; değer `fire_run.json`'da kayıtlı."*

## 2. Rastgele kayıp nasıl eşleştirilir?

Bugün (PR #21'den sonra): aynı sayıda düğüm (120) ve aynı ölüm zamanları, düğümler sensörler arasından tekdüze
rastgele, sink yangın senaryosundaki kaderini koruyor.

| Seçenek | Kural | Neyi ölçer |
|---|---|---|
| E1 (bugünkü) | Aynı sayı + aynı zamanlar, düğümler rastgele | "Yangın, aynı miktarda rastgele kayıptan daha mı zararlı?" |
| E2 | Aynı sayı, zamanlar başka bir dağılımdan | Zaman farkı da karışır, karşılaştırma bulanıklaşır; önerilmez |
| E3 | Aynı sayı + aynı zamanlar, düğümler mekânsal kümeler hâlinde | Farkın kaynağını ayırır: kümelenme mi, yangının yönü ve sırası mı? |

**Öneri: E1 ana kontrol olarak kalsın.** Yangının öldürdüğü düğümler gerçekten daha kümeli: ölen düğümler
arasındaki ortalama mesafe yangında 6,4 km, rastgele kurada (seed 0) 9,0 km. E1'e göre bir fark bulunursa,
E3 üçüncü bir `failure_model` (ör. `random_clustered`) olarak eklenir ve farkın sadece kümelenmeden gelip
gelmediği test edilir. E3 bugün eklenirse iş yükü artar ve RQ1'in ilk cevabı gecikir.

## 3. Tek kura yetmiyor

Şemanın birincil anahtarı (`fire_id, deployment_id, failure_model, node_id`) her yangın ve dağıtım için tek bir
rastgele senaryoya izin veriyor. Ağ simülasyonundaki `seed` kanalı değiştirir, ama hangi düğümlerin öldüğünü
değiştirmez.

Ölçüm: sink'e hâlâ ulaşabilen hayatta kalan sensörlerin payı. Statik grafik, 3B mesafe ≤ 3.701 m (Ferit'in SF9
menzili); atlama sınırı ve görev döngüsü hesaba katılmadı.

| Saat | Yangın | Rastgele seed 0 | Rastgele, 30 kura ortalaması | Rastgele, en kötü kura | 1,000 veren kura |
|---|---|---|---|---|---|
| 24 | 1,000 | 1,000 | 1,000 | 0,987 | 29 / 30 |
| 48 | 1,000 | 1,000 | 0,998 | 0,951 | 28 / 30 |
| 168 | 1,000 | 1,000 | 0,992 | 0,915 | 25 / 30 |

Kuraların çoğunda ağ bölünmüyor. Teslim edilen seed 0 da bu çoğunluktan: tesadüfen iyi bir kura değil, tipik bir
kura. Ama 168. saatte 5 kurada bazı hayatta kalan sensörler sink'ten kopuyor, en kötü kurada %8,5'i. Tek bir kura bu
durumu gösterebilir de kaçırabilir de; başka bir seed seçilseydi aynı soruya farklı cevap çıkabilirdi. Sonuç kuranın
şansına bağlı olmamalı.

**Öneri:** `fire_trace` ve `scenario_manifest` tablolarına bir `failure_rep` alanı (int16; yangın satırlarında
0, rastgele satırlarda 0…N−1) eklensin ve birincil anahtara girsin. N = 20 ile başlanabilir. Bu bir şema sürümü
değişikliği (0.1 → 0.2); doğrulayıcı ve yangın tarafındaki dışa aktarma kodu buna göre güncellenir.

## 4. Yan bulgu: bu dağıtımda ağ neredeyse hiç bölünmüyor

1 km ızgara ve 3,7 km menzille her düğümün ortalama 31 komşusu var (Ferit'in raporu: 30,9). Yukarıdaki tabloda
yangın, 168 saat boyunca hiçbir hayatta kalan sensörü sink'ten koparmıyor. Bu dağıtımda yangın ile rastgele kayıp
arasındaki fark ağın bölünmesinden değil, sadece MAC yükü ve yönlendirmeden gelebilir. Kopma (disconnection)
etiketleri de çok seyrek olur ve GNN için öğrenilecek olay az kalır.

Teslim notunda açık soru olarak duran "1 km aralık LoRa menzili için uygun mu?" sorusu bu yüzden önemli.
Seçenekler: daha seyrek ızgara (ör. 2 km), daha düşük TX gücü ya da SF, birden fazla dağıtım (`D1`, `D2`, ...).
Kopma tanımı ve tahmin ufku H kararlarıyla birlikte konuşulmalı.

## Yöntem

Sayılar teslim edilen veri setinden, `fire_model.export.random_rows` (seed 0–29, `keep` = sink) ile üretildi.
Erişilebilirlik, sink'ten başlayan genişlik öncelikli arama ile hesaplandı. Yeniden üretmek için betik yangın
tarafında; gerekirse `scripts/` altına eklenir.
