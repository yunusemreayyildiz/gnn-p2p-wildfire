# İlerleme raporları

`gnn-p2p-wildfire` ilerleme raporları, ekip ve danışman için. En yeni rapor en üstte.
Bölümler `scripts/add_progress_report.py` ile eklenir; bu dosyayı elle düzenlemeyin.

<!-- progress-report date=2026-12-14 base_sha=6248feb -->
## İlerleme raporu — 2026-12-14

*Denetim progress-auditor ajanı olmadan, doğrudan git ve testlerle yapıldı.*

**Dönem:** 2026-12-09 → 2026-12-14 (5 gün)
**Kod sürümü:** `main` @ `6248feb` · **Hafta:** takvim tarihleri girilmedi
**Testler:** 272 geçti, 0 başarısız (`pytest`, `main` @ `6248feb`)

### Özet
- Ağaç örtüsü için SH5 yakıtı (geçici karar) ve çam/maki ayrımı planı `main`'e girdi (PR #8).
- İlerleme raporu aracı ve ilk rapor `main`'e girdi (PR #9).
- Ağ modelinde ilk kod var: `simulation/omnet` dalında OMNeT++ keşif simülasyonu (`e803f18`, 2026-12-12). Dalda, main'e girmedi.
- Veri teslimi hâlâ bitiş kuralı ve weather mode kararına bağlı. Sonraki dönemin ana işi bu karar.

### Bu dönemde tamamlananlar
**Yangın modeli**
- `fuel_lookup_worldcover.csv`'de ağaç örtüsü TU5 yerine SH5; kalibrasyonda en iyi sonucu veren seçim, geçici (PR #8, `df33b8d`)
- WorldCover ağaç örtüsünü çam ve makiye ayırma planı, `docs/vegetation-split-plan.md` (PR #8, `d30b28c`)

**Ortak altyapı**
- `scripts/add_progress_report.py` ve 17 testi; `reports/ilerleme-raporu.md` ve 2026-12-09 raporu (PR #9, `9f17131`)

**Ağ modeli** (dalda, main'e girmedi)
- FLoRa üzerinde OMNeT++ çok atlamalı keşif simülasyonu: 8 düğüm, konumlar `omnetpp.ini`'de elle verilmiş, sink, `DISCOVERY_BROADCAST` paketleriyle düğümleri keşfediyor (`simulation/omnet`, `e803f18`)

### Bileşen durumu
| Bileşen | Sorumlu rol | Durum | Kanıt |
|---|---|---|---|
| Yangın modeli ve veri | yangın | devam ediyor | PR #1–#8, 272 test |
| Ağaç örtüsü SH5 | yangın | main'de tamam (geçici karar) | PR #8 |
| Çam/maki ayrımı | atanmadı | plan var, sahibi yok | `docs/vegetation-split-plan.md` |
| Ağ modeli (OMNeT++) | ağ | dalda, main'e girmedi | `e803f18`; `network_model/` yok |
| ML ve veri hattı | ML | başlamadı | `ml/` yok |
| İlerleme raporu aracı | ortak | main'de tamam | PR #9 |
| Dashboard | — | plan yok | `dashboard/` yok |

### Yol haritası
`docs/fire-model-roadmap.md`: 10 tamam · 1 devam (12) · 1 bloke (10) · 1 açık karar (13) · 1 başlamadı (14) (kontrol tablosu satırlarından sayıldı).
Bu dönemde durumu değişen maddeler: 13: açık → yakıt kararlaştırıldı (SH5, geçici), bitiş kuralı açık. Satır 10 artık yalnızca bitiş kuralı ve weather mode'u bekliyor.
Belge ile kod uyuşmayan maddeler: yok. Satır 10'un veri çıktısı (`data/processed/`) git'te doğrulanamaz (veri çıktısı).

### Riskler ve açık kararlar
| Konu | Etkisi | Gereken |
|---|---|---|
| Spread bitiş kuralı, weather mode | Satır 10 (veri teslimi) bloke; ağ modeli gerçek veriyle çalışamıyor | Karar, ardından temiz commit'ten yeniden üretim |
| Ağ modeli `nodes` / `fire_trace` okumuyor | Yangın kaynaklı düğüm kaybı henüz simüle edilmiyor | Ağ modelinin `nodes` ve `fire_trace` girişini tanımlamak |
| Ağ kodu `simulation/` altında, README `network_model/` diyor | Depo düzeni tutarsızlaşabilir | Dizin adında anlaşmak, PR ile `main`'e almak |
| ML başlamadı | Entegrasyon geç kalabilir | ML iskeleti, ADR-001 |
| `schemas/schemas.yaml`'da 6 açık `TODO(decision)`: CRS onayı, `t_fail_s`, eşleştirilmiş rastgele kayıp yöntemi, telemetri aralığı, `H`, kopma tanımı | Etiket ve metrikler belirsiz | Kararları şema PR'ı ile kapatmak |
| Takvim yok | Gecikme ölçülemiyor | `docs/milestones.yaml` |
| Çam/maki ayrımının sahibi yok | Milas 2021 hold-out sonucunun anlamı | Sahip atamak |

### Sonraki dönem
1. Bitiş kuralı ve weather mode kararı · yangın · roadmap satır 13 "tamam", satır 10 "devam ediyor"
2. Marmaris verisini temiz commit'ten yeniden üretip teslim etmek · yangın · `data_fire_v0_<weather>/` üretildiği commit kaydıyla ağ sorumlusunda
3. OMNeT++ dalını PR ile `main`'e almak, dizin adında anlaşmak · ağ · ağ kodu `main`'de
4. Ağ modelinin `nodes` ve `fire_trace` okuması · ağ · simülasyon `nodes` tablosundaki konumları kullanıyor
5. Şema kararlarını kapatmak · ekip · `schemas/schemas.yaml`'da `TODO(decision)` yok
6. `docs/milestones.yaml` yazmak ve ML iskeleti · ekip, ML · dosya ve `ml/` `main`'de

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
