# Cevap kalıbı

Durum: yürürlükte (17 Aralık 2026). Otomatik ölçülen beş örnek `ALTIN_CEVAPLAR.md` dosyasındadır.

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
3. Aynı sorular bir insana sorulmuş gibi, konuşma diliyle cevaplandı ve bu cevaplar daha anlaşılır bulundu. Kalıp,
   bu dille **altındaki tek bir tablo ya da grafiğin** birleşimidir.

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
  iadeler düşülünce satışınız 80.070 TL." Aynı dönem için her cevapta aynı satış rakamı görünür; hakediş fişi de bu satışla
  başlar.
- **Satış tutarı yazan her cevap iadelerden sonra kalanı da yazar** (22 Aralık kararı): toplamda, kıyasın
  iki döneminde, sıralamanın birincisinde ve satırlarında, aylık gidişte. İade yoksa yazılmaz. İade, satıldığı
  siparişin gününe yazılır; "bu ay kaç iade geldi" sorusu ise iadenin geldiği güne göre sayar.
- **Soru iki türlü anlaşılıyorsa ikisi de cevaplanır:** "en çok satan" tutarda ve adette.
- **Gerekeni söyle, fazlasını değil.** "Dün kaç sipariş aldım?" cevabı iki satır olabilir.
- **Kuralın gizlediğini söyle:** iki ürün zarar ediyorsa ikisi de yazılır.
- Kıyasta dönem açık yazılır ("1–8 Kasım"); bir cevapta tek ortalama.
- Kâr cevabı ne düşüldüğünü söyler ("kira, maaş gibi giderleriniz dahil değil"); zarar uyarısı adet başına
  söylenir ("her satışta 40 TL").
- **Satış gösteren her yerde adet var:** metinde ilk satırda ("188 ürün sattınız: 84.570 TL"), tablolarda ayrı
  sütunda ya da hücrede, grafiklerde etikette. Neden: fiyatlar çok farklı (Avize 2.200 TL, Kahve Fincanı 120 TL),
  tutar tek başına yanıltır; düşüşün az satıştan mı fiyattan mı olduğunu adet gösterir; stok kararı adetle verilir.
  **Para kalemi gösteren yerde adet yok:** hakediş fişi, komisyon, kargo, stopaj, kâr toplamı cümlesi.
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

Ürün tablosu fiş gibi biter: **Satış** (iadeler düşülmeden), iade varsa **İade** ve **Kalan**. Kalan, metindeki
"iadeler düşülünce satışınız …" ile aynı rakamdır; tablo iadeler düşülmemiş bir toplamla bitmez (17 Aralık: kullanıcı
"Toplam 84.570 TL"yi iadeler hiç düşülmemiş gibi okudu).

| Soru | Görsel |
|---|---|
| Bir gün: ne kadar / ne sattım / kaç sipariş | o günün ürün tablosu: ürün, adet, tutar; iade varsa satırda |
| Bir dönem ne kadar | ürünlere göre yatay çubuk, ilk 5 + Diğer; etikette adet |
| Geçen aya göre nasılım | farkı yapan ürünler tablosu: önce → sonra, adet ve tutar |
| En çok satan / sıralama | sıralı tablo: ürün, adet, tutar |
| Düşen / artan ürünler | önce → sonra tablosu, adet ve tutar |
| Tek ürün | ürünün aylık çubuğu; etikette adet |
| Kategori / dağılım | tablo: grup, adet, tutar, pay |
| Aylık gidiş | aylık çubuk, kayıtsız ay boşluk; etikette adet |
| İade oranı | iade gelen ürünler tablosu |
| Kâr | ürün başına kâr/zarar tablosu, adetle; zarar edenler üstte |
| Hesabıma ne geçti | fiş: satış, iade, kesintiler, hakediş |
| Para kalemi (komisyon, kargo…) | ürünlere göre tablo, ilk 5 + Diğer |
| Dönem belirsiz | dönemler tablosu |
| Veri yok | dosyadaki ayları gösteren şerit |
| Şehir | şehir tablosu: sipariş, adet, tutar |

