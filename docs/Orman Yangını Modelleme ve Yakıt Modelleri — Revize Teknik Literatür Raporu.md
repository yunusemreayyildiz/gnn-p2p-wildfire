# Orman Yangını Modelleme ve Yakıt Modelleri — Revize Teknik Literatür Raporu

Dec 5, 2026 · @yunus emre Ayyıldız

## Kapsam ve revizyon notu

Bu rapor, bitirme projesinin yangın modeli katmanı için fizik zincirini tanımlar: Sentinel-2 arazi örtüsü → Scott & Burgan yakıt modeli → Rothermel yüzey yayılma hızı → Van Wagner tepe yangını geçişi → 2B yayılım → Byram yangın hattı şiddeti. Kantitatif doğrulama vakası 2021 Milas-Karacahisar yangınıdır (Coşkuner & Bilgili, 2022).

Rapor, "Orman Yangını Modelleme ve Uzaktan Algılama Literatür İnceleme Raporu" ile "Scott ve Burgan 2005 Standart Yakıt Modelleri Teknik İnceleme Raporu"nun yerine geçer. Düzeltilen noktalar:

| Konu | Önceki raporlarda | Bu raporda |
| --- | --- | --- |
| Kızılçam ölü örtüsü | TL8 ve TL9 | Yalnızca TL8; TL9 geniş yapraklı döküntü modelidir |
| Muğla yakıt eşleştirmesi | Kaynaksız | S&B parametreleriyle gerekçeli; Türkiye'ye özgü modeller (Küçük vd., 2015) alternatif olarak eklendi |
| Dinamik kuruma | IoT bağıl nem ve sıcaklığına bağlı | Canlı otsu nem içeriğine bağlı; seçilen Muğla modellerinde etkisiz |
| Eliptik yayılım | Rback tanımsız | HB ve Rback formülleri eklendi |
| Tepe yangını | Van Wagner adı geçiyor, formül yok | I₀ formülü, girdileri ve tepe yangını yayılma hızı eklendi |
| VIIRS regresyonu | Tahmin denklemi olarak sunulmuş | Gözlem operatörü; yalnızca doğrulamada kullanılır |
| Birimler | Belirtilmemiş | Birim kuralları bölümü eklendi |

## Vaka: 2021 Milas-Karacahisar yangını

Milas yangını, faz bazlı yayılma hızı ve yangın hattı şiddeti serisi hakemli olarak yayımlanmış en yakın vakadır; projede kantitatif doğrulama verisi olarak kullanılır (Coşkuner & Bilgili, 2022).

Yangın Muğla Milas'ta 31 Temmuz – 11 Ağustos 2021 arasında sürdü ve elektrik nakil hattından çıkan kıvılcımla başladı. Hakim tür kızılçamdır (Pinus brutia Ten.). Etkilenen alan 12.764 ha orman, tarım ve otlakla birlikte 15.791,4 ha'dır. Yazarlar 1–8 Ağustos arasını 34 yangın fazına ayırmıştır.

| Değişken | Veri kaynağı | Yöntem |
| --- | --- | --- |
| Yayılma hızı r | VIIRS 375 m (Suomi-NPP, NOAA-20), 1.527 aktif yangın noktası | Sıcak noktaların zaman-mekân ilerlemesi (Ruecker vd., 2021) |
| Tüketilen ince yakıt w | Sentinel-2B 10 m, 23 Temmuz ve 15 Ağustos görüntüleri | Kontrollü sınıflandırma (örtü yangını %24,1, tepe yangını %74,9) + meşcere haritaları + TOVAG (2011) ölü örtü ve Baysal (2021) tepe yakıt modelleri |
| Alt yanma ısısı H | Sabit | 18.700 kJ/kg (Van Wagner, 1973) |

### Bulgular (34 faz)

| Değişken | Ortalama | Std. sapma | Min | Maks |
| --- | --- | --- | --- | --- |
| VIIRS sıcak nokta sayısı (adet) | 44,9 | 38,4 | 1,0 | 169,0 |
| Tepe yangını oranı (%) | 51,9 | 20,3 | 10,3 | 82,5 |
| Yayılma hızı (m/dk) | 4,9 | 5,4 | 0,1 | 23,5 |
| Tüketilen yakıt (kg/m²) | 5,9 | 0,8 | 3,9 | 7,6 |
| Yangın hattı şiddeti (kW/m) | 9.280,4 | 11.123,1 | 175,0 | 47.597,2 |

İkinci sütun kaynakta "standart hata" olarak etiketlenmiş olabilir; değerlerin büyüklüğü standart sapmaya işaret eder. Orijinal makaleden doğrulanmalıdır.

