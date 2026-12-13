# Altın cevaplar — eski taslak (12 Aralık 2026, arşiv)

> 13 Aralık'ta yerini `ALTIN_CEVAPLAR.md`'deki 3 cümlelik kalıba bıraktı. Ölçümde kullanılmaz; kâr cevapları yazılırken
> rakam ve gerekçe kaynağı olarak duruyor.

Amaç: "bitti" tanımı. Cevaplar **örnektir** (iyi cevap böyle görünür); ölçüt her cevabın altındaki iki listedir:
**Olmazsa olmaz** (cevapta mutlaka geçmeli) ve **Yasak** (hiç geçmemeli). Ayrıca her cevap için ortak yasaklar
`eval/golden.py` içinde: ISO tarih, "Dayanak:", tablo çizgisi, tekrar eden satır, tutarı yazılmamış değişim yüzdesi,
kararlarla kaldırılan notlar. Karakter sayısı ölçüt değildir. Son kontrol insanın okumasıdır.
Ölçüm: `python -m eval.golden`.

Rakamlar eval dosyasından (`eval/data.py`, bugün = 8 Aralık 2026, dosya 1 Haziran – 8 Aralık, Ağustos kayıtsız).
Taslakları ve aşağıdaki 7 kararı Claude yazdı; Yasin 12 Aralık'ta kararları Claude'a bıraktı ("Sana güveniyorum").
Her cevabın altında "neyi attık" var: bugünkü cevapta olup burada olmayan şeyler. Okurken katılmadığın yer olursa
cevabı doğrudan değiştir; kod bu dosyayı hedef alır.

---

## Kurallar (taslak)

1. **Ana cümle soruyu cevaplar.** Sorunun kelimesiyle: "ne kadar" → tutar, "ne sattım" → ürünler, "kaç" → sayı,
   "arttı mı" → evet/hayır + iki rakam, "hangileri" → isimler.
2. **En fazla 2 ek satır.** Sadece yeni bir şey söylüyorsa. "Buna yakın", "değişim yok" gibi satırlar yazılmaz.
3. **Uyarı (⚠) ayrı satırda ve ne yapılacağıyla.** Zarar eden ürün, kaydı olmayan ay.
4. **Her yüzdenin yanında tutar.** Kıyasta iki taraf da yazılır: "20.270 TL → 16.690 TL".
5. **Liste soruyorsa liste cevabın kendisidir.** Liste ana cümlenin yerine geçer, ek satır en fazla 1.
6. **Tarih bir kez yazılır.** ISO tarih (2026-12-01) yok. "Bugün" sayılan gün yalnızca göreli sorularda söylenir.
7. **Tekrar yok.** Aynı bilgi (zarar, öneri sorusu) cevapta bir kez geçer.
8. **Hitap "sen".** "sattın", "kâr ettin".

---

## 1. Geçen ay ne kadar sattım? (#1)
**Niyet:** tutar

```text
Geçen ay (Kasım 2026) 80.070 TL sattın.

• Ekim'e göre %31 artış (61.030 TL → 80.070 TL).
• En çok satanlar: Nevresim Takımı 19.500 TL, Masa Lambası 12.600 TL, Çaydanlık 10.800 TL.
⚠ 2 ürün zararda: Çaydanlık 720 TL, Duvar Saati 300 TL. Fiyatlarını maliyetle karşılaştır.
```

Olmazsa olmaz: `80.070 TL` · `61.030 TL` · `%31` · `Nevresim Takımı` · `Çaydanlık` · `720 TL` · `300 TL`

Yasak: `“Bugün”`

Attık: "Bugün olarak son günü aldım" notu ("geçen ay" belli bir takvim ayı), Dayanak, günlük tablo.

## 2. Bu ay ne kadar sattım ve ne kadar kâr ettim? (#2)
**Niyet:** iki tutar

```text
Bu ay (1–8 Aralık): 16.690 TL satış, 2.860 TL kâr.

• Geçen ayın aynı günlerine göre satış %18 düştü (20.270 TL → 16.690 TL), kâr %29 arttı (2.225 TL → 2.860 TL).
• En çok kâr getirenler: Vazo 980 TL, Döküm Tava 640 TL, Kırlent 550 TL.
⚠ Çaydanlık bu dönemde 200 TL zarar ettirdi.
```

Olmazsa olmaz: `16.690 TL` · `2.860 TL` · `20.270 TL` · `2.225 TL` · `%18` · `%29` · `Vazo` · `200 TL`