### Tespit seçimi (metnin 3. satırı)
Python adayları TL etkisiyle puanlar, en yükseği yazılır. Eşik: değişim en az 500 TL **ve** %10; zarar en az
100 TL. Kâr cevabında zarar eden ürünler önce gelir ve hepsi yazılır.

---

## Bölüm 2 — Örnek cevaplar

### 1. Geçen ay ne kadar sattım? (#1) — dönem toplamı

```text
Kasım'da 188 ürün sattınız: 84.570 TL; dosyanızdaki en iyi ay.
Ekim'den 18.680 TL fazla; satışı en çok artan ürün Nevresim Takımı: Ekim'de 3.900 TL, Kasım'da 19.500 TL.
11 ürün iade edildi; iadeler düşülünce satışınız 80.070 TL.
```
Görsel: ürünlere göre yatay çubuk (TL), etikette adet

| Ürün | Adet | Satış |
|---|---|---|
| Nevresim Takımı | 15 | 19.500 TL |
| Masa Lambası | 29 | 13.050 TL |
| Döküm Tava | 13 | 12.350 TL |
| Çaydanlık | 19 | 11.400 TL |
| Avize | 3 | 6.600 TL |
| Diğer 5 ürün | 109 | 21.670 TL |
| **Satış** | **188** | **84.570 TL** |
| İade | 11 | −4.500 TL |
| **Kalan** | **177** | **80.070 TL** |

Düğme: `Nevresim Takımı'nın aylık satışı`

### 2. 18 Kasım'da ne sattım? (#4) — bir gün

```text
18 Kasım Çarşamba 4 siparişte 7 ürün sattınız: 5.030 TL.
İyi bir gün; genelde günde 1.300–3.300 TL satıyorsunuz.
Günü yukarı çeken tek bir Avize: 2.200 TL.
```
Görsel: o günün ürün tablosu

| Ürün | Adet | Tutar |
|---|---|---|
| Avize | 1 | 2.200 TL |
| Döküm Tava | 2 | 1.900 TL |
| Masa Lambası | 1 | 450 TL |
| Kırlent | 2 | 360 TL |
| Kahve Fincanı | 1 | 120 TL |
| **Satış** | **7** | **5.030 TL** |

Düğme: `Kasım'da en çok satan ürünler`

### 2b. Dün ne sattım? — bir gün

```text
Dün, 7 Aralık Pazartesi, 4 siparişte 9 ürün sattınız: 1.530 TL.
Normal bir gün; genelde günde 1.200–4.100 TL satıyorsunuz.
Bir Kahve Fincanı iade edildi; iadeler düşülünce satışınız 1.410 TL.
```
Görsel: o günün ürün tablosu

| Ürün | Adet | Tutar |
|---|---|---|
| Vazo | 3 | 780 TL |
| Kahve Fincanı | 5, 1'i iade | 600 TL |
| Çerçeve | 1 | 150 TL |
| **Satış** | **9** | **1.530 TL** |
| İade | 1 | −120 TL |
| **Kalan** | **8** | **1.410 TL** |

Düğme: `Son 7 günde en çok satanlar`

### 3. Dün kaç sipariş aldım? (#13) — bir gün

```text
Dün, 7 Aralık Pazartesi, 4 sipariş aldınız: 9 ürün, 1.530 TL.
Normal bir gün; genelde günde 3–4 sipariş alıyorsunuz.
Bir Kahve Fincanı iade edildi; iadeler düşülünce satışınız 1.410 TL.
```
Görsel: 2b'deki ürün tablosu.

Düğme: `Bu haftayı göster`

### 4. Bu ay geçen aya göre nasılım? (#14) — kıyas

```text
Bu ay geçen aydan geridesiniz: ilk 8 günde 5.790 TL az sattınız.
1–8 Aralık'ta 48 ürün sattınız: 16.930 TL; iadelerden sonra 16.690 TL kaldı.
1–8 Kasım'da 60 ürün satmıştınız: 22.720 TL; iadelerden sonra 20.270 TL kalmıştı.
Satışı en çok düşen ürün Çaydanlık: 12 yerine 5 tane sattınız, 4.200 TL az.
```
Görsel: farkı yapan ürünler