Seri Byram denklemiyle tutarlıdır: 18.700 × 5,9 × (4,9/60) ≈ 9.010 kW/m, tablo ortalamasına (9.280 kW/m) yakındır; çarpımların ortalaması ortalamaların çarpımına eşit olmadığı için küçük fark beklenir. İlk gündeki 23,5 m/dk ve 47.597 kW/m, w ≈ 6,5 kg/m² gerektirir ve gözlenen aralıktadır. Bu değerler ekstrem yangın sınıfına girer.

### VIIRS regresyonu

Tek bir uydu geçişindeki VIIRS sıcak nokta sayısı V, yangın hattı şiddetindeki değişimin %72'sini açıklar:

```latex
I_B = 2563{,}4 + 43{,}072\,V + 1{,}3694\,V^2 \qquad (R^2 = 0{,}72)
```

Bu denklem projede yayılma modeli olarak değil, gözlem operatörü olarak kullanılır: simülasyonun ürettiği I\_B, VIIRS geçiş anlarında bu tahminle karşılaştırılır. Sınırları:

- 34 fazlık tek bir yangından, tek bir yakıt tipinde ikinci derece fit edilmiştir.
- Sabit terim 2.563 kW/m olduğu için düşük şiddeti temsil edemez; gözlenen minimum 175 kW/m'dir.
- Sıcak nokta sayısı tarama açısına, geçiş saatine ve bulut/duman örtüsüne bağlıdır; başka yangına taşınırken yeniden kalibrasyon gerekir.

## Byram (1959) yangın hattı şiddeti

Byram şiddeti, yangın cephesinin birim uzunluğundan birim zamanda açığa çıkan enerjidir. Projede alev boyu, tepe yangını geçişi ve sensör düğümü hasarı bu değerden türetilir. Denklem yangını simüle etmez; yayılma hızı dışarıdan (ölçüm ya da Rothermel) gelir.

```latex
I_B = H \cdot w \cdot r \qquad [\mathrm{kW/m}]
```

- H (kJ/kg): alt yanma ısısı. Projede 18.700 kJ/kg kullanılır (Milas ile tutarlı). Scott & Burgan modellerinin varsayılanı 8.000 Btu/lb = 18.608 kJ/kg'dır; fark %0,5'tir.
- w (kg/m²): aktif alevli cephede tüketilen ince yakıt. Örtü yangınında ölü örtü; tepe yangınında çapı 0,6 cm'den küçük ibre ve ince dallar da dahildir.
- r (m/s): doğrusal yayılma hızı. m/dk cinsinden verilen değer 60'a bölünür.

Alev boyu Byram şiddetinden türetilir:

```latex
L_f = 0{,}0775 \cdot I_B^{0{,}46} \qquad [L_f\ \mathrm{m},\ I_B\ \mathrm{kW/m}]
```

Bu ilişki yüzey yangını içindir; tepe yangınında alev boyunu olduğundan küçük verir.

| Şiddet (kW/m) | Alev boyu (m, Byram) | Yangın karakteri | Operasyonel anlamı |
| --- | --- | --- | --- |
| ≤ 4.000 | ≤ 3,5 | Düşük–orta; örtü yangını hakim | Yer ekipleri ve araçlarla doğrudan müdahale mümkün; üst sınıra yaklaştıkça zorlaşır |
| 4.000–10.000 | 3,5–5,4 | Yüksek; alevler ağaç tepelerine sıçramaya başlar | Doğrudan yer müdahalesi tehlikeli |
| > 10.000 | > 5,4 | Ekstrem; kesintisiz tepe yangını, uzun mesafeli sıçrama, büyük konveksiyon sütunu | Cephe kontrol edilemez |

Açık soru: eşik aralıkları önceki raporda kaynaksızdır; projede kullanılmadan önce birincil bir kaynağa bağlanmalıdır.

## Rothermel (1972) yüzey yangını yayılma modeli

Rothermel modeli, yakıt, nem, rüzgar ve eğimden yüzey yangınının baş yönündeki yayılma hızını hesaplar. Projenin fizik motorudur ve yalnızca yüzey yangınını kapsar; tepe yangını ayrı bir modelle eklenir (sonraki bölüm).

```latex
R = \frac{I_R \, \xi \, (1 + \phi_w + \phi_s)}{\rho_b \, \varepsilon \, Q_{ig}}
```

Pay, yanan cepheden yanmamış yakıta aktarılan ısı akısıdır: I\_R reaksiyon yoğunluğu, ξ yayılan ısı akısı oranı, φ\_w rüzgar katsayısı, φ\_s eğim katsayısı. Payda, öndeki yakıtı tutuşma sıcaklığına çıkarmak için gereken ısıdır: ρ\_b yakıt yatağı hacim yoğunluğu, ε efektif ısınma sayısı, Q\_ig ön tutuşma ısısı.

Modelin girdileri yakıt modeli parametreleri (yük, σ, derinlik, Mx, h), ölü ve canlı yakıt nemleri, alev ortası rüzgar hızı ve yönü, eğim ve bakıdır. Orijinal denklemler imparatorluk birimlerindedir (ft/dk, Btu/lb, lb/ft²).