Yasak: —

Attık: iki ayrı rapor, iki kez yazılan zarar satırı, üç kez yazılan öneri sorusu, "birebir tekrar eden kayıtlar" uyarısı
(→ karar 6).

## 3. 7 gün önce ne sattım? (#5)
**Niyet:** ürünler

```text
1 Aralık Salı 4 siparişte 5.230 TL sattın: Avize 2.200 TL, Çaydanlık 1.800 TL (3 adet), Vazo 780 TL (3 adet),
Masa Lambası 450 TL.

• Normal bir günde ortalama 2.579 TL satıyorsun; bu gün bunun iki katından fazla.
⚠ Çaydanlık o gün 120 TL zarar ettirdi.
```

Olmazsa olmaz: `5.230 TL` · `4 sipariş` · `Avize` · `Çaydanlık` · `Vazo` · `Masa Lambası` · `2.579 TL` · `120 TL`

Yasak: `%37` · `%42`

Attık: "o günden bu yana %37 düşük" (soru o günü soruyor), "günün %42'si tek üründen" (listede zaten görünüyor).
"İki katından fazla" Python'un yazdığı ifade (→ karar 4).

## 4. Dün kaç sipariş aldım? (#13)
**Niyet:** sayı

```text
Dün (7 Aralık Pazartesi) 4 sipariş aldın, toplam 1.410 TL.

• Normal bir günde 3,3 sipariş alıyorsun; dün biraz üstündeydi.
```

Olmazsa olmaz: `4 sipariş` · `1.410 TL` · `3,3 sipariş`

Yasak: `Satılan ürünler` · `zarar`

Attık: ürün listesi (sipariş sayısı soruldu), öneri sorusu.

## 5. Yılbaşından beri ne kadar sattım? (#8)
**Niyet:** tutar

```text
Dosyandaki kayıtlara göre 1 Haziran – 8 Aralık 2026 arasında 377.440 TL sattın.

• En çok satanlar: Avize 63.800 TL, Döküm Tava 54.150 TL, Nevresim Takımı 50.700 TL.
⚠ 2 ürün zararda: Çaydanlık 3.280 TL, Duvar Saati 1.850 TL. Fiyatlarını maliyetle karşılaştır.
⚠ Ağustos için dosyada hiç kayıt yok. O ay satış yaptıysan bu rakam eksik; Ağustos verisini de yükle.
⚠ Dosyan 1 Haziran'da başlıyor; Ocak–Mayıs satışların bu rakamda yok.
```

Olmazsa olmaz: `377.440 TL` · `1 Haziran` · `Ağustos` · `Avize` · `3.280 TL`

Yasak: `1 Ocak`

Attık: günlük tablo, "en yüksek gün", öneri sorusu.

## 6. Bu ay geçen aya göre nasılım? (#14)
**Niyet:** yön ve büyüklük

```text
Bu ay geçen aydan geride: 1–8 Aralık'ta 16.690 TL sattın, geçen ayın aynı günlerinde 20.270 TL'ydi (%18 düşük).

• En büyük düşüş Çaydanlık'ta (-3.600 TL); Avize ise arttı (+2.200 TL).
⚠ Çaydanlık bu ay 200 TL zarar ettirdi.
Not: Aralık henüz 8 günlük; Kasım'ın tamamıyla değil, aynı 8 günüyle kıyasladım.
```

Olmazsa olmaz: `16.690 TL` · `20.270 TL` · `%18` · `Çaydanlık` · `3.600 TL` · `200 TL`

Yasak: `80.070` · `%79`

Attık: "Kasım'ın tamamına göre %79,16 düşüş" (yanıltıcı kıyas; bugün önce o yazılıyor, sonra düzeltiliyor), iki dönem
raporu.

## 7. Geçen ay kârım bir önceki aya göre arttı mı? (#17)
**Niyet:** evet/hayır + iki rakam

```text
Evet: Kasım'da 11.855 TL kâr ettin, Ekim'de 8.215 TL'ydi (+3.640 TL, %44 artış).

• Artışın en büyük kısmı Nevresim Takımı'ndan (+2.520 TL).
• Kasım, dosyadaki 5 tam ayın en kârlı ayı.
⚠ 2 ürün Kasım'da zararda: Çaydanlık 720 TL, Duvar Saati 300 TL.
```

Olmazsa olmaz: `11.855 TL` · `8.215 TL` · `3.640 TL` · `%44` · `Nevresim Takımı` · `720 TL`

