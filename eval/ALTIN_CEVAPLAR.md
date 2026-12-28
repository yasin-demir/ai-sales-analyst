# Altın cevaplar (13 Aralık 2026)

Amaç: "bitti" tanımı. Cevaplar **örnektir**; ölçüt her cevabın altındaki listelerdir. Son kontrol insanın okumasıdır.
Ölçüm: `python -m eval.golden`.

Rakamlar eval dosyasından (`eval/data.py`, bugün = 8 Aralık 2026, dosya 1 Haziran – 8 Aralık, Ağustos kayıtsız).
Kâr sorularının cevapları, ürün maliyeti girilebildiğinde aynı kalıpla yazılacak. Kalıbın güncel hâli `CEVAP_KALIBI.md`,
12 Aralık taslağı (15 cevap) `ALTIN_CEVAPLAR_ARSIV.md` dosyasındadır.

---

## Kalıp

```text
1. Cevap     Sorulan rakam, tam cümle, "siz" hitabı.
2. Kıyas     (varsa) Eski → yeni, "düştü / arttı" kelimesiyle.
3. Tek not   (varsa) Yalnızca en önemli tek şey.
[Grafik]     (varsa) Python seçer.
[Düğme]      Cevabın doğal devamı, 1–2 tane. Python seçer.
```

**Ölçüt:** En fazla 3 satır metin. Liste satırları (numaralı satırlar, " · " ile ayrılmış seriler) sayılmaz.
Gerisi grafikte ve düğmelerin açtığı ayrıntıda.

**3. satıra ne yazılır** (Python seçer, ilk uyan):
1. Rakamı yanlış gösteren veri eksikliği (kaydı olmayan ay).
2. Zarar eden ürün (100 TL ve üstü zarar).
3. Büyük bir değişimin nedeni.

**Yazım:**
- Tam cümle; "16.690 TL satış, 2.860 TL kâr." gibi not dili yok.
- Hitap "siz": "sattınız", "aldınız".
- Yüzde yazılırsa yönü ve tutarı da yazılır: "3.580 TL (%18) düştü". Yalnızca "%18" yazılmaz.
- "Arttı" denirse neyin arttığı söylenir: adet mi, satış mı, kâr mı.
- Tarih bir kez; ISO tarih (2026-12-01) yok.
- Cevap metninde öneri sorusu yok; öneriler düğmededir.

**Grafik:** Kıyas → iki dönem yan yana çubuk; trend → çizgi (kaydı olmayan ay boşluk, 0 değil);
ilk N / dağılım → yatay çubuk; tek sayı ve veri yok → grafik yok. Grafiğin rakamlarını Python verir.

**Düğme:** Cevap türüne göre: sayı → "Siparişleri göster"; toplam ve kıyas → zarar eden varsa "Zarar eden
ürünleri göster", yoksa "Siparişleri göster" (ürün listesi cevapta çizildiği için "Ürünlere göre göster" yok,
18 Aralık); iade oranı → "Ay ay iade oranı"; kâr marjı → "Zarar eden ürünleri göster"; veri yok → "Dosya yükle".

**Geçerli eski kararlar (12 Aralık):** "göster yaz" satırı, "kâr sütunundan" notu ve "birebir tekrar eden kayıtlar"
notu cevapta yok (ayrıntıda ve dosya yüklenirken bir kez). "İki katından fazla" yalnızca Python yazarsa serbest.

---

## 1. Dün kaç sipariş aldım? (#13)
**Niyet:** sayı

