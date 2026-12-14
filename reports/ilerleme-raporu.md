# İlerleme raporları

`gnn-p2p-wildfire` ilerleme raporları, ekip ve danışman için. En yeni rapor en üstte.
Bölümler `scripts/add_progress_report.py` ile eklenir; bu dosyayı elle düzenlemeyin.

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
