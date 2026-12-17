# Altın cevaplar — yeni kalıp (16 Aralık taslağı, 17 Aralık'ta kullanıcıyla yeniden kuruldu)

Durum: kalıp kullanıcı onaylı (17 Aralık). Faz 1'de `ALTIN_CEVAPLAR.md`'nin yerine geçer; 13 Aralık kalıbı arşive
gider.

Rakamların hepsi eval dosyasından hesaplandı (`eval/data.py`; bugün = 8 Aralık 2026 Salı, dosya 1 Haziran – 8 Aralık,
Ağustos kayıtsız; para soruları eval para dosyasından). Hiçbir rakam tahmin değildir. Her cevabın metni
`eval/answer_rules.py` ile otomatik denetlenir (`tests/test_answer_rules.py`).

---

## Bölüm 1 — Kalıp

### Nasıl buraya geldik (17 Aralık)
1. 16 Aralık cevapları doğruydu ama okunmuyordu: "8 adet, 1.410 TL net (iadeler öncesi 9 adet, 1.530 TL)".
   Satıcının kafasında satış ve iade iki ayrı olay; biz iadeyi satışın içine gömüyorduk.
2. Kurallarla düzeltilen sürüm (satırda en fazla 2 rakam, fiş) okunur oldu ama hâlâ rapor gibiydi: ilk cümle rakam
   veriyor, soruyu cevaplamıyordu.
3. Kullanıcı sordu: "Bu dosyaları ve soruları Claude'a doğrudan verseydim nasıl cevaplardın?" O cevaplar
   anlaşılır bulundu. Kullanıcının eklemesi: **cevap + altında bir tablo ya da grafik.** Bu kalıp o ikisinin
   birleşimi.

### Bir cevap

```text
Metin   2–4 kısa satır, konuşur gibi. İlk satır sorunun hükmünü verir: "Biraz geridesiniz", "İyi bir gündü",
        "Kasım dosyanızdaki en iyi ay oldu". Sonra o hükmün rakamı, sonra sebebi ya da yapılacak şey.
Görsel  En fazla bir tablo ya da grafik. Metnin cevapladığı sorudan sonra akla gelen soruyu cevaplar
        ("4 sipariş" → "ne sattım?" → ürün tablosu). En fazla 5 satır + "Diğer"; gerisi tıklayınca.
Düğme   1–2 tane: cevabın doğal devamı.
```

### Metnin kuralları
- **Hüküm önce.** Hüküm verinin kendisinden çıkar, Python hesaplar: arttı / azaldı, normal aralığın içinde mi
  dışında mı (son 28 günün ortadaki yarısı), dosyadaki en iyi / en kötü ay mı. Veriden çıkmayan yorum yazılmaz.
- **Satış = aldığınız siparişler**, iadeler düşülmeden. İade ayrı bir cümledir: "188 üründen 11'i iade geldi,
  elinizde 80.070 TL kaldı." Aynı dönem için her cevapta aynı satış rakamı görünür; hakediş fişi de bu satışla
  başlar.
- **Soru iki türlü anlaşılıyorsa ikisi de cevaplanır:** "en çok satan" tutarda ve adette.
- **Gerekeni söyle, fazlasını değil.** "Dün kaç sipariş aldım?" cevabı iki satır olabilir.
- **Kuralın gizlediğini söyle:** iki ürün zarar ediyorsa ikisi de yazılır.
- Kıyasta dönem açık yazılır ("1–8 Kasım"); bir cevapta tek ortalama.
- Kâr cevabı ne düşüldüğünü söyler ("kira, maaş gibi giderleriniz dahil değil"); zarar uyarısı adet başına
  söylenir ("her satışta 40 TL").
- Hakediş her zaman "kâr değil" cümlesiyle gelir.
- Hitap "siz"; "ciro" değil "satış"; tarih gün önde.