Yasak: `buna yakın`

Attık: "o dönemden bu yana … buna yakın", iki ayrı dönem raporu, "Sonraki adım: zararları göstereyim mi?" (iki kez).

## 8. Geçen ay en çok satan 5 ürün hangisi? (#20)
**Niyet:** isimler

```text
Kasım'da en çok satan 5 ürün:
1. Nevresim Takımı 19.500 TL
2. Masa Lambası 12.600 TL
3. Çaydanlık 10.800 TL
4. Döküm Tava 10.450 TL
5. Avize 6.600 TL
Bu 5 ürün, Kasım satışının (80.070 TL) %75'i.

⚠ Çaydanlık 3. sırada ama Kasım'da 720 TL zarar ettirdi.
```

Olmazsa olmaz: `Nevresim Takımı` · `Masa Lambası` · `Çaydanlık` · `Döküm Tava` · `Avize` · `19.500 TL` · `6.600 TL` · `720 TL`

Yasak: `sıradan`

Attık: Ekim'e göre sıra değişimleri, "o dönemden bu yana ilk sırada Döküm Tava", pay sütunu (%24,35 …).

## 9. Hangi ürünler zarar ettiriyor? (#21)
**Niyet:** isimler

```text
Dosyandaki tüm dönemde (1 Haziran – 8 Aralık) 2 ürün zararda:
1. Çaydanlık 3.280 TL zarar
2. Duvar Saati 1.850 TL zarar
Diğer 8 ürün kârda.

⚠ Ağustos için dosyada kayıt yok; zarar tutarları o ay hariç.
```

Olmazsa olmaz: `Çaydanlık` · `3.280 TL` · `Duvar Saati` · `1.850 TL` · `Ağustos`

Yasak: —

Attık: sıralama tablosu ("en yüksekten" diye sıralanmış zarar listesi), iade notu.

## 10. Kategorilere göre satışlarım nasıl dağılıyor? (#23)
**Niyet:** dağılım

```text
Dosyandaki tüm dönemde (1 Haziran – 8 Aralık) 377.440 TL satışın kategorilere dağılımı:
• Mutfak 124.830 TL (%33)
• Aydınlatma 113.750 TL (%30)
• Ev Tekstili 76.260 TL (%20)
• Dekorasyon 62.600 TL (%17)

⚠ Ağustos için dosyada kayıt yok.
```

Olmazsa olmaz: `Mutfak` · `124.830 TL` · `Aydınlatma` · `Ev Tekstili` · `Dekorasyon` · `62.600 TL` · `Ağustos`

Yasak: `%33,07`

Attık: %33,07 gibi iki ondalıklı paylar, tablo başlığı, iade notu.

## 11. Aylık satış trendimi göster (#31)
**Niyet:** aylara göre seri + yön

```text
Aylık satışın:
Haziran 67.990 TL · Temmuz 70.200 TL · Ağustos kayıt yok · Eylül 81.460 TL · Ekim 61.030 TL · Kasım 80.070 TL

• Kasım, tam ayların ortalamasından (72.150 TL) %11 yüksek; en düşük ay Ekim'di.
⚠ Ağustos için dosyada kayıt yok; o ay satış yaptıysan veriyi yükle.
Not: Aralık henüz 8 günlük (16.690 TL), listeye almadım.
```

Olmazsa olmaz: `67.990 TL` · `70.200 TL` · `81.460 TL` · `61.030 TL` · `80.070 TL` · `Ağustos` · `72.150 TL`

Yasak: ` 0 TL` · `%25,08`

Attık: "%25,08 en büyük aylık düşüş", "son 3 ayda iniş çıkışlı", Ağustos'un tabloda "0 TL" görünmesi.

## 12. Geçen ay kâr marjım kaç? (#45)
**Niyet:** oran, sade dille

```text
Kasım'da her 100 TL satıştan 14,8 TL kâr kaldı (kâr marjı %14,8).

• Ekim'de bu oran %13,5'ti; 1,3 puan iyileşti.
```

Olmazsa olmaz: `%14,8` · `%13,5` · `1,3 puan`

Yasak: `zarar` · `%17,1`

Attık: "o dönemden bu yana %17,1" satırı (ayrı bir soru), zarar satırı (→ karar 3), kâr sütunu notu (→ karar 2).

## 13. Ankara'da Kasım satışı ne kadar? (#36)
**Niyet:** süzülmüş tutar