| Kriter | Byram (1959) | Rothermel (1972) |
| --- | --- | --- |
| Çıktı | Yangın hattı şiddeti I\_B (kW/m); enerji ve yıkıcılık ölçütü | Baş yönü yayılma hızı R (m/dk); simülasyonun fizik motoru |
| Yayılma hızı | Girdi (uydu ya da saha ölçümü) | Hesaplanan ana çıktı |
| Rüzgar ve eğim | Ölçülen r'nin içinde örtük | φ\_w ve φ\_s katsayıları olarak ayrı hesaplanır |
| Yakıt ve nem | Yalnızca tüketilen ince yakıt kütlesi w | Yüzey-hacim oranı σ, sıkılık oranı β, nem sönümlemesi η\_M, sönme nemi Mx |

Operasyonel sistemlerde (FARSITE, FlamMap, BehavePlus) sıra şöyledir: Rothermel R'yi hesaplar, Byram bu R ile I\_B'yi bulur, Van Wagner kriteri I\_B'yi kritik eşikle karşılaştırır. Bu sistemler Byram şiddetini tüketilen yakıt w yerine birim alan ısısından hesaplar: I\_B = H\_A · R, H\_A = I\_R · t\_r, kalma süresi t\_r = 384/σ (dk, σ ft⁻¹ cinsinden). Ayrıntılı türetim için Andrews (2018) temel başvuru kaynağıdır.

## Tepe yangını: Van Wagner (1977) geçişi ve tepe yayılma hızı

Milas'ta yanan alanın %74,9'u tepe yangını sınıfındadır. Yalnız yüzey modeli bu tür yangınlarda yayılma hızını sistematik olarak düşük tahmin eder; bu yüzden zincire bir tepe yangını katmanı eklenir.

### Geçiş kriteri

Yüzey yangınının şiddeti kritik değeri aştığında (I\_B ≥ I\_0) tepe yangını başlar:

```latex
I_0 = \left( 0{,}010 \cdot CBH \cdot (460 + 25{,}9 \cdot FMC) \right)^{1{,}5}
```

I\_0 kW/m, CBH tepe tabanı yüksekliği (m), FMC yaprak nemi (%) cinsindendir. Bazı uygulamalar 25,9 yerine 26 kullanır; FMC kesir (kg/kg) olarak girilirse katsayı 2.600 olur.

### Aktif ve pasif tepe yangını

Van Wagner'in kritik yayılma hızı R\* = 3,0 / CBD'dir (m/dk; CBD tepe yığın yoğunluğu, kg/m³). Tepe yayılma hızı R\*'ı aşarsa yangın aktif (kesintisiz) tepe yangınıdır, aşmazsa pasif (tek tek ağaçlarda) kalır.

### Tepe yayılma hızı

Cruz, Alexander ve Wakimoto (2005) modeli:

```latex
CROS_A = 11{,}02 \cdot U_{10}^{0{,}90} \cdot CBD^{0{,}19} \cdot e^{-17 \cdot EFFM}
```

```latex
CROS_P = CROS_A \cdot e^{-CROS_A / R^*}
```

CROS m/dk, U\_10 10 m yükseklikteki rüzgar hızı (km/sa), CBD kg/m³, EFFM ince ölü yakıt nemi (kesir) cinsindendir. Model iğne yapraklı meşcerelerde geliştirilmiştir; kızılçamda doğrulanmamıştır ve Milas serisiyle kontrol edilmelidir. Alternatif yöntem Scott ve Reinhardt'tır (2001), Rothermel'in (1991) tepe yangını ilişkilerine dayanır.

### Gerekli tepe yakıtı girdileri

| Parametre | Birim | Kızılçam için kaynak |
| --- | --- | --- |
| CBH (tepe tabanı yüksekliği) | m | Baysal (2021); Küçük, Bilgili ve Sağlam (2008) |
| CBD (tepe yığın yoğunluğu) | kg/m³ | Baysal (2021); Küçük, Bilgili ve Sağlam (2008) |
| Tepe yakıt yükü | kg/m² | Küçük, Bilgili ve Sağlam (2008); Baysal (2021) |
| FMC (yaprak nemi) | % | Saha verisi yok. Yaygın varsayılan %100 ile başlanır, duyarlılık analizi yapılır |

## 1B'den 2B'ye: eliptik yayılım, hücresel otomat ve graf

Rothermel yalnızca baş yönündeki hızı (R\_head) verir. 2B cephe için bu hız bir elipse açılır; elips ya poligon olarak (Richards) ya da grid ve graf üzerinde (CA, MTT) yayılır. Projenin seçimi graf tabanlı minimum yolculuk süresi yaklaşımıdır.

### Elips geometrisi

