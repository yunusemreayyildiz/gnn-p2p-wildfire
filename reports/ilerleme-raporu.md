# İlerleme raporları

`gnn-p2p-wildfire` ilerleme raporları, ekip ve danışman için. En yeni rapor en üstte.
Bölümler `scripts/add_progress_report.py` ile eklenir; bu dosyayı elle düzenlemeyin.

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