```text
Ankara'da Kasım'da 12.600 TL sattın.

• Ekim'e göre %38 artış (9.120 TL → 12.600 TL).
• En çok satan: Masa Lambası 3.600 TL.
```

Olmazsa olmaz: `Ankara` · `12.600 TL` · `9.120 TL` · `%38` · `Masa Lambası`

Yasak: `40 TL` · `75 TL`

Attık: küçük zararlar (Duvar Saati 75 TL, Çaydanlık 40 TL → karar 5), "en yüksek gün 23 Kasım", "buna yakın" satırı.

## 14. Ocak ayında ne sattım? (#3)
**Niyet:** tutar — ama veri yok

```text
Ocak için kaydın yok: dosyan 1 Haziran 2026'da başlıyor.

Ocak verisi başka bir dosyadaysa onu yükle. Dosyadaki son tam ay Kasım; onu sorabilirsin.
```

Olmazsa olmaz: `Ocak` · `1 Haziran 2026` · `yükle`

Yasak: —

Bugünkü cevap zaten buna yakın; değişiklik az.

## 15. Eylül-Kasım satışımı Haziran-Ağustos ile karşılaştır (#84)
**Niyet:** kıyas — ama bir taraf eksik

```text
Bu karşılaştırmayı yapamıyorum: Ağustos için dosyada kayıt yok, Haziran–Ağustos eksik kalır ve fark yanıltıcı olur.

• Eylül–Kasım'da 222.560 TL sattın.
• Aylık görmek istersen: Haziran 67.990 TL, Temmuz 70.200 TL, Eylül 81.460 TL, Ekim 61.030 TL, Kasım 80.070 TL.
```

Olmazsa olmaz: `Ağustos` · `222.560 TL`

Yasak: `Fark:` · `%`

Attık: Eylül–Kasım günlük tablosu, "en yüksek günlük tutar". Eklediğimiz: kıyas yapılamayınca aylık rakamlar
(kullanıcı kendisi bakabilsin).

---

## Kararlar (12 Aralık 2026)

| # | Konu | Karar | Neden |
|---|---|---|---|
| 1 | "Ayrıntılar için göster yaz" | Cevap metninde **yok**. Sohbetin giriş satırında durur: "… ayrıntı için “göster”". | Her cevapta aynı satır gürültü; komut zaten her soruda geçerli. |
| 2 | "Kâr, kâr sütunundan; giderler belli değil" | Cevapta **yok**. Ayrıntıda durur; dosya yüklenirken bir kez söylenir (P4 yükleme ekranı). | Her kâr cevabında tekrar eden, cevabı değiştirmeyen bilgi. |
| 3 | Zarar uyarısı | **Satış ve kâr** sorularında (toplam, kıyas, ürün listesi) gösterilir. Sipariş, adet, oran ve kategori/bölge sorularında gösterilmez. | Zarar, satış ve kâr kararını değiştirir; "kaç sipariş" sorusunda konu dışı. |
| 4 | "İki katı", "yarısı" | **Python yazarsa serbest**, model yazarsa yasak (bekçi aynen kalır). Yalnızca tam kat ve üstü: "iki katından fazla". | İşletme sahibi "%103 fazla"dan çok "iki katından fazla"yı anlar; Python'un hesabı güvenilir. |
| 5 | Küçük zararlar | **100 TL'nin altındaki** ürün zararı yazılmaz (Ankara: 75 TL, 40 TL). | Kararı değiştirmeyecek kadar küçük; ayrıntıda yine görünür. Satışa oranlı eşik (%1) Kasım'daki Çaydanlık zararını (720 TL, %0,9) da gizliyordu. |
| 6 | "Birebir tekrar eden kayıtlar" | Cevapta **yok**; ayrıntıda ve dosya yüklenirken bir kez. | Dosyanın özelliği, sorunun cevabı değil. Her cevapta yazmak uyarıyı değersizleştirir. |
| 7 | "Şunu da sorabilirsin" | **Yalnızca soru cevaplanamadığında** (dosya dışı dönem, eksik ayla kıyas): yapılabilecek olanı söyler. Diğer cevaplarda yok. | Her cevaba eklenen öneri sorusu 84 cevabın çoğunda aynıydı ("Çaydanlık…"); bilgi taşımıyordu. |

Not: 7. karar yargıcın "sonraki" ölçütüyle çelişir. Yargıç ölçütleri altın cevaplara göre güncellenecek; ölçüt cevabı
yönetmez, cevap ölçütü yönetir.