| Ürün | 1–8 Kasım | 1–8 Aralık | Fark |
|---|---|---|---|
| Çaydanlık | 12 adet · 7.200 TL | 5 adet · 3.000 TL | −4.200 TL |
| Avize | 0 adet · 0 TL | 1 adet · 2.200 TL | +2.200 TL |
| Döküm Tava | 6 adet · 5.700 TL | 4 adet · 3.800 TL | −1.900 TL |
| Masa Lambası | 6 adet · 2.700 TL | 2 adet · 900 TL | −1.800 TL |
| Duvar Saati | 3 adet · 1.140 TL | 0 adet · 0 TL | −1.140 TL |

Düğme: `Çaydanlık'ın aylık satışı`

### 5. Geçen ay en çok satan 5 ürün hangisi? (#20) — sıralama

```text
Kasım'da en çok para getiren ürün Nevresim Takımı oldu: 15 tane, 19.500 TL.
Adette ise Kahve Fincanı önde: 31 tane; tutarda ilk 5'te değil.
```
Görsel: sıralı tablo

| | Ürün | Adet | Tutar | Kalan |
|---|---|---|---|---|
| 1 | Nevresim Takımı | 15 | 19.500 TL | 19.500 TL |
| 2 | Masa Lambası | 29, 1'i iade | 13.050 TL | 12.600 TL |
| 3 | Döküm Tava | 13, 2'si iade | 12.350 TL | 10.450 TL |
| 4 | Çaydanlık | 19, 1'i iade | 11.400 TL | 10.800 TL |
| 5 | Avize | 3 | 6.600 TL | 6.600 TL |

Düğme: `Tüm ürünleri göster`, `Nevresim Takımı'nın aylık satışı`

### 6. Ekim'e göre Kasım'da satışı düşen ürünler hangileri? (#77) — düşenler

```text
Kasım'da 4 ürününüzün satışı Ekim'e göre düştü.
Satışı en çok düşen ürün Avize: 7 yerine 3 tane sattınız, 8.800 TL az.
Yine de toplam satışınız Ekim'den 18.680 TL fazla; satışı en çok artan ürün Nevresim Takımı: Ekim'de 3.900 TL, Kasım'da 19.500 TL.
Kasım'da 84.570 TL sattınız; iadelerden sonra 80.070 TL kaldı.
```
Düşenlerden bu ay hiç satılmayan varsa ilk satır onu da söyler: "18 ürününüzün satışı Ekim'e göre düştü; 17'si
Kasım'da hiç satılmadı." Ürün adına ek gelmez ("Avize'de" yerine "ürün Avize:"). Toplam liste ile aynı yöndeyse: "Toplam satışınız da Ekim'den
… az." Model bu soruda sort_by=drop yazar (artanlar: rise); yön ve "yalnızca düşenler" süzgecini kod kurar.
Görsel: önce → sonra

| Ürün | Ekim | Kasım | Fark |
|---|---|---|---|
| Avize | 7 adet · 15.400 TL | 3 adet · 6.600 TL | −8.800 TL |
| Kahve Fincanı | 50 adet · 6.000 TL | 31 adet · 3.720 TL | −2.280 TL |
| Duvar Saati | 16 adet · 6.080 TL | 13 adet · 4.940 TL | −1.140 TL |
| Çaydanlık | 20 adet · 12.000 TL | 19 adet · 11.400 TL | −600 TL |

Düğme: yok. "Ürünlere göre göster" kıyası unutup dönemin en çok satanlarını açıyordu (27 Aralık).

### 7. Masa Lambası ürününden bu ay ne kadar sattım? (#37) — tek ürün