### Otomatik denetlenen (`eval/answer_rules.py`)
1. "net", "brüt", "ciro" kelimeleri ve "sen" hitabı yok.
2. Parantez içinde rakam yok (tarih dahil).
3. Metinde en fazla 4 satır; bir satırda en fazla 3 rakam. Tarihler ve liste sıra numaraları sayılmaz.
   Görsel (tablo, grafik) denetlenmez: rakamlar orada durur.

### Metni kim yazar
Python, tür başına şablonla (`src/answer_writer.py`). Şablonlar yukarıdaki konuşur gibi dille yazılır. Model metin
yazmaz: soruyu anlar ve aracı seçer. Neden: her rakam ve her hüküm testle doğrulanabilir; model bir rakamı yanlış
yazarsa satıcı bunu fark etmez.

### Görsel seçimi (Python, soru türüne göre)

| Soru | Görsel |
|---|---|
| Bir gün: ne kadar / ne sattım / kaç sipariş | o günün ürün tablosu: ürün, adet, tutar; iade varsa satırda |
| Bir dönem ne kadar | ürünlere göre yatay çubuk, ilk 5 + Diğer |
| Geçen aya göre nasılım | farkı yapan ürünler tablosu: önce → sonra |
| En çok satan / sıralama | sıralı tablo: ürün, adet, tutar |
| Düşen / artan ürünler | önce → sonra tablosu |
| Tek ürün | ürünün aylık çubuğu |
| Kategori / dağılım | tablo: grup, adet, tutar, pay |
| Aylık gidiş | aylık çubuk, kayıtsız ay boşluk |
| İade oranı | iade gelen ürünler tablosu |
| Kâr | ürün başına kâr/zarar tablosu, zarar edenler üstte |
| Hesabıma ne geçti | fiş: satış, iade, kesintiler, hakediş |
| Para kalemi (komisyon, kargo…) | ürünlere göre tablo, ilk 5 + Diğer |
| Dönem belirsiz | dönemler tablosu |
| Veri yok | dosyadaki ayları gösteren şerit |
| Şehir | şehir tablosu |

### Tespit seçimi (metnin 3. satırı)
Python adayları TL etkisiyle puanlar, en yükseği yazılır. Eşik: değişim en az 500 TL **ve** %10; zarar en az
100 TL. Kâr cevabında zarar eden ürünler önce gelir ve hepsi yazılır.

---

## Bölüm 2 — Örnek cevaplar

### 1. Geçen ay ne kadar sattım? (#1) — dönem toplamı

```text
Kasım'da 84.570 TL satış yaptınız; dosyanızdaki en iyi ay.
Ekim'den 18.680 TL fazla; artışın büyük kısmı Nevresim Takımı'ndan.
188 üründen 11'i iade geldi, elinizde 80.070 TL kaldı.
```
Görsel: ürünlere göre yatay çubuk (TL)

| Ürün | Satış |
|---|---|
| Nevresim Takımı | 19.500 TL |
| Masa Lambası | 13.050 TL |
| Döküm Tava | 12.350 TL |
| Çaydanlık | 11.400 TL |
| Avize | 6.600 TL |
| Diğer 5 ürün | 21.670 TL |

Düğme: `Nevresim Takımı'nın aylık satışı`

### 2. 18 Kasım'da ne sattım? (#4) — bir gün

```text
18 Kasım Çarşamba 4 sipariş aldınız: 5.030 TL.
İyi bir gündü; normalde günde 1.300–3.300 TL satıyorsunuz.
Günü yukarı çeken Avize: tek başına 2.200 TL.
```
Görsel: o günün ürün tablosu

| Ürün | Adet | Tutar |
|---|---|---|
| Avize | 1 | 2.200 TL |
| Döküm Tava | 2 | 1.900 TL |
| Masa Lambası | 1 | 450 TL |
| Kırlent | 2 | 360 TL |
| Kahve Fincanı | 1 | 120 TL |
| **Toplam** | **7** | **5.030 TL** |

Düğme: `Kasım'da en çok satan ürünler`

### 2b. Dün ne sattım? — bir gün

