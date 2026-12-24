# İlerleme raporları

`gnn-p2p-wildfire` ilerleme raporları, ekip ve danışman için. En yeni rapor en üstte.
Bölümler `scripts/add_progress_report.py` ile eklenir; bu dosyayı elle düzenlemeyin.

<!-- progress-report date=2026-12-24 base_sha=e1026c5 -->
## İlerleme raporu — 2026-12-24

*Denetim progress-auditor ajanı olmadan, doğrudan git, GitHub ve testlerle yapıldı.*

**Dönem:** 2026-12-15 → 2026-12-24 (9 gün)
**Kod sürümü:** `main` @ `e1026c5` · **Hafta:** takvim tarihleri girilmedi (`docs/milestones.yaml`'da `start: null`)
**Testler:** 308 geçti, 0 başarısız (`pytest`, `main` @ `e1026c5`)

### Özet
- Ağ tarafı ilerledi. Ferit'in `simulation/omnet` dalında Faz 1 (4 düğümlü LoRa mesh testi) ve Faz 2 (239 düğümlü Marmaris topolojisi, girdi adaptörü) tamamlandı. Faz 2'nin canlı testinde 239 düğümün hepsine ulaşıldı. Ağ simülasyonu artık bizim `nodes` ve `fire_trace` tablolarımızı okuyor. Dal henüz `main`'de değil.
- Ağ tarafının bulduğu bir hata yangın tarafında düzeltildi. Rastgele kayıp senaryosunda sink `node[0]` 43.058 s'de ölüyordu; yangın senaryosunda ise hayatta kalıyor. Bu, RQ1 karşılaştırmasını rastgele kayıp aleyhine bozacaktı. Düzeltildi (PR #21); veri seti yeniden üretilip 2026-12-21'de tekrar gönderildi.
- Proje takvimi `docs/milestones.yaml` `main`'e girdi (PR #22). Tarihler ve sorumlular boş.
- Yangın tarafı durduruldu: yol haritasında 14 madde tamam, açık madde yok (PR #23).
- İki şema kararı için öneri notu yazıldı (PR #24). Notun ölçümü iki yeni riski ortaya çıkardı: tek rastgele kura yeterli değil ve bu dağıtımda ağ neredeyse hiç bölünmüyor (aşağıda).

### Bu dönemde tamamlananlar
**Yangın modeli ve veri**
- Rastgele senaryoda sink artık yangın senaryosundaki kaderini koruyor; ölecek düğümler sensörler arasından seçiliyor. Ölen düğüm sayısı ve ölüm zamanları değişmedi. `random_rows(..., keep=...)`, `sinks()` ve 4 yeni test eklendi (PR #21, `4c188d9`).
- Teslim veri seti `data_fire_v0_hourly_refmask_warp/` temiz `4c188d9`'dan yeniden üretildi. `nodes` ve `fire` satırları değişmedi; `random` satırlarında 239 düğümün 181'i farklı. `TESLIM.md` güncellendi ve veri seti ağ sorumlusuna gönderildi. Eski sürüm yerelde yedekli.
- Yol haritası güncellendi: 10. satıra ikinci gönderim yazıldı, 12. satır (kalibrasyon) "ilk geçişten sonra durduruldu" olarak kapatıldı (PR #23).
- Öneri notu `docs/proposal-t-fail-and-random-matching.md` eklendi (PR #24).

**Ağ modeli (`simulation/omnet`, `main` dışında)**
- 12-17: FLoRa tabanlı düğüm mimarisi; `main` bu dala alındı (PR #20).
- 12-19: Faz 1. Özel MAC, radyo ve 3B yol kaybı modeliyle 4 düğümlü mesh testi.
- 12-21: Faz 2. 239 düğümlü Marmaris topolojisi ve `prepare_scenario.py` girdi adaptörü. Canlı testte 300 s'lik simülasyon 1 s'nin altında sürdü; 239/239 düğüme ulaşıldı. Sink'e ulaşan dalga: gölgelemesiz 5/5, σ = 4 dB gölgelemeyle 4/5.
- 12-23: Qtenv görselleştirmesi ve topoloji aracı. `prepare_scenario.py` artık dalda.

**ML (`ml/toy-data-week1-7`, `main` dışında)**
- 12-19: 1–7. haftaların oyuncak veri deneyleri, taban modeller (persistence, GBM), GNN varyantları ve `ml/README.md`. Dalın kendi README'sine göre `ml/` için test yok, 7. hafta deneyleri kısmen çalıştırıldı ve gerçek yangın verisi henüz bağlanmadı.

**Altyapı**
- Takvim dosyası `docs/milestones.yaml` (PR #22): 12 kilometre taşı; M1, M2, M3 ve M9 tamam.
- Birleştirilmiş eski dallar yerelde ve GitHub'da silindi.

### Bileşen durumu
| Bileşen | Sorumlu rol | Durum | Kanıt |
|---|---|---|---|
| Yangın modeli (Marmaris yeniden oluşturma) | yangın | tamam, durduruldu | etiket `v0.1-calibrated`; yol haritası 14/14 |
| Teslim veri seti | yangın | yeniden gönderildi (2026-12-21) | `4c188d9` sonrası üretim; gönderim git'te doğrulanamaz, kullanıcı teyidi |
| Tahmin becerisi (hold-out) | yangın | olumsuz sonuç | `docs/fire-model-milas-holdout.md` |
| Ağ modeli (OMNeT++) | ağ | Faz 2 tamam, dalda | `origin/simulation/omnet` @ `bff987f` (2026-12-23); `main`'de değil |
| ML ve veri hattı | ML | oyuncak veriyle deneyler, dalda | `origin/ml/toy-data-week1-7` @ `4c8cdbc` (2026-12-19); test yok |
| Şema kararları | ekip | öneri hazır, karar bekliyor | `docs/proposal-t-fail-and-random-matching.md`; 5 `TODO(decision)` |
| Takvim | ekip | dosya `main`'de, tarihler boş | `docs/milestones.yaml` |

### Yol haritası
`docs/fire-model-roadmap.md`: 14 tamam · 0 devam · 0 bloke · 0 açık karar · 0 başlamadı.

Bu dönemde durumu değişen maddeler:
- 12: devam → tamam (ilk geçişten sonra durduruldu; Milas hold-out başarısız olduğu için)

Kilometre taşları (`docs/milestones.yaml`): 4 tamam (M1, M2, M3, M9) · 1 devam (M5) · 7 başlamadı. Takvim kayması ölçülemiyor, çünkü tarih yok.

### Riskler ve açık kararlar
| Konu | Etkisi | Gereken |
|---|---|---|
| Tek rastgele kura | 30 kurada, 168. saatte sink'e ulaşan sensör payı 0,915–1,000 arasında değişiyor; teslim edilen seed 0 en iyilerden. RQ1 sonucu kuranın şansına bağlı olabilir | `failure_rep` alanıyla birden fazla kura (şema 0.2); öneri notunun 3. bölümü |
| Ağ bu dağıtımda neredeyse hiç bölünmüyor | 1 km ızgara, 3,7 km menzil, ortalama 31 komşu: yangın 168 saat boyunca hiçbir hayatta kalan sensörü sink'ten koparmıyor. Kopma etiketleri çok seyrek, GNN için az olay | Dağıtım aralığı, TX gücü ve SF kararı; birden fazla dağıtım. Kopma tanımı ve H ile birlikte |
| Ağ tarafı yeni veriyi kullanıyor mu, belli değil | Faz 3 eski veriyle başlarsa rastgele senaryoda sink yine ölür | Ferit'in yeni klasörle `prepare_scenario.py`'yi çalıştırıp `any_sink_fails: false` görmesi; belgenin 6. bölümünün güncellenmesi |
| Ağ ve ML dalları `main` dışında | `validate_dataset.py` uçtan uca çalışamıyor; entegrasyon sorunları geç çıkar | Faz 2 için PR; ML tarafının gerçek Marmaris verisine bağlanması ve test eklemesi |
| Şemada 5 açık `TODO(decision)` | Telemetri ve etiketler sabitlenemiyor | Ekip toplantısı; `t_fail_s` ve eşleştirme için öneri hazır |
| Takvim tarihleri boş | Kayma ölçülemiyor, ara rapor (M7) planlanamıyor | `start`, `due` ve `owner` alanlarının doldurulması |
| Model tahmin yapamıyor (önceki rapordan) | Yangın senaryoları yalnızca yeniden oluşturma | Raporlarda "yeniden oluşturma modeli" olarak sunmak |

### Sonraki dönem
1. **Ekip toplantısı: şema kararları, dağıtım yoğunluğu, takvim.** · ekip · Öneri notu üzerinden `t_fail_s` ve eşleştirme kararı; dağıtım aralığı ve menzil; `milestones.yaml` tarihleri. Bitti sayılması için: kararlar şemaya ve takvime yazılmış olacak.
2. **Ağ tarafının yeni veriyle çalıştığının teyidi.** · ağ · `any_sink_fails: false`.
3. **Faz 2'nin PR ile `main`'e alınması.** · ağ · `simulation/` `main`'de olacak.
4. **ML'in gerçek Marmaris verisine bağlanması.** · ML · `ml/` testleriyle birlikte `main`'de olacak.
5. **Kararlardan sonra yangın tarafı:** birden fazla rastgele kura (`failure_rep`) ve gerekirse yeni dağıtımlarla veri setinin yeniden üretilmesi. · yangın · şema 0.2'ye uygun teslim.

<!-- progress-report date=2026-12-15 base_sha=c69288a -->
## İlerleme raporu — 2026-12-15

*Denetim progress-auditor ajanı olmadan, doğrudan git ve testlerle yapıldı.*

**Dönem:** 2026-12-14 → 2026-12-15 (1 gün)
**Kod sürümü:** `main` @ `c69288a` · **Hafta:** takvim tarihleri girilmedi
**Testler:** 304 geçti, 0 başarısız (`pytest`, `main` @ `c69288a`)

### Özet
- Milas 2021 hold-out testi tamamlandı. **Marmaris kalibrasyonu Milas'a taşınmıyor.** Dondurulmuş model, ilk geçiş hücreleri çıkarılmış pencere MAE'sinde 16,8 saat hata veriyor. Bu, v0 temel modelinin 4,3 saatinden kötü ve plandaki 10,8 saat eşiğinin üstünde (PR #18).
- Model hızlı kalıyor, beklendiği gibi geç kalmıyor. Hata −16,5 saat; ilk 12 saatte VIIRS'in gördüğünün 4,6 katı alanı yakıyor. Ağaç örtüsü için SH5, Marmaris'e uydurulmuş bir seçim olarak kalıyor.
- Test sonuç görülmeden kuruldu: model ve metrikler dondurulmuştu (etiket `v0.1-calibrated`). t0 ve tutuşma noktası kuralı da Milas verisine bakılmadan yazıldı. Sonuçlar görüldükten sonra hiçbir ayar değişmedi.
- Teslim veri seti `data_fire_v0_hourly_refmask_warp/` ağ sorumlusuna gönderildi.
- Veri hattı artık her yangın için bir config dosyasıyla çalışıyor.

### Bu dönemde tamamlananlar
**Yangın modeli**
- Ayarlar donduruldu ve Milas ölçüt belgesi yazıldı, `docs/milas-holdout-plan.md`. Zaman esnetme inceleme düzeltmeleri de bu PR'da; etiket `v0.1-calibrated` (PR #15, `5beae8a`).
- Teslim veri seti temiz commit `5beae8a`'dan yeniden üretildi; `TESLIM.md` güncellendi ve veri seti gönderildi.
- Pencere MAE'si artık ilk geçiş (k = 0) hücreleri olmadan da hesaplanıyor. `evaluate_fire_model.py` her çalıştırma için pencere metriklerini yazıyor. Marmaris'te tüm hücrelerle 2,7 saat, ilk geçiş olmadan 2,9 saat (PR #16, `e82a262`).
- Milas hold-out çalışmaları ve sonuç notu `docs/fire-model-milas-holdout.md` (PR #18, `c69288a`).

**Veri ve altyapı**
- Config overlay sistemi `fire_model/config.py`. Tüm veri ve model betikleri `--config` alıyor; Marmaris varsayılan olarak kaldı ve çıktıları değişmedi (PR #16, `0fb2655`).
- Milas 2021 girdileri hazırlandı (PR #16):
  - EFFIS 51941;
  - kendi dNBR yanık alanımız, 15.199 ha (EFFIS ile IoU 0,856);
  - 14 VIIRS geçişi;
  - ERA5-Land;
  - SEVIRI'den t0 = 2021-07-31 12:55 UTC;
  - üç tutuşma noktası: ana nokta C, duyarlılık için A ve B.
- SEVIRI indirmesi artık her istekten önce 2 saniye bekliyor ve 403 ya da 429 gelince duruyor (`003c119`). Önceki engelin nedeni Cloudflare WARP'ın ortak çıkış IP'sinin CrowdSec kara listesinde olmasıydı.
- Belgelerdeki eski veri yolları düzeltildi (PR #17).
- İlerleme raporu 2026-12-14 güncellemesi (PR #14).

### Milas hold-out sonucu
Pencere, t0'dan sonraki 47 saat içinde biten ilk 4 VIIRS geçişi (k ≤ 3). Karar, ilk geçiş hücreleri çıkarılmış MAE ile veriliyor.

| Çalışma | MAE, ilk geçiş olmadan | Sapma |
|---|---|---|
| C, dondurulmuş model (ana) | 16,8 saat | −16,5 saat |
| A, dondurulmuş model | 16,7 saat | −16,5 saat |
| B, dondurulmuş model | 14,4 saat | −14,1 saat |
| v0 temel modeli (TU5, sabit rüzgâr) | 4,3 saat | −4,0 saat |
| Marmaris, dondurulmuş model | 2,9 saat | −2,4 saat |

Muhtemel nedenler:
- SH5 hızlı bir yakıt modeli.
- Model söndürmeyi içermiyor.
- Rüzgâr Milas'ta biraz daha güçlü: ilk 48 saatte ortalama 5,3 m/s, Marmaris'te 4,6 m/s. Bu fark tek başına açıklamıyor.

v0 temel modelinin daha iyi sonuç vermesi, TU5'in doğru yakıt olduğunu göstermiyor; aynı model Marmaris'te 22,4 saat hata vermişti.

### Bileşen durumu
| Bileşen | Sorumlu rol | Durum | Kanıt |
|---|---|---|---|
| Yangın modeli (Marmaris yeniden oluşturma) | yangın | tamam | PR #1–#15, etiket `v0.1-calibrated` |
| Teslim veri seti | yangın | gönderildi | `data_fire_v0_hourly_refmask_warp/`; gönderim git'te doğrulanamaz, kullanıcı teyidi |
| Tahmin becerisi (hold-out) | yangın | olumsuz sonuç | `docs/fire-model-milas-holdout.md` |
| Çam/maki ayrımı | atanmadı | plan var, sahibi yok | `docs/vegetation-split-plan.md` |
| Ağ modeli (OMNeT++) | ağ | dalda, main'e girmedi | `e803f18` (2026-12-12); `network_model/` yok |
| ML ve veri hattı | ML | başlamadı | `ml/` yok |
| Takvim | ekip | başlamadı | `docs/milestones.yaml` main'de yok |

### Yol haritası
`docs/fire-model-roadmap.md`: 13 tamam · 1 devam (12) · 0 bloke · 0 açık karar · 0 başlamadı (kontrol tablosu satırlarından sayıldı, bu raporun PR'ındaki güncellemeyle).

Bu dönemde durumu değişen maddeler:
- 10: devam → tamam (veri seti gönderildi)
- 14: başlamadı → tamam (hold-out yapıldı; sonuç olumsuz)

Belge ile kod uyuşmayan maddeler: yok. 10 ve 14. satırlar bu raporla birlikte güncellendi.

### Riskler ve açık kararlar
| Konu | Etkisi | Gereken |
|---|---|---|
| Model tahmin yapamıyor; kalibrasyon tek yangına uydurulmuş | Yangın senaryoları yalnızca gözlenen yangınların yeniden oluşturulması olarak kullanılabilir | Raporlarda modeli "yeniden oluşturma modeli" diye tanıtmak. Tahmin iddiası için yeni bir kalibrasyon ve üçüncü bir hold-out yangını |
| Ağ modeli `nodes` / `fire_trace` okumuyor, dal `main`'de değil | Ağ deneyleri başlayamıyor | Simülasyonun bu iki tabloyu okuması, dalın PR ile `main`'e alınması |
| `schemas/schemas.yaml`'da açık `TODO(decision)` kayıtları (7 satır) | Etiketler ve metrikler belirsiz | Şema PR'ı |
| Tek yangınlık eğitim verisi | GNN'nin ayrı test yangını yok | Ağ veya ML tarafı isteyince Milas yeniden oluşturma veri seti (ikinci `event_id`) |
| ML başlamadı, takvim yok | Gecikme ölçülemiyor | ML iskeleti, `docs/milestones.yaml` |

### Sonraki dönem
Yangın tarafı bu noktada duruyor. Veri seti teslim edildi, model donduruldu, hold-out sonucu yazıldı. Ana hattı tıkayan işler ağ, şema ve ML tarafında.

1. **Ağ simülasyonunun `nodes/D1.csv` ve `fire_trace.parquet` okuması, dalın PR ile `main`'e alınması.** · ağ · ağ kodu `main`'de olacak.
2. **Şema kararlarını kapatmak.** · ekip · `schemas/schemas.yaml`'da `TODO(decision)` kalmayacak.
3. **`docs/milestones.yaml` doldurulup commit edilmesi.** · ekip · dosya `main`'de, tarihler dolu olacak.
4. **ML iskeleti.** · ML · `ml/` `main`'de olacak.

**Ağ veya ML tarafı isterse:** Milas yeniden oluşturma veri seti (maskeli ve esnetilmiş), GNN için ikinci yangın. Kod ve girdiler hazır; tek komutla yaklaşık 10 dakikada üretilir.

**Sonraya bırakıldı:** Çam/maki ayrımıyla iki yangında yeniden kalibrasyon. Bu iş ağın yangına dayanıklılığını test etme hedefine katkı vermiyor. Ancak modelin tahmin becerisi iddia edilecekse gerekir; o durumda üçüncü bir hold-out yangını da gerekir.

<!-- progress-report date=2026-12-14 base_sha=3fdb75e -->
## İlerleme raporu — 2026-12-14

*Denetim progress-auditor ajanı olmadan, doğrudan git ve testlerle yapıldı. Aynı gün sabah yazılan raporun (`6248feb`) yerine geçer; günün sonunda merge edilen PR #11–#13'ü de kapsar.*

**Dönem:** 2026-12-09 → 2026-12-14 (5 gün)
**Kod sürümü:** `main` @ `3fdb75e` · **Hafta:** takvim tarihleri girilmedi
**Testler:** 290 geçti, 0 başarısız (`pytest`, `main` @ `3fdb75e`)

### Özet
- Yangın modelinin teslim ayarları kararlaştırıldı ve uygulandı: saatlik rüzgâr, referans yanık alan maskesi (60 m) ve varış zamanlarının VIIRS alan büyümesine göre esnetilmesi (PR #11, #13).
- Ağ modeline verilecek veri seti `data_fire_v0_hourly/` temiz commit `d293f00`'dan üretildi; teslim notu hazır. Henüz gönderilmedi. Veri çıktısı olduğu için git'te doğrulanamaz.
- Düğüm kayıpları artık tek güne sıkışmıyor: 120 kaybın 83'ü ilk 24 saatte, 37'si sonrasında (son kayıp 152,5. saatte).
- Ağ modeli `simulation/omnet` dalında, 2026-12-12'den beri değişmedi; ML başlamadı. Sonraki dönemin ana işi veri teslimi ve şema kararları.

### Bu dönemde tamamlananlar
**Yangın modeli**
- Ağaç örtüsü yakıtı SH5 (geçici) ve çam/maki ayrımı planı (PR #8, `df33b8d`, `d30b28c`)
- Referans alan maskesi (`end_rule: reference_mask`, 60 m), saatlik rüzgâr, rüzgâr düzeltme katsayısı 0,5; düğüm yerleşimi hatası düzeltildi (PR #11, `95910f4`, `a4ba948`)
- Varış zamanlarını VIIRS alan büyümesine göre esnetme, `fire_model/timewarp.py` (PR #13, `d293f00`)
- Doğrulama notuna maske ve zaman esnetme bölümleri (PR #11, #13)

**Veri kaynakları**
- CERRA'nın 2021-07-28 – 08-05 yangın penceresini CDS'te kapsadığı doğrulandı (PR #12, `bdd0bfc`)

**Ortak altyapı**
- İlerleme raporu aracı `scripts/add_progress_report.py` ve ilk rapor (PR #9, `9f17131`); sabahki rapor (PR #10)

### Bileşen durumu
| Bileşen | Sorumlu rol | Durum | Kanıt |
|---|---|---|---|
| Yangın modeli ve veri | yangın | devam ediyor | PR #1–#13, 290 test |
| Teslim veri seti | yangın | hazır, gönderilmedi | `data_fire_v0_hourly/`; git'te doğrulanamaz (veri çıktısı) |
| Çam/maki ayrımı | atanmadı | plan var, sahibi yok | `docs/vegetation-split-plan.md` |
| Ağ modeli (OMNeT++) | ağ | dalda, main'e girmedi | `e803f18` (2026-12-12); `network_model/` yok |
| ML ve veri hattı | ML | başlamadı | `ml/` yok |
| Takvim | ekip | başlamadı | `docs/milestones.yaml` main'de yok |

### Yol haritası
`docs/fire-model-roadmap.md`: 11 tamam · 2 devam (10, 12) · 0 bloke · 0 açık karar · 1 başlamadı (14) (kontrol tablosu satırlarından sayıldı).
Bu dönemde durumu değişen maddeler: 10: bloke → devam (veri üretildi, gönderilmedi); 13: açık → tamam (yakıt SH5, bitiş kuralı maske, saatlik rüzgâr).
Belge ile kod uyuşmayan maddeler: yok.

### Teslim veri setinin özellikleri
| | Değer |
|---|---|
| Düğüm | 239 (1 km ızgara), 120'si yangınla ölüyor |
| Ölüm zamanı | 0,04–152,5 saat, medyan 11,9 saat |
| VIIRS'e göre ortalama varış sapması | −0,5 saat (esnetme öncesi −13,2 saat) |
| VIIRS aralığı dışındaki hücreler | %52 (%31 erken, %21 geç) |

Esnetme saati düzeltir, yayılma sırasını değil. Varış hatası artık doğrulama değil, çünkü büyüme eğrisi aynı VIIRS verisinden geliyor.

### Riskler ve açık kararlar
| Konu | Etkisi | Gereken |
|---|---|---|
| Veri seti gönderilmedi; ağ modeli `nodes` / `fire_trace` okumuyor | Ağ deneyleri başlayamıyor | Veriyi göndermek; simülasyonun bu iki tabloyu okuması |
| `schemas/schemas.yaml`'da 6 açık `TODO(decision)`: CRS onayı, `t_fail_s`, eşleştirilmiş rastgele kayıp yöntemi, telemetri aralığı, `H`, kopma tanımı | Etiket ve metrikler belirsiz | Şema PR'ı |
| Yayılma sırası hataları (%52 hücre VIIRS aralığı dışında) | Bölgesel kayıp sırası gerçekten farklı | Gerekirse hücre bazlı VIIRS sınırlaması |
| Ağ kodu `simulation/` altında, README `network_model/` diyor | Depo düzeni tutarsızlaşabilir | Dizin adında anlaşmak |
| ML başlamadı, takvim yok | Gecikme ölçülemiyor | ML iskeleti, `docs/milestones.yaml` |
| Tahmin becerisi ölçülmedi | Modelin tek yangına uydurulmuş olması | Milas 2021 hold-out (maskesiz, esnetmesiz) |

### Sonraki dönem
1. Veri setini ağ sorumlusuna göndermek · yangın · roadmap satır 10 "tamam"
2. OMNeT++ simülasyonunun `nodes/D1.csv` ve `fire_trace.parquet` okuması, dalın PR ile `main`'e alınması · ağ · ağ kodu `main`'de
3. Şema kararlarını kapatmak · ekip · `schemas/schemas.yaml`'da `TODO(decision)` yok
4. `docs/milestones.yaml` doldurulup commit edilmesi · ekip · dosya `main`'de, tarihler dolu
5. ML iskeleti · ML · `ml/` `main`'de
6. Milas 2021 hold-out · yangın · roadmap satır 14 "devam ediyor"

<!-- progress-report date=2026-12-09 base_sha=d4cda31 -->
## İlerleme raporu — 2026-12-09

**Dönem:** başlangıçtan bugüne (ilk rapor; ilk commit 2026-10-19)
**Kod sürümü:** `main` @ `d4cda31` · **Hafta:** takvim tarihleri girilmedi
**Testler:** 255 geçti, 0 başarısız (`pytest`, `feat/tree-cover-sh5` dalında koştu; dalın farkı yalnızca yakıt CSV'si ve belgeler)

### Özet
- Yangın modeli çekirdeği, kalibrasyon sweep'i ve ilerleme aracı `main`'de (PR #1–#7).
- Ağ modeli ve ML başlamadı: `network_model/` ve `ml/` yok.
- Ağaç örtüsü için SH5 yakıtı kararı dalda, `main`'e girmedi (`df33b8d`). Spread bitiş kuralı ve weather mode açık; veri teslimi (satır 10) bunlara bağlı.
- `docs/milestones.yaml` yok: takvim tarihleri girilmedi. README'de üç rolün de sahibi "TBD".

### Bu dönemde tamamlananlar
**Yangın modeli**
- Yangın modeli çekirdeği (PR #1, `3459e06`)
- Rothermel test toleransları düzeltildi (PR #4, `d0a6da2`)
- Kalibrasyon betiği ve testleri (PR #5, `5ef864e`)
- CRS ve kalibrasyon kaynak notları (PR #6, `7da7a2f`)
- Kalibrasyon sweep'i `7da7a2f` temiz commit'inden aynen yeniden üretildi (PR #7, `29578fc`). En iyi MAE 2,6 saat; bu değer veri çıktısı olduğundan git'te doğrulanamaz.
**Ortak altyapı**
- `scripts/progress_snapshot.py` (PR #3, `88f40fd`); durum belgesi güncellemesi (PR #2, `23e7eef`)

### Bileşen durumu
| Bileşen | Sorumlu rol | Durum | Kanıt |
|---|---|---|---|
| Yangın modeli ve veri | yangın | devam ediyor | PR #1–#7, 255 test |
| Ağ modeli (OMNeT++) | ağ | başlamadı | `network_model/` yok |
| ML ve veri hattı | ML | başlamadı | `ml/` yok; yalnızca `scripts/validate_dataset.py` |
| Ağaç örtüsü SH5 | yangın | dalda, main'e girmedi | `df33b8d` |
| Çam/maki ayrımı | atanmadı | plan yok (öneri belgesi) | `d30b28c`, "Owner: to be assigned" |
| Dashboard | — | plan yok | `dashboard/` yok |

### Yol haritası
`docs/fire-model-roadmap.md` (14 satır): 10 tamam · 1 devam (12) · 1 bloke (10) · 1 belirsiz (13) · 1 başlamadı (14). Satır 13 yalnızca dalda "SH5 kararlaştırıldı" diyor. İlk rapor olduğundan durum değişikliği karşılaştırması yok. Satır 10 çıktısı `data/` altında, git'te doğrulanamaz (veri çıktısı).

### Riskler ve açık kararlar
| Konu | Etkisi | Gereken |
|---|---|---|
| Spread bitiş kuralı, weather mode | Satır 10 ve 14 bloke | Karar |
| Ağ ve ML başlamadı | Entegrasyon geç kalabilir | İskelet ve ADR-001 |
| Takvim yok | Gecikme ölçülemiyor | `docs/milestones.yaml` |
| Son 30 günde 52 commit, tek yazar | Ağ ve ML sahipleri görünmüyor | README rol tablosunu doldurmak |
| Disconnection tanımı, `H`, `t_fail_s`, telemetri aralığı, CRS onayı | Etiket ve metrikler | `TODO(decision)` kapatmak |
| Çam/maki ayrımı sahibi | Milas 2021 hold-out anlamı | Sahip atamak |

### Sonraki dönem
1. `feat/tree-cover-sh5` için PR açıp `main`'e almak · ekip · `df33b8d` `main`'de
2. Bitiş kuralı ve weather mode kararı · yangın · roadmap satır 10 ve 13 durumu değişir
3. `docs/milestones.yaml` yazmak · ekip · dosya `main`'de, tarihler dolu
4. Ağ ve ML iskeleti, ADR-001 · ağ, ML · dizinler `main`'de
5. Şema kararlarını kapatmak · ekip · `schemas/schemas.yaml`'da `TODO(decision)` yok
6. Çam/maki planına sahip atamak · yangın · belgede "Owner" dolu