```text
Masa Lambası'ndan bu ay 2 tane sattınız: 900 TL.
Son satış 2 Aralık'ta; 6 gündür hiç satılmadı.
Temmuz ve Kasım'da ayda 29 tane satıyordu; stoku ve ilanı kontrol etmekte fayda var.
```
Görsel: ürünün aylık çubuğu (TL), etikette adet — Haziran 20 adet, 9.000 TL · Temmuz 29 adet, 13.050 TL ·
Ağustos kayıt yok · Eylül 26 adet, 11.700 TL · Ekim 11 adet, 4.950 TL · Kasım 29 adet, 13.050 TL ·
1–8 Aralık 2 adet, 900 TL.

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
Kasım'da 84.570 TL sattınız; iadelerden sonra 80.070 TL kaldı.
Ağustos için dosyada kayıt yok; Aralık henüz bitmediği için listede yok.
```
Görsel: aylık çubuk (TL), etikette adet — Haziran 177 adet, 70.790 TL · Temmuz 165 adet, 71.150 TL ·
Ağustos boşluk · Eylül 184 adet, 83.550 TL · Ekim 162 adet, 65.890 TL · Kasım 188 adet, 84.570 TL.

Düğme: `Kasım'da hangi ürünler arttı`

### 10. Geçen ay iade oranım ne? (#49) — oran

```text
Kasım'da sattığınız 188 üründen 11'i geri geldi: yaklaşık her 17 üründen biri.
Oran %5,9; Ekim'de %4,3 idi, arttı.
En çok iade tutarı Döküm Tava: 13 taneden 2'si, 1.900 TL.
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
Kasım'da 11.855 TL kâr ettiniz; Ekim'de 8.215 TL kâr etmiştiniz.
Ürün maliyeti, iadeler ve Trendyol kesintileri düşüldü; kira, maaş gibi giderleriniz dahil değil.
İki ürün zarar ettiriyor: Çaydanlık her satışta 40 TL, Duvar Saati 25 TL.
```
Kod bugün 2. satırı yazmaz: eval dosyasındaki kâr sütununa neyin düşüldüğünü bilmiyoruz ve 12 Aralık kararıyla
"kâr sütunundan" notu cevapta değil, ayrıntıdadır. Bu satır maliyet girişiyle (Faz 4) gelir.
Tablo sonunda kâr toplamı: Toplam · 177 adet · 11.855 TL.
Görsel: ürün başına kâr, zarar edenler üstte

| Ürün | Adet | Kâr |
|---|---|---|
| Çaydanlık | 18 | −720 TL |
| Duvar Saati | 12 | −300 TL |
| Nevresim Takımı | 15 | 3.150 TL |
| Masa Lambası | 28 | 2.520 TL |
| Döküm Tava | 11 | 1.760 TL |
| Diğer 5 ürün | 93 | 5.445 TL |

Adetler iadeler düşüldükten sonra: kâr, elde kalan satıştan hesaplanır. Çaydanlık: 18 tane × 40 TL zarar = 720 TL.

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
| Diğer kesintiler: kupon, hizmet bedeli, reklam, stopaj | −1.849,70 TL |
| **Hesabınıza geçen** | **60.729,80 TL** |

Düğme: `Kasım'da en çok iade gelen ürünler`

### 13. Geçen ay Trendyol ne kadar komisyon kesti? (#86) — para kalemi

```text
Kasım'da Trendyol 12.010,50 TL komisyon kesti; Ekim'de 9.154,50 TL kesmişti.
Komisyon oranı Ekim'de %13,9 idi, şimdi %14,2; artışın çoğu daha çok satmanızdan geliyor.
```
Oran = ekstredeki komisyon ÷ ekstredeki satış. %15 değil %14,2: iade edilen ürünün komisyonu geri geliyor.
Tablonun sonunda Toplam · 12.010,50 TL (ürünlere dağılan tutar metindekiyle aynıysa).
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

| Dönem | Adet | Satış |
|---|---|---|
| Bu ay, 1–8 Aralık | 48 | 16.930 TL |
| Geçen ay, Kasım | 188 | 84.570 TL |
| Dosyanın tamamı, 1 Haziran – 8 Aralık | 924 | 392.880 TL |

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

| Şehir | Sipariş | Adet | Tutar |
|---|---|---|---|
| Bursa | 27 | 46 | 24.460 TL |
| Antalya | 21 | 39 | 14.750 TL |
| İstanbul | 20 | 42 | 18.390 TL |
| İzmir | 20 | 31 | 13.920 TL |
| Ankara | 17 | 30 | 13.050 TL |

Düğme: `Bursa'da en çok satanlar`
