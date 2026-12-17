---
name: Satış Asistanı
description: Trendyol satıcısının dosyalarından sade, doğru ve anlaşılır satış cevapları
colors:
  surface: "#ffffff"
  surface-panel: "#f6f7f9"
  ink: "#191919"
  ink-muted: "#666666"
  line: "#e3e5e8"
  action: "#0f4a96"
  series-money: "#257de0"
  series-units: "#f47230"
  cost-gray: "#8a8a8a"
  normal-band: "#efefef"
  loss: "#dc3c3d"
  gain: "#0aac23"
typography:
  title:
    fontFamily: "Inter, system-ui, -apple-system, Segoe UI, Roboto, sans-serif"
    fontSize: "1.4375rem"
    fontWeight: 600
    lineHeight: 1.25
  heading:
    fontFamily: "Inter, system-ui, -apple-system, Segoe UI, Roboto, sans-serif"
    fontSize: "1.1875rem"
    fontWeight: 600
    lineHeight: 1.3
  body:
    fontFamily: "Inter, system-ui, -apple-system, Segoe UI, Roboto, sans-serif"
    fontSize: "1rem"
    fontWeight: 400
    lineHeight: 1.5
  label:
    fontFamily: "Inter, system-ui, -apple-system, Segoe UI, Roboto, sans-serif"
    fontSize: "0.875rem"
    fontWeight: 400
    lineHeight: 1.4
  number:
    fontFamily: "Inter, system-ui, -apple-system, Segoe UI, Roboto, sans-serif"
    fontSize: "1.75rem"
    fontWeight: 600
    lineHeight: 1.2
    fontFeature: "'tnum' 1"
rounded:
  mark: "4px"
  card: "8px"
spacing:
  xs: "4px"
  sm: "8px"
  md: "12px"
  lg: "16px"
  xl: "24px"
  xxl: "32px"
  section: "48px"
components:
  card:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    rounded: "{rounded.card}"
    padding: "16px"
  button-primary:
    backgroundColor: "{colors.action}"
    textColor: "{colors.surface}"
    rounded: "{rounded.card}"
    padding: "10px 16px"
  button-suggestion:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.action}"
    rounded: "{rounded.card}"
    padding: "8px 12px"
---

<!-- SEED: 16 Aralık 2026'da kullanıcıyla birlikte, kod yazılmadan önce kuruldu. Web arayüzü (P4) yazılınca
gerçek değerlere göre yeniden gözden geçirilecek. Onay bekliyor. -->

# Tasarım sistemi: Satış Asistanı

## Overview