```text
Dün, 7 Aralık Pazartesi, 4 siparişte 9 ürün sattınız: 1.530 TL.
Sıradan bir gün.
Bir Kahve Fincanı aynı gün iade edildi; elinizde 1.410 TL kaldı.
```
Görsel: o günün ürün tablosu

| Ürün | Adet | Tutar |
|---|---|---|
| Vazo | 3 | 780 TL |
| Kahve Fincanı | 5, 1'i iade | 600 TL |
| Çerçeve | 1 | 150 TL |
| **Toplam** | **9** | **1.530 TL** |

Düğme: `Son 7 günde en çok satanlar`

### 3. Dün kaç sipariş aldım? (#13) — bir gün

```text
Dün, 7 Aralık Pazartesi, 4 sipariş aldınız: 1.530 TL.
Normal bir gün; genelde günde 3–4 sipariş alıyorsunuz.
Bir Kahve Fincanı aynı gün iade edildi.
```
Görsel: 2b'deki ürün tablosu.

Düğme: `Bu haftayı göster`

### 4. Bu ay geçen aya göre nasılım? (#14) — kıyas

```text
Bu ay geçen aydan geride: ilk 8 günde 5.790 TL az sattınız.
1–8 Aralık'ta 16.930 TL, 1–8 Kasım'da 22.720 TL.
Farkın 4.200 TL'si Çaydanlık'tan: Kasım başında 12, bu ay 5 tane sattınız.
```
Görsel: farkı yapan ürünler

| Ürün | 1–8 Kasım | 1–8 Aralık | Fark |
|---|---|---|---|
| Çaydanlık | 7.200 TL | 3.000 TL | −4.200 TL |
| Avize | 0 TL | 2.200 TL | +2.200 TL |
| Döküm Tava | 5.700 TL | 3.800 TL | −1.900 TL |
| Masa Lambası | 2.700 TL | 900 TL | −1.800 TL |
| Duvar Saati | 1.140 TL | 0 TL | −1.140 TL |

Düğme: `Çaydanlık'ın aylık satışı`

### 5. Geçen ay en çok satan 5 ürün hangisi? (#20) — sıralama

```text
Kasım'da en çok para getiren ürün Nevresim Takımı oldu: 19.500 TL.
Adette ise Kahve Fincanı önde, 31 tane; ucuz olduğu için tutarda ilk 5'e giremiyor.
```
Görsel: sıralı tablo

| | Ürün | Adet | Tutar |
|---|---|---|---|
| 1 | Nevresim Takımı | 15 | 19.500 TL |
| 2 | Masa Lambası | 29 | 13.050 TL |
| 3 | Döküm Tava | 13 | 12.350 TL |
| 4 | Çaydanlık | 19 | 11.400 TL |
| 5 | Avize | 3 | 6.600 TL |

Düğme: `Tüm ürünleri göster`, `Nevresim Takımı'nın aylık satışı`

### 6. Ekim'e göre Kasım'da satışı düşen ürünler hangileri? (#77) — düşenler

```text
Kasım'da 4 ürününüzün satışı Ekim'e göre düştü.
En büyük düşüş Avize'de: 15.400 TL'den 6.600 TL'ye indi, dosyanızdaki en kötü ayı.
Yine de toplam satışınız 18.680 TL arttı; Nevresim Takımı ve Masa Lambası açığı kapattı.
```
Görsel: önce → sonra

| Ürün | Ekim | Kasım | Fark |
|---|---|---|---|
| Avize | 15.400 TL | 6.600 TL | −8.800 TL |
| Kahve Fincanı | 6.000 TL | 3.720 TL | −2.280 TL |
| Duvar Saati | 6.080 TL | 4.940 TL | −1.140 TL |
| Çaydanlık | 12.000 TL | 11.400 TL | −600 TL |

Düğme: `Avize'nin aylık satışı`

### 7. Masa Lambası ürününden bu ay ne kadar sattım? (#37) — tek ürün