Rüzgar ve eğim vektörleri toplanarak maksimum yayılma yönü θ\_max ve efektif rüzgar hızı U\_ef bulunur. Uzunluk/genişlik oranı (Anderson, 1983):

```latex
LB = 0{,}936\, e^{0{,}2566\, U_{ef}} + 0{,}461\, e^{-0{,}1548\, U_{ef}} - 0{,}397
```

Bu katsayılarla U\_ef **m/s** cinsindendir. Mil/saat ile katsayılar 0,1147 ve −0,0692 olur (0,2566 / 0,1147 = 2,237, 1 m/s'nin mil/sa karşılığıdır). Behave uygulaması LB'yi 8 ile sınırlar; sınırsız formül U\_ef = 10 m/s'de LB ≈ 11,9 verir.

Arka ve yan yayılma hızları elipsin dışmerkezliğinden türetilir:

```latex
E = \frac{\sqrt{LB^2 - 1}}{LB}, \qquad R_{back} = R_{head} \cdot \frac{1 - E}{1 + E}, \qquad R_{flank} = \frac{R_{head} + R_{back}}{2 \cdot LB}
```

Baş/arka oranı HB = (1 + E)/(1 − E) = (LB + √(LB² − 1)) / (LB − √(LB² − 1))'dir. Yarı eksenler a = (R\_head + R\_back)/2, b = R\_flank, c = (R\_head − R\_back)/2'dir ve tutuşma noktası arka odaktadır. Bu tanımlarla e = c/a = E olur ve a² − c² = b² koşulu sağlanır; R\_back başka bir yoldan alınırsa elips tutarsızlaşır.

### Hücresel otomat

Yanan hücreden α açısındaki komşuya doğru hız, elipsin odaktan polar denklemiyle bulunur:

```latex
R(\gamma) = \frac{a\,(1 - e^2)}{1 - e \cos\gamma}, \qquad \gamma = \alpha - \theta_{max}, \qquad \Delta t_{ign} = \frac{d}{R(\gamma)}
```

γ = 0'da R\_head, γ = π'de R\_back elde edilir. d hücre merkezleri arası mesafedir: 8-komşulukta kenar komşular için hücre boyu, çapraz komşular için hücre boyu × √2; 16-komşulukta ek komşular için hücre boyu × √5. Heterojen arazide iki hücre arasındaki süre, yolun yarısı her hücrenin kendi hızıyla alınarak hesaplanır: Δt = (d/2)/R\_i(γ) + (d/2)/R\_j(γ).

### Graf ve minimum yolculuk süresi (MTT)

Hücreler düğüm, komşuluklar kenar, Δt\_ign kenar ağırlığı olursa her hücrenin tutuşma zamanı tutuşma noktasından en kısa yol süresidir (Dijkstra). FlamMap'in MTT yöntemi bu ilkeyle çalışır (Finney, 2002). Yöntem sabit hava varsayar; rüzgar değiştiğinde zaman pencereleriyle yeniden hesaplanır.

| Kriter | Eliptik vektör (Richards) | Hücresel otomat | Graf / MTT |
| --- | --- | --- | --- |
| Geometrik hassasiyet | Yüksek; sürekli sınır poligonu | Grid yönelim sapması, 8-komşulukta belirgin | Sapma komşuluk büyüdükçe azalır |
| Hesaplama | Cepheler birleştikçe poligon kesişimleri karmaşıklaşır | NumPy/PyTorch ile paralel | Dijkstra, O(E log V) |
| Zamanla değişen hava | Doğal | Doğal (zaman adımı başına) | Pencere bazlı yeniden hesap |
| Sensör ve GNN uyumu | Zor; poligon köşeleri sürekli değişir | Hücreler doğrudan düğüm olur | GNN ile aynı graf yapısı; kenar ağırlıkları hazır |

## Scott & Burgan (2005) standart yakıt modelleri

Scott ve Burgan (2005), Rothermel modeline doğrudan beslenen 40 yanıcı yakıt modeli ve 5 yanmayan sınıf tanımlar. Proje yakıt haritasını bu kodlarla parametreleştirir. Set, Albini (1976) ve Anderson'ın (1982) 13 modelinin yerini alır ve FARSITE, FlamMap, BehavePlus ile LANDFIRE'ın standart girdi kütüphanesidir.

| Kod | Kategori | Model sayısı | Yangını taşıyan bileşen ve davranış |
| --- | --- | --- | --- |
| NB | Yanmayan | 5 (NB1, NB2, NB3, NB8, NB9) | Kentsel alan, kar/buz, yanmaz tutulan tarım, açık su, çıplak zemin |
| GR | Ot | 9 | Kuru ya da kuruyan otsu bitki; rüzgara çok duyarlı, yüksek yayılma hızı |
| GS | Ot–çalı | 4 | Otsu tabaka hızı, çalı tabakası alev boyunu ve enerjiyi artırır |
| SH | Çalı / maki | 9 | Odunsu çalı ve altındaki döküntü; yüksek yükte şiddetli yüzey yangını |
| TU | Ağaç altı örtülü ağaçlık | 5 | Ot, çalı ve ölü örtü; tepe yangınına merdiven oluşturur |
| TL | Orman ölü örtüsü | 9 | İbre, yaprak ve ince dal döküntüsü; düşük hız, sürekli yanma |
| SB | Kesim artığı / devrik ağaç | 4 | Yoğun ölü yakıt yığını; yüksek yangın hattı şiddeti |

### Parametre yapısı

- Ölü yakıt yükleri zaman gecikmesi sınıflarına ayrılır: 1-saat (çap < 0,64 cm), 10-saat (0,64–2,54 cm), 100-saat (2,54–7,62 cm). Canlı yakıt otsu ve odunsu olarak iki sınıftır.
- Yüzey-hacim oranı σ, 1-saat ve canlı sınıflarda modele göre değişir. 10-saat için 109 ft⁻¹ (358 m⁻¹), 100-saat için 30 ft⁻¹ (98 m⁻¹) tüm modellerde sabittir.
- Yakıt yatağı derinliği δ ve ölü yakıt sönme nemi Mx modele özgüdür. Isı içeriği h tüm modellerde 8.000 Btu/lb'dir.
- Ot, ot–çalı ve çalı modellerinde kurak iklim varyantlarının Mx değeri çoğunlukla %15, nemli varyantlarınki %30–40'tır. TL ve SB modelleri iklime göre ayrılmaz; Mx %20–35 aralığındadır.

### Dinamik modeller

Canlı otsu yükü sıfırdan büyük olan modeller dinamiktir: bitki kurudukça canlı otsu yükün bir kısmı ölü otsu sınıfına aktarılır. Aktarılan yük canlı otsunun σ değerini korur ve 1-saat ölü yakıt nemiyle işlenir. Aktarım oranı canlı otsu nem içeriğine (M\_h, kesir) bağlıdır:

```latex
f_{\text{yeşil}} = \begin{cases} 0 & M_h \le 0{,}30 \\ M_h / 0{,}9 - 1/3 & 0{,}30 < M_h < 1{,}20 \\ 1 & M_h \ge 1{,}20 \end{cases} \qquad f_{\text{kuru}} = 1 - f_{\text{yeşil}}
```

Statik modellerde (canlı otsu yükü sıfır) bu mekanizma hiçbir şeyi değiştirmez.

## Muğla kızılçam–maki için yakıt modeli eşleştirmesi

Başlangıç eşleştirmesi dört statik S&B modelidir: kızılçam ölü örtüsü TL8, altı makili kızılçam TU5, sık maki SH5 ya da SH7. Bu eşleştirme bir hipotezdir; Milas serisiyle ve Türkiye'ye özgü yakıt modelleriyle karşılaştırılarak doğrulanır.

| Arazi sınıfı | S&B kodu | Gerekçe |
| --- | --- | --- |
| Altında yoğun maki olan kızılçam meşceresi | TU5 (165) | Kurak iklim, ağaç altı çalılı, çok yüksek yük |
| Saf sık maki | SH5 (145) veya SH7 (147) | Kurak iklim, yüksek ve çok yüksek yüklü çalı; 1,83 m yatak derinliği |
| Kapalı, sık ibre döküntülü kızılçam | TL8 (188) | Uzun iğne döküntüsü modeli; kızılçam uzun iğnelidir |
| Daha düşük yüklü iğne döküntüsü | TL3 (183) veya TL5 (185) | TL8 yükü fazla bulunursa duyarlılık alternatifi |
| Otlak ve tarım kenarı | GR2 (102) veya GS2 (122) | Dinamik modeller; kuruma yalnızca burada etkilidir |

TL9 (189) çok yüksek yüklü geniş yapraklı döküntü modelidir ve kızılçam için kullanılmaz.

### Seçilen modellerin SI parametreleri

| Kod | δ (m) | Mx (%) | 1-saat (kg/m²) | 10-saat (kg/m²) | 100-saat (kg/m²) | Canlı otsu (kg/m²) | Canlı odunsu (kg/m²) | Toplam (kg/m²) | σ 1-saat (m⁻¹) | Dinamik |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| GR2 | 0,30 | 15 | 0,022 | 0 | 0 | 0,224 | 0 | 0,25 | 6.562 | Evet |
| GS2 | 0,46 | 15 | 0,112 | 0,112 | 0 | 0,134 | 0,224 | 0,58 | 6.562 | Evet |
| SH5 | 1,83 | 15 | 0,807 | 0,471 | 0 | 0 | 0,650 | 1,93 | 2.461 | Hayır |
| SH7 | 1,83 | 15 | 0,785 | 1,188 | 0,493 | 0 | 0,762 | 3,23 | 2.461 | Hayır |
| TU5 | 0,30 | 25 | 0,897 | 0,897 | 0,672 | 0 | 0,672 | 3,14 | 4.921 | Hayır |
| TL3 | 0,09 | 20 | 0,112 | 0,493 | 0,628 | 0 | 0 | 1,23 | 6.562 | Hayır |
| TL5 | 0,18 | 25 | 0,258 | 0,561 | 0,986 | 0 | 0 | 1,80 | 6.562 | Hayır |
| TL8 | 0,09 | 35 | 1,300 | 0,314 | 0,247 | 0 | 0 | 1,86 | 5.906 | Hayır |
|  |  |  |  |  |  |  |  |  |  |  |

Canlı otsu σ GR2 ve GS2'de 5.906 m⁻¹; canlı odunsu σ GS2'de 5.906, SH5 ve SH7'de 5.249, TU5'te 2.461 m⁻¹'dir. Değerler S&B tablosunun makinece okunur kopyasından ([pyretechnics](https://pyregence.github.io/pyretechnics), `compact_fuel_model_table`) dönüştürülmüştür: lb/ft² × 4,882, ft × 0,3048, ft⁻¹ × 3,281.

Milas'ta tüketilen yakıt (ortalama 5,9 kg/m²) tepe yakıtını da içerir; bu yüzden S&B yüzey yükleriyle doğrudan karşılaştırılmaz.

### Türkiye'ye özgü alternatifler ve yakıt haritası

- [Küçük, Bilgili ve Fernandes (2015)](https://hrcak.srce.hr/file/231396), Türkiye'deki deneysel yangınlardan türetilmiş dokuz özel yakıt modeli sunar; alçak ve yüksek maki de kapsamdadır. TU5/SH5/SH7 ile bu modeller Milas serisi üzerinde karşılaştırılır ve daha iyi uyan seçilir.
- [FirEUrisk Avrupa yakıt haritası](https://essd.copernicus.org/articles/15/1287/2023/) (Aragoneses vd., 2023) 1 km çözünürlükte 20 yakıt tipi ve S&B eşleştirme tablosu sunar. Bölgesel başlangıç katmanı olarak kullanılır; 10 m Sentinel-2 ve OGM meşcere haritasıyla inceltilir.
- [EFFIS yakıt haritası](https://forest-fire.emergency.copernicus.eu/about-effis/technical-background/fuels) S&B değil, Anderson'ın (1982) 13 modelini kullanır; doğrudan bu zincire girmez.

Açık soru: FirEUrisk haritasının Türkiye'yi kapsayıp kapsamadığı kontrol edilmelidir.

## Nem girdileri: ölü yakıt, canlı yakıt ve kuruma

Rothermel zinciri dört ayrı nem girdisi ister ve her birinin kaynağı farklıdır. IoT düğümlerinin ölçtüğü bağıl nem ve sıcaklık yalnızca ölü yakıt nemini besler; canlı yakıt nemi ve kuruma uydu indekslerinden gelir.

| Girdi | Değişim ölçeği | Etkilediği modeller | Kaynak |
| --- | --- | --- | --- |
| Ölü 1-saat nemi | Saatler | Tüm modeller; yayılma hızını en güçlü etkileyen girdilerden | IoT veya meteoroloji istasyonu bağıl nem ve sıcaklığı → ince ölü yakıt nemi modeli (ör. Nelson, 2000) |
| Ölü 10-saat ve 100-saat nemi | Günler | SH7, TU5, TL modelleri | Aynı hava verisi, daha yavaş tepki |
| Canlı odunsu nem | Haftalar, mevsim | SH5, SH7, TU5 | Sentinel-2 NDMI zaman serisi, ampirik kalibrasyonla |
| Canlı otsu nem (kuruma) | Haftalar, mevsim | Yalnızca dinamik modeller (GR2, GS2) | Sentinel-2 NDMI ve NDVI zaman serisi |
| Yaprak nemi (FMC) | Mevsim | Tepe yangını geçişi | Literatür varsayılanı, duyarlılık analizi |

Seçilen kızılçam ve maki modellerinin (TU5, SH5, SH7, TL8) canlı otsu yükü sıfırdır; dinamik kuruma bu hücrelerde etkisizdir. Bu yüzden kalibrasyon emeği ölü yakıt nemine ve canlı odunsu neme yönlendirilir.

Dijital ikizde IoT düğümleri saatlik ölü yakıt nemini günceller, bu da grafın kenar ağırlıklarını yakın gerçek zamanlı olarak değiştirir. Sentinel-2 katmanı ise 5 günlük tekrar aralığıyla canlı yakıt durumunu taşır.

Açık soru: NDMI'dan canlı yakıt nemine dönüşüm için kullanılacak kalibrasyon verisi (saha örneklemesi ya da literatür ilişkisi) henüz belirlenmedi.

## Birim kuralları

Kod tabanında tek iç birim sistemi SI'dir. İmparatorluk birimleri yalnızca kaynak tabloların okunduğu sınırda dönüştürülür ve her dönüşümün birim testi vardır.

| Büyüklük | İç birim | Kaynaklarda görülen birim | Dönüşüm |
| --- | --- | --- | --- |
| Yakıt yükü | kg/m² | lb/ft², t/ac (S&B) | 1 lb/ft² = 4,882 kg/m²; 1 t/ac = 0,2242 kg/m² |
| Yatak derinliği | m | ft | × 0,3048 |
| Yüzey-hacim oranı σ | m⁻¹ | ft⁻¹ | × 3,281 |
| Isı içeriği | kJ/kg | Btu/lb | × 2,326 |
| Yayılma hızı | m/s (raporlamada m/dk) | ft/dk (Rothermel), m/dk (Milas, Cruz) | 1 ft/dk = 0,00508 m/s; m/dk ÷ 60 |
| Yangın hattı şiddeti | kW/m | Btu/ft/s | 1 Btu/ft/s = 3,461 kW/m |
| Rüzgar hızı | m/s | mi/h (Behave), km/sa (Cruz) | 1 mi/h = 0,4470 m/s; 1 km/sa = 0,2778 m/s |
| Nem | kesir (kg/kg) | % | ÷ 100 |

- Değişken adları birimi taşır: `wind_ms`, `ros_m_min`, `load_kg_m2`.
- LB formülü 0,2566 / −0,1548 katsayılarıyla m/s, 0,1147 / −0,0692 katsayılarıyla mi/h ister.
- Rüzgar yüksekliği ayrı bir tuzaktır: Rothermel alev ortası rüzgarı, Cruz 10 m açık alan rüzgarı ister. İkisi arasında rüzgar düzeltme faktörü (WAF) kullanılır; projede hangi WAF değerlerinin kullanılacağı açık sorudur.

## Bitirme projesi için çıkarımlar

Yangın modeli katmanı Q-learning yerine bu raporda tanımlanan fizik zinciriyle kurulur. Zincirin çıktısı hem ağ simülasyonunun düğüm arıza zamanlarını hem de GNN'in graf girdilerini üretir.

&#91;embedded content: yangın modeli zinciri · 4 girdi, 5 adım, 3 çıktı\]

Dört girdi her hücre için Rothermel'den başlayan zinciri besler; graf üzerindeki en kısa yol süresi her hücrenin ve her sensör düğümünün yangın varış zamanını verir.

### Mimari kararlar

1. Yangın yayılımı Q-learning ile modellenmez. Yayılma bir karar süreci değildir; ajan, eylem ve ödül tanımlanamaz.
2. Yayılım graf üzerinde hesaplanır. Kenar ağırlığı Δt\_ign, düğüm öznitelikleri I\_B ve nem değerleridir; aynı graf GNN'e girdi olur.
3. Sensör düğümünün arıza anı, varış zamanı rasterinin düğüm konumundaki değeridir: t\_fail = t\_arr. Hasar olasılığı alev boyu L\_f ile montaj yüksekliğinin karşılaştırılmasından ve tepe ya da yüzey sınıfından belirlenir. Kural `fire_trace` şemasına girer.
4. Doğrulama iki katmanlıdır: Milas faz serisiyle yayılma hızı ve I\_B için kantitatif, Marmaris dNBR yanmış alan poligonuyla şekil karşılaştırması.
5. Rothermel ve tepe yangını hesapları, kendi vektörize çekirdeğimiz yazılsa bile pyrothermel ve pyretechnics çıktılarıyla birim testlerinde karşılaştırılır.
6. Yakıt parametreleri repoda tek bir SI birimli dosyada (`fuel_models.yaml`) tutulur; dönüşümler test edilir.

### Yapılacaklar

- [ ] `fuel_models.yaml`: seçilen 8 model, SI birimlerinde, pyrothermel karşılaştırma testiyle
- [ ] Küçük, Bilgili ve Fernandes (2015) modellerini TU5, SH5 ve SH7 ile Milas serisi üzerinde karşılaştır
- [ ] Coşkuner ve Bilgili (2022) 34 faz tablosunu çıkar; standart sapma etiketini doğrula
- [ ] CBH, CBD ve tepe yakıt yükünü Baysal (2021) ile Küçük, Bilgili ve Sağlam (2008)'den çıkar
- [ ] Arıza anı kuralını mimari karar kaydı (ADR) olarak yaz
- [ ] FirEUrisk haritasının Türkiye kapsamını kontrol et
- [ ] Müdahale eşik tablosunu birincil kaynağa bağla

## Kaynakça

1. Albini, F. A. (1976). Estimating Wildfire Behavior and Effects. USDA Forest Service, GTR INT-30.
2. Anderson, H. E. (1982). Aids to Determining Fuel Models for Estimating Fire Behavior. USDA Forest Service, GTR INT-122.
3. Anderson, H. E. (1983). Predicting Wind-Driven Wild Land Fire Size and Shape. USDA Forest Service, Research Paper INT-305.
4. Andrews, P. L. (2018). The Rothermel Surface Fire Spread Model and Associated Developments: A Comprehensive Explanation. USDA Forest Service, RMRS-GTR-371.
5. Aragoneses, E., García, M., Salis, M., Ribeiro, L. M., & Chuvieco, E. (2023). [Classification and mapping of European fuels using a hierarchical, multipurpose fuel classification system](https://essd.copernicus.org/articles/15/1287/2023/). Earth System Science Data, 15, 1287. Veri: doi:10.21950/YABYCN.
6. Baysal, İ. (2021). [Vertical Crown Fuel Distributions in Natural Calabrian Pine (Pinus brutia Ten.) Stands](https://hrcak.srce.hr/file/370967). Croatian Journal of Forest Engineering, 42(2), 301–312.
7. Byram, G. M. (1959). Combustion of forest fuels. In K. P. Davis (Ed.), Forest Fire: Control and Use (pp. 61–89). McGraw-Hill.
8. Coşkuner, K. A., & Bilgili, E. (2022). Calculation of Fireline Intensity Using Remote Sensing and Geographic Information Systems: 2021 Milas-Karacahisar Fire. Kastamonu University Journal of Forestry Faculty, 22(3), 236–246. doi:10.17475/kastorman.1215333.
9. Cruz, M. G., Alexander, M. E., & Wakimoto, R. H. (2005). Development and testing of models for predicting crown fire rate of spread in conifer forest stands. Canadian Journal of Forest Research, 35(7), 1626–1639.
10. Finney, M. A. (2002). Fire growth using minimum travel time methods. Canadian Journal of Forest Research, 32(8), 1420–1424.
11. Küçük, Ö., Bilgili, E., & Fernandes, P. M. (2015). [Fuel modelling and potential fire behavior in Turkey](https://hrcak.srce.hr/file/231396). Šumarski list, 11–12, 553–560.
12. Küçük, Ö., Bilgili, E., & Sağlam, B. (2008). [Estimating crown fuel loading for calabrian pine and Anatolian black pine](https://publish.csiro.au/WF/WF06092). International Journal of Wildland Fire, 17(1).
13. Nelson, R. M. (2000). Prediction of diurnal change in 10-h fuel stick moisture content. Canadian Journal of Forest Research, 30(7), 1071–1087.
14. Richards, G. D. (1990). An elliptical growth model of forest fire fronts and its numerical solution. International Journal for Numerical Methods in Engineering, 30(6), 1163–1179.
15. Rothermel, R. C. (1972). A Mathematical Model for Predicting Fire Spread in Wildland Fuels. USDA Forest Service, Research Paper INT-115.
16. Rothermel, R. C. (1991). Predicting Behavior and Size of Crown Fires in the Northern Rocky Mountains. USDA Forest Service, Research Paper INT-438.
17. Ruecker, G., Leimbach, D., & Tiemann, J. (2021). Estimation of Byram's Fire Intensity and Rate of Spread from Spaceborne Remote Sensing Data in a Savanna Landscape. Fire, 4(4), 65.
18. Scott, J. H., & Burgan, R. E. (2005). Standard Fire Behavior Fuel Models: A Comprehensive Set for Use with Rothermel's Surface Fire Spread Model. USDA Forest Service, RMRS-GTR-153.
19. Scott, J. H., & Reinhardt, E. D. (2001). Assessing Crown Fire Potential by Linking Models of Surface and Crown Fire Behavior. USDA Forest Service, RMRS-RP-29.
20. TOVAG (2011). Towards Turkish National Fire Danger Rating System. Part 1: Fire Behavior Prediction System (TOVAG 1080327). TÜBİTAK Proje Raporu.
21. Van Wagner, C. E. (1973). Height of crown scorch in forest fires. Canadian Journal of Forest Research, 3(3), 373–378.
22. Van Wagner, C. E. (1977). Conditions for the start and spread of crown fire. Canadian Journal of Forest Research, 7(1), 23–34.

### Yazılım

- [pyretechnics](https://pyregence.github.io/pyretechnics): FARSITE, FlamMap ve BehavePlus denklemlerini NumPy dizileri üzerinde uygulayan Python kütüphanesi; S&B tablosu, kuruma, Van Wagner ve Cruz formülleri buradan doğrulandı.
- [pyrothermel](https://pypi.org/project/pyrothermel/): Behave'in C++ çekirdeğine Python arayüzü; yüzey yangını ve Scott & Reinhardt tepe yangını hesapları.
