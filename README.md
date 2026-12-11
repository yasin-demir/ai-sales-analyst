# AI Sales Analyst

> Belgeler Türkçedir; kod adları ve commit'ler İngilizcedir.

Kendi CSV veya Excel satış dosyanıza Türkçe soru sorup açıklamalı ve doğrulanabilir cevap alan Python projesi. Hedef kullanıcılar, satışlarını tablo olarak dışa aktaran küçük işletmeler ve pazaryeri satıcılarıdır.

**Ana ilke: model seçer, Python hesaplar.** Dil modeli hiçbir hesap yapmaz ve hiçbir rakam üretmez. Sorudan yalnızca hangi ölçünün, hangi dönemin ve hangi kırılımın istendiğini çıkarır. Dosyayı okumak, dönemi tarihe çevirmek, hesaplamak ve cevabı yazmak Python'un işidir.

## Türkçe soru sorma

```powershell
python -m src.cli ask-ai examples/synthetic_sales.csv --config examples/synthetic_mapping.json --reference-date 2026-04-15 --tools --question "En çok kâr eden ürün hangisi?"
```

```
Dosyadaki tüm dönem (2026-01-10 – 2026-03-15; soruda dönem belirtilmediği için) · Ürün sıralaması (Kâr, en yüksekten)

Sıra  Ürün          Kâr
   1  Masa       270 TL
   2  Lamba       80 TL
   3  Sandalye  -150 TL
1 ürün bu dönemde zararda (kârı sıfırın altında).
```

Desteklenen sorular:

- **Ölçüler:** satış, adet, kâr, iade, sipariş sayısı, kâr marjı, ortalama sipariş tutarı, iade oranı
- **Dönemler:** bu ay, geçen ay, "Mart 2025", "18 Kasım", "1–15 Ekim arası", son 7 gün, son 3 ay, yılbaşından beri...
- **Analizler:** iki dönemi karşılaştırma, ürün/kategori/şehir sıralaması, aylık trend, ürün bazında aylık trend, belirli bir ürün/kategori/şehirle sınırlama

**Sohbet:** `--interactive` eklenirse terminal açık kalır ve takip soruları önceki soruya göre anlaşılır: "Kasım'da en çok satan 3 ürün" → "Peki Ekim?" → "Bir de kâra göre sırala" → "Sadece Ankara'da?". Sohbet geçmişi olarak modele son 3 sorunun metni ve modelin seçtiği `query` argümanları gider; önceki cevapların rakamları ve ürün adları geçmişe girmez.

**Kısa özet:** Cevabın başında modelin yazdığı 1-3 cümlelik bir özet, altında Python'un hesapladığı ayrıntılar gösterilir. Özetteki her rakam hesaplanan sonuçta birebir geçmelidir (sayı bekçisi); tek bir rakam tutmazsa özet gösterilmez, yalnızca ayrıntılar kalır.

```powershell
python -m src.cli ask-ai examples/synthetic_sales.csv --config examples/synthetic_mapping.json --reference-date 2026-04-15 --tools --interactive --question "Mart'ta en çok satan ürünler"
```