```text
Masa Lambası'ndan bu ay 2 tane sattınız: 900 TL.
Son satış 2 Aralık'ta; 6 gündür hiç satılmadı.
Temmuz ve Kasım'da ayda 29 tane satıyordu; stoku ve ilanı kontrol etmekte fayda var.
```
Görsel: ürünün aylık çubuğu — Haziran 9.000 · Temmuz 13.050 · Ağustos kayıt yok · Eylül 11.700 · Ekim 4.950 ·
Kasım 13.050 · 1–8 Aralık 900 (TL).

Düğme: `Masa Lambası'nın günlük satışı`

### 8. Kategorilere göre satışlarım nasıl dağılıyor? (#23) — dağılım

```text
Satışınızın üçte biri Mutfak'tan geliyor.
Aydınlatma daha az ürünle neredeyse aynı parayı getiriyor: avize ve lamba pahalı ürünler.
Ağustos için dosyada kayıt yok; o ay satış yaptıysanız dosya eksik olabilir.
```
Görsel: 1 Haziran – 8 Aralık

| Kategori | Adet | Tutar | Pay |
|---|---|---|---|
| Mutfak | 335 | 131.280 TL | %33 |
| Aydınlatma | 147 | 118.650 TL | %30 |
| Ev Tekstili | 186 | 77.160 TL | %20 |
| Dekorasyon | 256 | 65.790 TL | %17 |

Düğme: `Kategorilerin aylık satışı`

### 9. Aylık satış trendimi göster (#31) — trend

```text
Satışınız genel olarak yukarı gidiyor; Kasım dosyanızdaki en iyi ay oldu.
Ekim'de bir düşüş vardı, Kasım'da 18.680 TL artışla toparlandınız.
Ağustos için dosyada kayıt yok; Aralık henüz bitmediği için grafikte yok.
```
Görsel: aylık çubuk — Haziran 70.790 · Temmuz 71.150 · Ağustos boşluk · Eylül 83.550 · Ekim 65.890 ·
Kasım 84.570 (TL).

Düğme: `Kasım'da hangi ürünler arttı`

### 10. Geçen ay iade oranım ne? (#49) — oran

```text
Kasım'da sattığınız 188 üründen 11'i geri geldi: yaklaşık her 17 üründen biri.
Oran %5,9; Ekim'de %4,3'tü, biraz arttı.
Tutarda en çok iade Döküm Tava'da: 13 taneden 2'si, 1.900 TL.
```
Görsel: iade gelen ürünler

| Ürün | Satılan | İade | İade tutarı |
|---|---|---|---|
| Döküm Tava | 13 | 2 | 1.900 TL |
| Vazo | 22 | 3 | 780 TL |
| Çaydanlık | 19 | 1 | 600 TL |
| Masa Lambası | 29 | 1 | 450 TL |
| Duvar Saati | 13 | 1 | 380 TL |
| Diğer 2 ürün | 46 | 3 | 390 TL |

Düğme: `Aylık iade oranım`

### 11. Geçen ay ne kadar kazandım? (#95) — kâr

**a) Maliyet girilmemişse (Trendyol dosyalarında bugünkü durum):**

```text
Kârınızı hesaplamak için ürün maliyetleriniz gerekiyor; dosyalarınızda maliyet yok.
Şimdilik şunu söyleyebilirim: Kasım'da Trendyol'dan 60.729,80 TL alacaksınız.
Bu para kâr değil; ürünleri alırken ödediğiniz para henüz düşülmedi.
```
Görsel: 12'deki fiş.

Düğme: `Ürün maliyetlerini gir`, `Kasımda hesabıma ne geçti`

**b) Maliyet girilmişse (eval dosyasındaki kâr sütunuyla):**

```text
Kasım'da 11.855 TL kâr ettiniz; Ekim'de 8.215 TL'ydi.
Ürün maliyeti, iadeler ve Trendyol kesintileri düşüldü; kira, maaş gibi giderleriniz dahil değil.
İki ürün zarar ettiriyor: Çaydanlık her satışta 40 TL, Duvar Saati 25 TL.
```
Görsel: ürün başına kâr, zarar edenler üstte

