# Superstore vaka çalışması

> Bu belge projenin başlangıç aşamasını anlatır. Bugünkü ürün için bkz. [README](../README.md).

Bu proje, ABD'deki Superstore örnek satış verisi üzerinde yapılan keşifsel bir veri analiziyle başladı. Bugünkü Türkçe soru akışının hesap ve doğrulama temeli (veri sözleşmesi, ağırlıklı marj, brüt zarar, dönem kuralları) bu çalışmada kuruldu. Çalışma tarihî bir vaka olarak korunur; **notebook ve HTML raporu İngilizcedir.**

- [Grafikli notebook](../notebooks/01_sales_eda.ipynb) (GitHub'da doğrudan görüntülenir)
- [İndirilebilir HTML raporu](reports/sales-eda.html): dokuz grafik gömülüdür; indirip tarayıcıda açın. [Rapor kapsamı ve yeniden üretme adımları](reports/README.md)

Öne çıkan bulgular (2014–2017, 9.994 sipariş satırı):

- **Genel tablo:** Satış 2,30 milyon $, net kâr 286 bin $, ağırlıklı kâr marjı %12,47.
- **Kategori:** Mobilya en düşük marjlı kategori (%2,49), Teknoloji en yüksek (%17,40). Mobilyada Masalar alt kategorisi net zararda (marj −%8,56). Zararlı mobilya satırlarında medyan indirim %30, kârlı satırlarda %0. Bu bir ilişkidir, indirimin zarara yol açtığını tek başına kanıtlamaz.
- **Bölge:** Merkez bölgenin marjı en düşük (%7,92), Batı'nınki en yüksek (%14,94).
- **Zarar yoğunlaşması:** Toplam brüt zararın %57'si yalnızca 50 ürün grubundan geliyor.
- **Zaman:** 2014'ten 2017'ye satış 484 bin $'dan 733 bin $'a, net kâr 49,5 bin $'dan 93,4 bin $'a çıktı.

## Veri

CSV yerelde `data/Sample - Superstore.csv` konumundadır ve Git'e eklenmez. Kaynak, sürüm ve kullanım koşulları için [veri notları](../data/README.md), kullanılan dosyanın kimliği için [parmak izi](../data/source_manifest.json) bulunur. Kaynak indirme bağlantısı ve yeniden dağıtım izni henüz doğrulanmamıştır.

Tam analiz sözleşmesi: gerekli kimlikler dolu, Row ID benzersiz, Sales pozitif, Quantity pozitif tam sayı, Discount 0–1 aralığında, sayılar sonlu ve Ship Date >= Order Date. Profit negatif veya sıfır olabilir. Tarih metinleri ay/gün/yıl biçimindedir. Eksik satırlar sessizce atılmaz; geçersiz veri hata verir. CSV UTF-8, cp1252 veya Latin-1 olarak okunabilir. Postal Code metin olarak korunur.

## Komut satırı raporları

Komutlar proje kökünden çalıştırılır:

```powershell
python -m src.main
python -m src.main --report category
python -m src.main --report region
python -m src.main --report losses
python -m src.main --report time
python -m src.main --report diagnostics --json
python -m src.main --data "data/Sample - Superstore.csv" --report category --json
```

Varsayılan özet eski hafif CSV okuyucusunu korur: Sales zorunlu, Profit isteğe bağlıdır ve toplamlar Decimal ile hesaplanır. Ayrıntılı raporlar tam veri sözleşmesini doğrular. JSON çıktısı kapsam ve ölçü birimlerini taşır; özetin kesin parasal değerleri metin olarak aktarılır. Yerel analiz komutları verileri dış servise göndermez.

## Notebook

```powershell
python -m notebook
```

Ana çalışma `notebooks/01_sales_eda.ipynb` dosyasıdır. Jupyter proje kökünden veya `notebooks` klasöründen açılabilir. Hesaplama fonksiyonları `src/analysis.py`, okuma ve doğrulama `src/data.py` içindedir. Notebook açıklama, tablo, grafik ve çalıştırma sırasında üretilen sayısal bulguları birleştirir.

Çalışma; veri kalitesi, genel KPI'lar, kategori/alt kategori, bölge, indirim dağılımları, ürün zarar yoğunlaşması, kategori-bölge brüt zararı ve zaman performansını içerir. Dokuz grafik bulunur. Son tanısal bölüm ürün-bölge zarar örtüşmesini, en büyük zarar havuzlarındaki ürünleri ve 2016–2017 kategori marj değişimi ayrıştırmasını içerir.

Bu notebook, 2014–2017 Superstore örnek olayının anlatımını ve belirli segmentlerini korur. Genel hesaplama fonksiyonları farklı doğrulanmış girdileri destekler; notebook'un bütün görsel yerleşimlerinin ve örnek segmentlerinin rastgele bir veri kümesi için otomatik uygun olduğu iddia edilmez. Yeni dönem veya segmentler için anlatım kapsamı ve grafik düzeni ayrıca gözden geçirilir. Kişisel keşif notebook'u ana çalışmaya dahil edilmemiştir.

## Metrik sözleşmesi

- Net kâr: Profit toplamı. Muhasebe maliyet kapsamı bağımsız olarak doğrulanmamıştır.
- Brüt zarar: yalnızca negatif Profit satırlarının pozitif büyüklüğü; muhasebedeki brüt kâr değildir.
- Marj: toplam Profit / toplam Sales × 100. Sıfır payda için sonuç tanımsızdır.
- Ürün: Category + Sub-Category + Product ID + Product Name bileşik anahtarı. İsim çatışmaları otomatik birleştirilmez.
- Top-N payları iç içedir; toplanmaz. Kategori-bölge payı tüm brüt zararı, örtüşme tablosu ise ilgili havuzun zararını payda alır.
- İndirim özetleri satır ağırlıksızdır. Takvim ayı ortalamaları gözlenen yıllık aylık toplamlardan hesaplanır; eksik aylar sıfırla doldurulmaz.
- Marj köprüsü yüzde puan cinsinden betimsel ayrıştırmadır; nedensellik veya tasarruf tahmini değildir.

## Notebook'u doğrulama

```powershell
python tools/verify_notebook.py
python tools/verify_notebook.py --write --html work/sales_eda_review.html
```

Kontrol yerel CSV'yi gerektirir ve CI'da çalışmaz. Notebook'u iki çalışma dizininden temiz kernel ile çalıştırır; metrik uzlaşmalarını ve bölüm bağlantılarını doğrular. `--write`, çalıştırılmış çıktıları yalnızca kontroller başarılı olursa kaydeder.