Dosyanın sipariş biçimi (her satır bir sipariş, günlük sipariş özeti veya her ürün satırında tekrar eden sipariş toplamı) eşleme ayarında saklanır: [sipariş biçimi](docs/GENERAL_DATA_GUIDE.md#sipariş-biçimi-türkçe-soru-akışı).

Dönem eksikse, dosyada olmayan bir ürün veya şehir sorulursa ya da istek desteklenmiyorsa sistem tahmin yürütmez: kullanıcıya sorar veya neyin desteklenmediğini söyler.

`--tools` seçeneği OpenRouter anahtarı ister: `.env.example` dosyasını `.env` olarak kopyalayıp `OPENROUTER_API_KEY` değerini girin. Soru başına maliyet yaklaşık $0.0001'dir; özet açıkken soru başına bir istek daha gider.

**Gizlilik:** Satış dosyası ve dosyanın satırları hiçbir zaman gönderilmez. Araç seçiminde modele yalnızca soru metni (sohbette önceki soruların metni ve seçilen argümanlar) gider. **Sohbet özeti açıksa sorunuz ve hesaplanan toplamlar** (sıralamadaki ürün/kategori adları ve değerleri dahil) da sağlayıcıya gider; dosya adı ve sütun adları gönderilmez. İstekler yalnızca veriyi saklamayan (ZDR) sağlayıcılara gider. Özeti kapatmak için `--no-summary` ekleyin veya `.env` dosyasına `SALES_SUMMARY=off` yazın.

- Sistemin nasıl çalıştığı: [mimari](docs/ARCHITECTURE.md)
- Model ve sağlayıcı seçimi: [model seçimi](docs/MODEL_SELECTION.md)
- Doğruluğun nasıl ölçüldüğü: aşağıdaki [Model değerlendirmesi](#model-değerlendirmesi) bölümü

Türkçe soru akışı şu an komut satırından kullanılır. Yerel API'ye ve bir web arayüzüne bağlanması sonraki aşamadır.

`--tools` verilmezse `ask-ai`, projenin ilk ve dar kapsamlı akışını kullanır: yalnızca "son iki tamamlanmış ay" karşılaştırmasını OpenAI veya yerel Ollama ile yorumlar. `--provider ollama` yerel modeli kullanır; `--provider openai` yalnızca soru metnini OpenAI'ya gönderir. Bkz. [ilk AI akışı](docs/AI_QUESTION_FLOW.md) ve [yerel model rehberi](docs/LOCAL_MODEL_SETUP.md).

## Diğer özellikler

Yerel API: `python -m src.api`. Sunucunun ürettiği oturumlar, veri sahipliği, süre sonu, güvenli silme ve özel JSON rapor indirmeleri [yaşam döngüsü rehberinde](docs/OWNERSHIP_AND_LIFECYCLE.md) açıklanır. API yalnızca `127.0.0.1` üzerinde çalışır.

API hazırlığının ilk paketi: çekirdek tür hataları, altı analiz için kesin Pydantic istek/yanıt modelleri ve dosya sorgusunda çift yönlü doğrulama. Kapsam, uyumluluk ve test komutları [sözleşme rehberinde](docs/API_CONTRACT_V1.md) yer alır.

Hazırlanmış veri hizmeti; yükleme, önizleme, onay, hazırlama ve sürüme bağlı sorgulamayı ayırır. Tekrarlı sorgularda kaynak dosyayı yeniden okumaz. [Hizmet rehberi ve çalıştırılabilir örnek](docs/PREPARED_DATA_SERVICE.md) bulunur.

Proje, soru sormadan da kendi CSV veya Excel satış dosyasından yerel ve açıklamalı analiz raporu üretir. Sütun isimleri Superstore ile aynı olmak zorunda değildir. Satış tutarı temel alandır; diğer analizler mevcut alanlara göre etkinleşir. Raporlar yerelde hesaplanır ve dil modeli ya da API anahtarı gerektirmez.

## Kendi dosyanızla kullanım

Kurulumdan sonra `start_app.cmd` dosyası veya aşağıdaki komut masaüstü akışını açar:

```powershell
python -m src.app
```

**Dosya seç ve raporu aç** düğmesiyle CSV veya Excel dosyanızı seçin. `Sales`, `Satış Tutarı` ve `Net Satış` gibi başlıklar tanındığında **Satış keşfi** açılır. İlk görünüm ürün listesini, satış toplamını ve dosyanın tarih kapsamını gösterir. Grafikler, tam tablolar ve veri kalitesi ayrıntıları rapordaki açılır bölümde bulunur. Belirsizlik olduğunda uygulama ilgili ayarı gösterir. Kaydedilmiş eşleştirmeler, dönem seçimi ve sipariş gideri ayarları **Gelişmiş ayarlar** bölümündedir.

```powershell
python -m src.cli analyze examples/synthetic_sales.csv --config examples/synthetic_mapping.json --output work/demo.html
python -m src.cli inspect kendi_dosyam.csv --template work/taslak.json
```

Örnek dosyalar tamamen sentetiktir. Ayrıntılı eşleştirme, Excel ve veri kuralları [genel veri rehberinde](docs/GENERAL_DATA_GUIDE.md), yaygın kullanıma açılma adımları [yayın planında](docs/PUBLIC_RELEASE_PLAN.md) açıklanır.

Giderli pilot dosyalarında iki dönemin ürün katkısını karşılaştırabilir, farkı siparişlere kadar açabilir ve fiyat veya gider senaryosunu HTML raporunda hesaplayabilirsiniz. [Pilot örneği ve gider kontrolü](docs/GENERAL_DATA_GUIDE.md#pilotta-ürün-kârlılığı).

Alternatif kurulum: `python -m pip install .` çekirdek aracı kurar; `python -m pip install ".[eda]"` notebook araçlarını da ekler. Kurulumdan sonra `sales-analyst` ve `sales-analyst-desktop` komutları bulunur. Bu Python paketidir; bağımsız Windows kurulum programı değildir.

Yerel API yapılandırılmış sorguları oturum sahipliğiyle çalıştırır; Türkçe soru akışı ve sohbet ekranı henüz API'ye bağlanmamıştır.

## Kurulum

Python 3.10+ kullanılır. Doğrulanan mevcut ortam Windows / Python 3.13'tür.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Geniş sürüm aralıkları desteklenen bağımlılıkları belirtir. Aynı Windows/Python 3.13 ortamını kurmak için `requirements-windows.lock.txt` tüm kurulu paketlerin tam sürüm kaydını içerir. Bu kayıt mevcut çalışan geliştirme ortamından üretilmiştir. Çekirdek wheel paketi temiz bir Windows/Python 3.13 ortamına kurulmuştur; çalıştırma sırasında Windows Uygulama Denetimi yeni indirilen pandas DLL dosyasını engellemiştir. Bu nedenle temiz ortamda çalışma doğrulanmış değildir. Paket içeriği ayrıca mevcut çalışan bağımlılıklarla test edilir; tam notebook ortamı kilidinin temiz kurulumu yapılmamıştır. Diğer işletim sistemlerinde platforma özgü paketler nedeniyle `requirements.txt` kullanılır.

## Doğrulama

```powershell
python -m unittest discover -s tests -v
python tools/verify_notebook.py
python tools/verify_notebook.py --write --html work/sales_eda_review.html
python -m pip check
```

Testler sentetik veri kullanır ve [CI](.github/workflows/tests.yml) içinde çalışır. Gerçek CSV gerektiren notebook kontrolü yereldir. Kontrol; iki çalışma dizininden sıfır kernel ile çalıştırmayı, metrik uzlaşmalarını ve bölüm bağlantılarını doğrular.

## Model değerlendirmesi

Birim testler Python hesabını model çağırmadan doğrular. Değerlendirme seti ise soruyu gerçek modele sorar ve sonucu baştan sona kontrol eder. Set 83 Türkçe sorudan oluşur. Gruplar şunlardır: dönem, karşılaştırma, sıralama, trend, filtre, oran, kırılım, süzme, takip ve davranış. Takip sorularında önce bir soru sorulur, ardından aynı sohbette "Peki Ekim?" gibi bir devam sorusu gelir. Her soru için üç şey kontrol edilir:

- Model `query` tool'una doğru argument'leri yazdı mı?
- Sonuçtaki rakam, sabit bir test dosyası üzerinde bağımsız pandas hesabıyla aynı mı?
- Hesap yapılmaması gereken sorularda kullanıcıya soruyor mu?

```powershell
python -m eval
python -m eval --only 39,45
python -m eval --group Oran
python -m eval --model z-ai/glm-5.3-flash --quant fp4
```

Güncel sonuç: varsayılan model `deepseek/deepseek-v4-flash` (yalnızca fp8/bf16 sağlayıcılar) ile 83/83. Bir çalıştırma yaklaşık $0.010 tutar.

- Sorular ve beklenen çağrılar: [eval/cases.py](eval/cases.py)
- Bağımsız hesap: [eval/data.py](eval/data.py)
- Model seçiminin gerekçesi ve karşılaştırma: [docs/MODEL_SELECTION.md](docs/MODEL_SELECTION.md)

Her çalıştırma `eval/reports/` altına HTML ve JSON raporu yazar ve önceki çalıştırmaya göre bozulan ya da düzelen soruları listeler. Set OpenRouter anahtarı ister ve ücretli API çağrısı yaptığı için CI'da çalışmaz. Model, prompt veya `query` şeması değiştiğinde elle çalıştırılır.

## Devam planı

Kararlar ve aşamalar [yol haritasında](docs/ROADMAP.md) yer alır. Türkçe soru akışı komut satırında çalışıyor ve gerçek modelle 83 soruluk değerlendirme setinden geçiyor. Sohbet hafızası (devam soruları) eklendi. Sıradaki adımlar:

1. Cevabın, hesaplanan sonuçtan kısa bir Türkçe özetle anlatılması; özetteki her rakamın sonuçla karşılaştırılması.
2. Türkçe soru akışının yerel API'ye bağlanması ve cevabın biçimine göre grafik seçen bir web arayüzü.
3. Paketleme ve pazaryeri dosyaları (örneğin Trendyol iade raporu) için hazır ayarlar. Trendyol iade raporu şimdilik yalnızca ilk akışta (`--trendyol-returns`) okunur.

Servis yayını yapılmamıştır.


## Filtreli analiz ve soru fonksiyonları

Genel rapor tarih/segment filtrelerini, dönem karşılaştırmasını ve segment kârlılığını destekler. Masaüstü ekranındaki “Analiz kapsamı / dönem karşılaştırması” seçeneği bu kapsamı belirler. Her soru sonucu tarih/kayıt kapsamını, filtreleri, para birimini, paydaları ve uyarıları taşır.

```powershell
python -m src.cli questions
python -m src.cli ask examples/synthetic_sales.csv --config examples/synthetic_mapping.json --request examples/question_lowest_margin.json --output work/answer.json
```

Fonksiyonlar, örnekler ve sonuç sözleşmesi [analitik soru rehberinde](docs/ANALYTICAL_QUESTIONS.md) açıklanır. Yerel FastAPI prototipi hazırlanmış veri üzerinde bu deterministik katmanı kullanır ve yapılandırılmış sorgu alır. Serbest Türkçe sorular için yukarıdaki [Türkçe soru sorma](#türkçe-soru-sorma) bölümüne bakın.

Yerel API için dosya/veri/yanıt kotaları, sınırlı iş kuyruğu ve sonlandırılabilir hesaplama süreleri: [kaynak profili](docs/RESOURCE_LIMITS.md). Örnek yapılandırma `examples/resource-limits.json`; API başlatırken `--limits` ile seçilir.

Yükle → incele → eşleştirmeyi onayla → hazırla → aynı veride iki sorgu → sil kullanım örnekleri: [ilk API akışı](docs/FIRST_API_FLOW.md). Sunucu açıkken etkileşimli endpoint ekranı: `http://127.0.0.1:8000/docs`.

Grafik içeren HTML raporu, `/reports` isteğinde `format: "html"` ile ayrı ve sınırlı bir render işi olarak oluşturulur. Sayısal `/questions` endpoint'i grafik üretmez. [Grafik izolasyonu ve hata temizliği](docs/RENDERING.md).


## Başlangıç: Superstore vaka çalışması

Bu proje, ABD'deki Superstore örnek satış verisi üzerinde yapılan keşifsel bir veri analiziyle başladı. Bugünkü Türkçe soru akışının hesap ve doğrulama temeli (veri sözleşmesi, ağırlıklı marj, brüt zarar, dönem kuralları) bu çalışmada kuruldu. Çalışma tarihî bir vaka olarak korunur; **notebook ve HTML raporu İngilizcedir.**

- [Grafikli notebook](notebooks/01_sales_eda.ipynb) (GitHub'da doğrudan görüntülenir)
- [İndirilebilir HTML raporu](docs/reports/sales-eda.html): dokuz grafik gömülüdür; indirip tarayıcıda açın. [Rapor kapsamı ve yeniden üretme adımları](docs/reports/README.md)

Öne çıkan bulgular (2014–2017, 9.994 sipariş satırı):

- **Genel tablo:** Satış 2,30 milyon $, net kâr 286 bin $, ağırlıklı kâr marjı %12,47.
- **Kategori:** Mobilya en düşük marjlı kategori (%2,49), Teknoloji en yüksek (%17,40). Mobilyada Masalar alt kategorisi net zararda (marj −%8,56). Zararlı mobilya satırlarında medyan indirim %30, kârlı satırlarda %0. Bu bir ilişkidir, indirimin zarara yol açtığını tek başına kanıtlamaz.
- **Bölge:** Merkez bölgenin marjı en düşük (%7,92), Batı'nınki en yüksek (%14,94).
- **Zarar yoğunlaşması:** Toplam brüt zararın %57'si yalnızca 50 ürün grubundan geliyor.
- **Zaman:** 2014'ten 2017'ye satış 484 bin $'dan 733 bin $'a, net kâr 49,5 bin $'dan 93,4 bin $'a çıktı.

### Veri

CSV yerelde `data/Sample - Superstore.csv` konumundadır ve Git'e eklenmez. Kaynak, sürüm ve kullanım koşulları için [veri notları](data/README.md), kullanılan dosyanın kimliği için [parmak izi](data/source_manifest.json) bulunur. Kaynak indirme bağlantısı ve yeniden dağıtım izni henüz doğrulanmamıştır.

Tam analiz sözleşmesi: gerekli kimlikler dolu, Row ID benzersiz, Sales pozitif, Quantity pozitif tam sayı, Discount 0–1 aralığında, sayılar sonlu ve Ship Date >= Order Date. Profit negatif veya sıfır olabilir. Tarih metinleri ay/gün/yıl biçimindedir. Eksik satırlar sessizce atılmaz; geçersiz veri hata verir. CSV UTF-8, cp1252 veya Latin-1 olarak okunabilir. Postal Code metin olarak korunur.

### Komut satırı raporları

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

### Notebook

```powershell
python -m notebook
```

Ana çalışma `notebooks/01_sales_eda.ipynb` dosyasıdır. Jupyter proje kökünden veya `notebooks` klasöründen açılabilir. Hesaplama fonksiyonları `src/analysis.py`, okuma ve doğrulama `src/data.py` içindedir. Notebook açıklama, tablo, grafik ve çalıştırma sırasında üretilen sayısal bulguları birleştirir.

Çalışma; veri kalitesi, genel KPI'lar, kategori/alt kategori, bölge, indirim dağılımları, ürün zarar yoğunlaşması, kategori-bölge brüt zararı ve zaman performansını içerir. Dokuz grafik bulunur. Son tanısal bölüm ürün-bölge zarar örtüşmesini, en büyük zarar havuzlarındaki ürünleri ve 2016–2017 kategori marj değişimi ayrıştırmasını içerir.

Bu notebook, 2014–2017 Superstore örnek olayının anlatımını ve belirli segmentlerini korur. Genel hesaplama fonksiyonları farklı doğrulanmış girdileri destekler; notebook'un bütün görsel yerleşimlerinin ve örnek segmentlerinin rastgele bir veri kümesi için otomatik uygun olduğu iddia edilmez. Yeni dönem veya segmentler için anlatım kapsamı ve grafik düzeni ayrıca gözden geçirilir. Kişisel keşif notebook'u ana çalışmaya dahil edilmemiştir.

### Metrik sözleşmesi

- Net kâr: Profit toplamı. Muhasebe maliyet kapsamı bağımsız olarak doğrulanmamıştır.
- Brüt zarar: yalnızca negatif Profit satırlarının pozitif büyüklüğü; muhasebedeki brüt kâr değildir.
- Marj: toplam Profit / toplam Sales × 100. Sıfır payda için sonuç tanımsızdır.
- Ürün: Category + Sub-Category + Product ID + Product Name bileşik anahtarı. İsim çatışmaları otomatik birleştirilmez.
- Top-N payları iç içedir; toplanmaz. Kategori-bölge payı tüm brüt zararı, örtüşme tablosu ise ilgili havuzun zararını payda alır.
- İndirim özetleri satır ağırlıksızdır. Takvim ayı ortalamaları gözlenen yıllık aylık toplamlardan hesaplanır; eksik aylar sıfırla doldurulmaz.
- Marj köprüsü yüzde puan cinsinden betimsel ayrıştırmadır; nedensellik veya tasarruf tahmini değildir.

## Lisans

[MIT](LICENSE). Kodu kullanabilir, değiştirebilir ve dağıtabilirsiniz; telif ve lisans notunun korunması yeterlidir. Lisans yalnızca kodu kapsar; Superstore verisinin dağıtım hakları ayrıdır (bkz. [veri notları](data/README.md)).