| Ürün | Kâr |
|---|---|
| Çaydanlık | −720 TL |
| Duvar Saati | −300 TL |
| Nevresim Takımı | 3.150 TL |
| Masa Lambası | 2.520 TL |
| Döküm Tava | 1.760 TL |
| Diğer 5 ürün | 5.445 TL |

Gerçek veride zarar satırı üzerine gelince adet başına hesabı gösterir: satış fiyatı − alış − komisyon − kargo.

Düğme: `Zarar eden ürünler`

### 12. Kasımda hesabıma ne kadar para geçti? (#85) — hakediş

```text
Kasım'da Trendyol'dan 60.729,80 TL alacaksınız.
Bu para kâr değil; ürünleri alırken ödediğiniz para henüz düşülmedi.
```
Görsel: fiş

| | Tutar |
|---|---|
| Satış | 84.570,00 TL |
| İadeler | −4.500,00 TL |
| Komisyon | −12.010,50 TL |
| Kargo | −5.480,00 TL |
| Diğer kesintiler: stopaj, kupon, hizmet bedeli, reklam | −1.849,70 TL |
| **Hesabınıza geçen** | **60.729,80 TL** |

Düğme: `Kasım'da en çok iade gelen ürünler`

### 13. Geçen ay Trendyol ne kadar komisyon kesti? (#86) — para kalemi

```text
Kasım'da Trendyol 12.010,50 TL komisyon kesti; Ekim'de 9.154,50 TL'ydi.
Artış oran değişikliğinden değil: oran iki ayda da %15, sadece daha çok sattınız.
```
Görsel: ürünlere göre komisyon tablosu, ilk 5 + Diğer (rakamlar kodlanırken eval para dosyasından alınır).

Düğme: `Kasımda hesabıma ne geçti`

### 14. Ocak ayında ne sattım? (#3) — veri yok

```text
Ocak'ı göremiyorum: dosyanız 1 Haziran 2026'da başlıyor.
Ocak verisi başka bir dosyadaysa yükleyin, ona da bakarım.
```
Görsel: dosyadaki aylar şeridi — Haziran, Temmuz dolu · Ağustos boş · Eylül–Aralık dolu.

Düğme: `Dosya yükle`, `Haziran'da ne sattım`

### 15. Ne kadar sattım? (#58) — dönem belirsiz

```text
Hangi dönemi sorduğunuzu anlayamadım; en çok sorulan üçü aşağıda.
```
Görsel: dönemler

| Dönem | Satış |
|---|---|
| Bu ay, 1–8 Aralık | 16.930 TL |
| Geçen ay, Kasım | 84.570 TL |
| Dosyanın tamamı, 1 Haziran – 8 Aralık | 392.880 TL |

Düğme: `Son 7 gün`, `Bu yıl`

### 16. Geçen ay hangi şehirden kaç sipariş aldım? — şehir

**a) Trendyol dosyalarıyla (Sürüm 1):**

```text
Trendyol ekstresinde müşterinin şehri yok, o yüzden bunu göremiyorum.
Bu özellik yakında: Trendyol'un 90 günlük dağılım dosyasıyla şehirleri yaklaşık olarak göstereceğim.
```
Görsel: yok.

Düğme: `Geçen ay en çok satanlar`

**b) Dosyada şehir varsa (eval dosyası):**

```text
Kasım'da en çok sipariş Bursa'dan geldi: 27 sipariş, 24.460 TL.
İstanbul 3. sırada kaldı.
```
Görsel: şehir tablosu

| Şehir | Sipariş | Tutar |
|---|---|---|
| Bursa | 27 | 24.460 TL |
| Antalya | 21 | 14.750 TL |
| İstanbul | 20 | 18.390 TL |
| İzmir | 20 | 13.920 TL |
| Ankara | 17 | 13.050 TL |

Düğme: `Bursa'da en çok satanlar`