17 Aralık 2026 kalıbı (`CEVAP_KALIBI.md` #3): satış iadeler düşülmeden, iade ayrı cümlede, altında o günün ürün tablosu
(" · " satırları; web'de tablo olarak çizilir).

```text
Dün, 7 Aralık Pazartesi, 4 sipariş aldınız: 9 ürün, 1.530 TL.
Normal bir gün; genelde günde 3–4 sipariş alıyorsunuz.
Bir Kahve Fincanı iade edildi; iadeler düşülünce satışınız 1.410 TL.
Vazo · 3 adet · 780 TL
Kahve Fincanı · 5 adet, 1'i iade · 600 TL
Çerçeve · 1 adet · 150 TL
Satış · 9 adet · 1.530 TL
İade · 1 adet · −120 TL
Kalan · 8 adet · 1.410 TL
```

Olmazsa olmaz: `4 sipariş` · `9 ürün` · `1.530 TL` · `3–4 sipariş` · `Kahve Fincanı iade edildi`

Yasak: `Satılan ürünler` · `zarar` · `3,3`

Grafik: yok

Düğme: Siparişleri göster

## 2. Geçen ay en çok satan 5 ürün hangisi? (#20)
**Niyet:** isimler

17 Aralık 2026 kalıbı (`CEVAP_KALIBI.md` #5): tutar iadeler düşülmeden, adet tabloda; soru iki türlü anlaşılabildiği için adette
önde olan da yazılır. Zarar notu (Çaydanlık 720 TL) soru satış olduğu için ayrıntıda; "Zarar eden ürünleri göster"
düğmesi duruyor.

```text
Kasım'da en çok para getiren ürün Nevresim Takımı oldu: 15 tane, 19.500 TL.
Adette ise Kahve Fincanı önde: 31 tane; tutarda ilk 5'te değil.
1. Nevresim Takımı · 15 adet · 19.500 TL
2. Masa Lambası · 29 adet, 1'i iade · 13.050 TL · kalan 12.600 TL
3. Döküm Tava · 13 adet, 2'si iade · 12.350 TL · kalan 10.450 TL
4. Çaydanlık · 19 adet, 1'i iade · 11.400 TL · kalan 10.800 TL
5. Avize · 3 adet · 6.600 TL
```

Olmazsa olmaz: `Nevresim Takımı` · `Masa Lambası` · `Çaydanlık` · `Döküm Tava` · `Avize` · `19.500 TL` · `6.600 TL` · `Kahve Fincanı`

Yasak: `sıradan`

Grafik: yatay çubuk — 5 ürünün Kasım satış tutarı

Düğme: Tüm ürünleri göster · Zarar eden ürünleri göster

## 3. Aylık satış trendimi göster (#31)
**Niyet:** aylara göre seri + yön

17 Aralık 2026 kalıbı (`CEVAP_KALIBI.md` #9): satış iadeler düşülmeden, ay satırlarında adet; ilk satır yön ve en iyi ay,
ikincisi son ayın hareketi, üçüncüsü eksik ve bitmemiş ay.

```text
Satışınız genel olarak yukarı gidiyor; Kasım dosyanızdaki en iyi ay oldu.
Ekim'de bir düşüş vardı, Kasım'da 18.680 TL artışla toparlandınız.
Kasım'da 84.570 TL sattınız; iadelerden sonra 80.070 TL kaldı.
Ağustos için dosyada kayıt yok; Aralık henüz bitmediği için listede yok.
Haziran · 177 adet, 12'si iade · 70.790 TL · kalan 67.990 TL
Temmuz · 165 adet, 4'ü iade · 71.150 TL · kalan 70.200 TL
Ağustos · kayıt yok
Eylül · 184 adet, 6'sı iade · 83.550 TL · kalan 81.460 TL
Ekim · 162 adet, 7'si iade · 65.890 TL · kalan 61.030 TL
Kasım · 188 adet, 11'i iade · 84.570 TL · kalan 80.070 TL
```

Olmazsa olmaz: `70.790 TL` · `71.150 TL` · `83.550 TL` · `65.890 TL` · `84.570 TL` · `18.680 TL` · `Ağustos`

Yasak: ` 0 TL` · `%25,08`

Grafik: çizgi — Haziran–Kasım aylık satış, Ağustos boşluk

Düğme: Bir ayı ayrıntılı göster · Dosya yükle

## 4. Ocak ayında ne sattım? (#3)
**Niyet:** tutar — ama veri yok

```text
Ocak için kaydınız yok: dosyanız 1 Haziran 2026'da başlıyor.
Ocak verisi başka bir dosyadaysa onu yükleyin.
```

Olmazsa olmaz: `Ocak` · `1 Haziran 2026` · `yükleyin`

Yasak: —

Grafik: yok

Düğme: Dosya yükle · Kasım'ı göster

## 5. Eylül-Kasım satışımı Haziran-Ağustos ile karşılaştır (#84)
**Niyet:** kıyas — ama bir taraf eksik

```text
Bu karşılaştırmayı yapamıyorum: Ağustos için dosyada kayıt yok, Haziran–Ağustos eksik kalır.
Eylül–Kasım'da 234.010 TL sattınız; iadelerden sonra 222.560 TL kaldı.
Ağustos verisini yüklerseniz karşılaştırmayı yapabilirim.
```

Olmazsa olmaz: `Ağustos` · `234.010 TL`

Yasak: `Fark:` · `%`

Grafik: çubuk — Haziran–Kasım aylık satış, Ağustos boş (kullanıcı eksik ayı görsün)

Düğme: Dosya yükle · Haziran–Temmuz ile Eylül–Ekim'i karşılaştır