**Sade, rakam önde.** Kullanıcı ilk kez kendi satışına bakan küçük bir Trendyol satıcısı. Ekranın işi süs değil,
"ne oldu, neden oldu, şimdi neye bakmalıyım" sorularına çabuk ve doğru cevap vermek. Bu bir **iş ekranıdır**
(impeccable'ın "Operate" türü): tanıdık düzen, öngörülebilir yerleşim, ölçülü renk. Kullanıcı arayüzü değil kendi
rakamlarını görmeli.

- **Görsel dünya:** beyaz zemin, tek ana renk (lacivert), gri yardımcılar. Renk bir şey anlatmıyorsa yoktur.
- **Kullanım sahnesi:** gündüz, çoğunlukla telefonda, arada bilgisayarda. Açık tema varsayılandır; koyu tema
  sistemin ayarına uyar.
- **Ses:** "siz" hitabı, düz Türkçe, teknik kelime yok ("ciro" değil "satış", "sütun" değil "dosyanız").
- **Hareket:** yalnızca durum değişince (yükleniyor, açıldı), 150–250 ms. Açılışta gösteri animasyonu yok.

**Doğruluk kuralı.** Ekrandaki her rakam Python'un hesapladığı rakamdır; model rakam yazmaz. Grafikteki rakam ile
metindeki rakam aynı kaynaktan gelir ve her zaman eşittir.

## Colors

Arayüz renkleri ve grafik renkleri ayrı işler görür. Grafik renkleri dataviz yönteminin referans paletinden
alınmıştır; ilk iki kategorik renk (mavi, turuncu) o palette doğrulanmış sıradır.

### Arayüz
- **Zemin** beyaz (`surface`); paneller ve gruplar için çok açık gri (`surface-panel`).
- **Yazı** neredeyse siyah (`ink`); ikincil bilgi gri (`ink-muted`). Yazı hiçbir zaman grafik rengini giymez.
- **Eylem rengi** lacivert (`action`): yalnızca düğmeler, seçili sekme, odak halkası. Süs için kullanılmaz.
- **Ayırıcı çizgi** açık gri (`line`), 1px.

### Grafik
- **Para (TL)** her grafikte mavi (`series-money`): satış, hakediş, komisyon tutarı.
- **Adet** her grafikte turuncu (`series-units`). Kullanıcı rengi bir kez öğrenir: mavi para, turuncu adet.
- **Kesintiler** (komisyon, kargo, stopaj…) şimdilik gri (`cost-gray`); 17 Aralık'ta kullanıcı her kalemin kendi
  sabit rengini önerdi, Faz 3'te karara bağlanacak. Kesinti kötü bir şey değil, işin gideridir;
  kırmızı değildir.
- **Normal aralık bandı** çok açık gri (`normal-band`).
- **Zarar** kırmızı (`loss`), **artış** yeşil (`gain`), ama ikisi de **asla tek başına değil**: her zaman ok ve kelimeyle
  ("▼ 3.580 TL azaldı"). Renk körü bir kullanıcı da anlamı okuyabilmeli.

### Koyu tema
Aynı roller, koyu zemine göre ayrı seçilmiş tonlarla: zemin `#191919`, yazı `#efefef`, ikincil yazı `#9c9c9c`,
para `#338ced`, adet `#e76624`, eylem `#84b9f3`. Otomatik ters çevirme değildir.

**Doğrulama notu:** dataviz doğrulayıcısı bu makinede çalıştırılamadı (Node.js yok). Mavi ve turuncu, referans paletin
doğrulanmış ilk iki rengidir. Gri, bant ve durum renkleri web arayüzü yazılırken doğrulayıcıyla kontrol edilecek.

## Typography

**Tek aile: Inter** (Türkçe karakterleri tam destekler; yoksa sistemin yazı tipi). İş ekranında ikinci bir yazı
ailesine gerek yok. Ölçek sabit ve dar (yaklaşık 1,2 oran); başlıklar ekrana göre küçülüp büyümez.

### Hiyerarşi
- **Ekran başlığı** (`title`): "Kasım 2026 · Genel bakış".
- **Bölüm / kart başlığı** (`heading`): "Para nereye gitti".
- **Metin** (`body`): cevap cümleleri, en az 16px. Satır uzunluğu en fazla 75 karakter.
- **Etiket** (`label`): eksen, açıklama, "Ekim'e göre" gibi küçük yazılar.
- **Rakam** (`number`): kartlardaki büyük rakam. **Rakamlar her yerde eşit genişlikte** (`tnum`), böylece alt alta
  rakamlar hizalanır.

### Sayı ve tarih biçimi
- Türkçe biçim: `80.070 TL`, `60.729,80 TL`, `%5,9`. Para birimi rakamdan sonra, bir boşlukla.
- Kuruş yalnızca kuruşlu tutarlarda (hakediş, komisyon); tam tutarlarda yok.
- Tarih gün önde: `14 Mart 2026`; tablolarda `14.03.2026`. ISO biçimi (`2026-03-14`) ekranda yok.

## Layout

**Telefon önce.** Her şey önce tek sütunda doğru dizilir, sonra genişler.

- **Telefon (< 768px):** tek sütun. Kartlar 2'li ızgara. Grafikler tam genişlik, alt alta.
- **Tablet ve bilgisayar (≥ 768px):** grafikler 2 sütunlu ızgara. Kartlar tek sırada 4'lü.
- **En geniş içerik:** 1120px, ortalanmış. Yanlarda en az 16px boşluk.
- **Boşluk ölçeği:** 4px tabanlı (`spacing`). Bir grubun içi sıkı (8–12px), gruplar arası geniş (24–48px). Başlığın
  üstü altından fazla boşluk alır.

### Genel bakış ekranının sırası
1. Dönem seçici (varsayılan: son biten ay).
2. Dört kart: satış ve adet · hakediş · kesinti oranı · iade oranı.
3. Aylık satış (çubuk, ay ay).
4. Para nereye gitti (satış → iade + kesintiler → hakediş).
5. En çok satan ürünler (tutar ve adet yan yana).

Yeni bir panel eklenirken sıranın ilkesi: önce "ne kadar", sonra "nereye gitti", sonra "neden".

### Cevap kartının sırası
Metin (cevap, kıyas, dikkat, 1–2 tespit) → liste (varsa, çubuklu) → grafikler (en fazla 3) → öneri düğmesi.
Metin en üstte kalır; grafik metni aşağı itip ekran dışına atmamalı.

## Elevation & Depth

Derinlik neredeyse yok. Kartlar beyaz zemin üstünde 1px açık gri çizgiyle ayrılır; gölge yalnızca açılan menülerde
(yumuşak, aşağı doğru). Kart içinde kart yok.

## Shapes

- Kartlar ve düğmeler hafif yuvarlak köşe (8px).
- Grafik çubuklarının **yalnızca veri ucu** 4px yuvarlak; sıfır çizgisine oturan ucu düz.
- Çizgiler 2px, noktalar en az 8px.

## Components

### Sayı kartı (genel bakış)
Bir rakam, bir anlam. Üstte etiket ("Satış"), ortada rakam ("84.570 TL · 188 adet"), altta tek satır değişim
("▲ 19.040 TL Ekim'e göre"). Süs ikonu, renkli şerit ya da mini çizgi grafik yok. Kart tıklanınca ilgili soru cevap
kartı olarak açılır. *(impeccable "büyük rakam + küçük etiket" kalıbını varsayılan olarak reddeder; burada bilinçli
seçimdir: satıcının ilk sorusu "ne kadar" ve bu kalıp panolarda tanıdıktır. Her kart değişimin tutarını da taşıdığı
için yalnızca süs değildir.)*

### Cevap kartı
Bölüm "Cevap kartının sırası"ndaki düzen. Öneri "Şunu da sorabilirsiniz: …" cümlesi olarak metinde ve aynı metinle
bir düğme (`button-suggestion`) olarak altta.

### Çubuklu liste
Ürün, kategori ve gün listeleri ayrı bir grafik değil, listenin kendisidir: her satırda ad, çubuk, rakam.
Çubuk sorulan ölçüyü gösterir (TL sorusunda TL); öteki ölçü yanında yazı olarak durur ("780 TL · 3 adet"). Başlıkta
bir kez "çubuk: satış tutarı" yazar. Tek satırlık listede çubuk yok. Eksi değer sıfırın solunda kırmızı.

### Grafikler
- **Tür cevaptan seçilir** (kodda, modelde değil): trend → çizgi ya da aylık çubuk; kıyas → iki dönem yan yana;
  sıralama ve dağılım → çubuklu liste; hakediş → şelale; oran → ölçek çubuğu (normal aralık + bu ay); tek gün →
  son 28 günün gün şeridi (gün vurgulu, normal aralık bandı); veri yok → kapsam şeridi (verisi olan aylar dolu).
- **Tutar ve adet birlikteyse iki ayrı küçük grafik**, aynı sırayla yan yana (telefonda alt alta). Çift eksen yok.
- **Bir cevapta en fazla 3 grafik.** Her biri ayrı bir soruya cevap verir.
- **Üzerine gelince** (dokununca) değer görünür. Izgara ve eksen silik; rakamlar mümkünse çubuğun yanında.
- **Kaydı olmayan ay boşluktur**, sıfır değildir; çizgi orada kopar.
- **Çubuklar sıfırdan başlar.**
- **Her grafiğin bir tablo görünümü** vardır (erişilebilirlik ve kontrol için).
- Çizim kütüphanesi: Apache ECharts. Python grafiği kütüphaneden bağımsız bir tarif olarak verir.

## Do's and Don'ts

### Do:
- **Do** satışı aldığınız siparişler olarak, iadeler düşülmeden yazın; iadeyi ayrı bir cümleyle verin
  ("188 üründen 11'i iade geldi, elinizde 80.070 TL kaldı"). "Net" kelimesi kullanılmaz (17 Aralık kararı).
- **Do** her yüzdenin yanına yönünü ve tutarını yazın ("3.580 TL (%18) azaldı").
- **Do** parayı mavi, adedi turuncu gösterin; her grafikte aynı.
- **Do** zarar ve artışı ok + kelime + renk üçlüsüyle gösterin.
- **Do** hakediş gösterilen her yerde "kâr değildir" bilgisini verin.
- **Do** boş durumda (dosya yok, veri yok) ne yapılacağını söyleyen bir düğme koyun ("Dosya yükle").
- **Do** yüklenirken içerik yerine iskelet gösterin, ortada dönen simge değil.

### Don't:
- **Don't** pasta ya da halka grafik kullanmayın (14 Aralık kararı).
- **Don't** çift eksenli grafik kullanmayın; iki ölçü iki grafik olur.
- **Don't** rengi sıraya göre vermeyin; renk ölçüye ya da varlığa bağlıdır, filtre değişince bir ürünün rengi değişmez.
- **Don't** gradyan, cam/bulanıklık efekti, renkli kenar şeridi, 3B ya da süs animasyonu kullanmayın.
- **Don't** simge yerine emoji kullanmayın; simgeler tek bir kütüphaneden, aynı çizgi kalınlığında.
- **Don't** açılır pencereyi (modal) ilk çözüm yapmayın; önce sayfa içinde açın.
- **Don't** "ciro", "sütun", "kayıt", ISO tarih gibi teknik dili ekrana taşımayın.
- **Don't** grafik için rakam uydurmayın; grafikte gösterilen her değer hesaplanmış bir değerdir.
