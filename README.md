# AI Sales Analyst

[![Testler](https://github.com/yasin-demir/ai-sales-analyst/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/yasin-demir/ai-sales-analyst/actions/workflows/tests.yml) [![Lisans: MIT](https://img.shields.io/badge/lisans-MIT-blue.svg)](LICENSE)

> Belgeler Türkçedir; kod adları ve commit'ler İngilizcedir.

Satış dosyanıza Türkçe soru sorup kısa ve doğrulanabilir cevap aldığınız Python projesi. Trendyol satıcıları cari hesap ekstresini ve ürün listesini yükler; başka CSV ve Excel satış dosyaları da okunur.

## Bu proje nasıl ortaya çıktı?

Veri analizi öğrenmek istiyordum. Hazır bir satış dosyası bulup inceledim, grafikler çizdim, sonuçları yorumladım. Proje o zaman yalnızca bir alıştırmaydı.

Sonra bir gün e-ticaret yapan amcamla oturuyorduk. İşini ve yaşadığı sorunları anlattı. Dinlerken aklıma şu geldi: Satış verisi zaten elinde. Peki neden dosyasına, bana anlatır gibi soru soramasın? "Geçen ay ne kadar sattım?", "En çok hangi ürün iade geldi?"

Alıştırma o gün gerçek bir projeye dönüştü.

En önemli kararım şu oldu: Dil modelleri soruyu iyi anlıyor ama rakam uydurabiliyor. İnsan işini uydurma bir rakama göre yönetemez. Bu yüzden **model yalnızca hangi hesabın istendiğini seçiyor, hesabı Python yapıyor.**

Gerçek verilerle deneyince örnek dosyalarda hiç görmediğim sorunlar çıktı. Örneğin siparişler ekstreye birkaç gün geç geçiyor, bu yüzden "dün" olduğundan zayıf görünüyordu. Şimdi cevap, o günün rakamının henüz eksik olabileceğini söylüyor.

## Nasıl çalışır?

**Model seçer, Python hesaplar.**

1. Dil modeli sorudan yalnızca hangi ölçünün, hangi dönemin ve hangi kırılımın istendiğini çıkarır.
2. Python dönemi gerçek tarihlere çevirir, dosyayı okur ve hesaplar.
3. Cevabın metnini, tablosunu ve grafiğinin rakamlarını da Python yazar.

Örnek: Ayşe adında bir satıcı "Ekimde elime ne kadar geçti?" diye soruyor (rakam örnektir; telefon ekranı henüz yazılmadı).

```mermaid
flowchart TB
    ask["<b>1 · Ayşe'nin telefonu</b><br/>Ayşe soruyu yazar"]
    subgraph checkrow[" "]
        direction LR
        check["<b>2 · Bizim sunucu</b><br/>Token geçerli mi, bakar"] -.- sessions[("Oturumlar")]
    end
    choose["<b>3 · Model servisi</b><br/>Gerekli hesabı seçer"]
    subgraph calcrow[" "]
        direction LR
        calc["<b>4 · Bizim sunucu</b><br/>Seçimi doğrular, hesaplar"] -.- rows[("Ayşe'nin satırları")]
    end
    show["<b>5 · Ayşe'nin telefonu</b><br/>Ayşe cevabı görür"]

    ask -->|"soru + token"| checkrow
    checkrow -->|"soru + tool şeması"| choose
    choose -->|"seçim: hakediş, ekim (tool call)"| calcrow
    calcrow -->|"cevap: 60.000 TL"| show

    classDef person fill:#efefef,stroke:#5e5e5e,color:#2c2c2c
    classDef ours fill:#e1f5ee,stroke:#0f6e56,color:#04342c
    classDef external fill:#eeedfe,stroke:#534ab7,color:#26215c
    class ask,show person
    class check,calc,sessions,rows ours
    class choose external
    style checkrow fill:#f7fbf9,stroke:#b9d9cd
    style calcrow fill:#f7fbf9,stroke:#b9d9cd
```

[Diğer çizimler](docs/ARCHITECTURE_DIAGRAMS.md): büyük resim ve parçalar.

Dosyanın satırları modele hiçbir zaman gönderilmez. Dönem eksikse ya da dosyada olmayan bir ürün sorulursa sistem tahmin yürütmez, kullanıcıya sorar. Ayrıntısı [mimari belgesinde](docs/ARCHITECTURE.md).

## Kurulum

Python 3.13 veya üstü gerekir.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Türkçe sorular için bir OpenRouter anahtarı gerekir: `.env.example` dosyasını `.env` olarak kopyalayıp `OPENROUTER_API_KEY` değerini girin. Raporlar ve Trendyol genel bakışı anahtarsız çalışır.

Geliştirme Windows ve Python 3.13 üzerinde yapılır; o ortamın tam sürüm kaydı `requirements-windows.lock.txt` dosyasındadır.

## Trendyol dosyalarıyla kullanım

Yerel API iki dosyayı alır: **cari hesap ekstresi** ve **ürün listesi**. Sütun eşleştirmek gerekmez; dosyalar başlıklarından tanınır.

- **Sorular:** satış, sipariş, iade, hakediş (Trendyol'dan alınacak para), komisyon, kargo ve diğer kesintiler.
- **Genel bakış:** satış, iadelerden sonra kalan, hakediş, kesinti oranı, aylık satış ve en çok satanlar.
- **Kontroller:** ekstrenin toplamı hesaplanan tablolarla karşılaştırılır, tanınmayan satırlar kullanıcıya söylenir.
- **Sınırlar:** ekstrede ürün maliyeti ve müşterinin şehri yok; bu yüzden kâr ve şehir soruları cevaplanmaz, nedeni yazılır.

API'yi `python -m src.api` başlatır; yalnızca kendi bilgisayarınızda (`127.0.0.1`) çalışır. Sunucu açıkken istekler `http://127.0.0.1:8000/docs` adresinden denenebilir. İstekler ve cevap alanları [ilk API akışında](docs/FIRST_API_FLOW.md#trendyol-dosyaları) anlatılır. Web arayüzünün ilk parçası soru ekranıdır (`http://127.0.0.1:8000/`); dosya yükleme ekranı henüz yok. Ekranı uydurma verili bir mağazayla denemek için: `python -m tools.question_screen`.

## Komut satırından soru sorma

```powershell
python -m src.cli ask-ai examples/synthetic_sales.csv --config examples/synthetic_mapping.json --reference-date 2026-04-15 --tools --question "En çok kâr eden ürün hangisi?"
```

```
10 Ocak 2026 – 15 Mart 2026'da en çok kâr getiren ürününüz:
1. Masa 270 TL
Sandalye 10 Ocak 2026 – 15 Mart 2026'da size 150 TL zarar ettirdi.
```

Desteklenen sorular:

- **Ölçüler:** satış, adet, kâr, iade, sipariş sayısı, kâr marjı, ortalama sipariş tutarı, iade oranı
- **Dönemler:** bu ay, geçen ay, "Mart 2025", "18 Kasım", "1–15 Ekim arası", son 7 gün, son 3 ay, yılbaşından beri...
- **Analizler:** iki dönemi karşılaştırma, ürün/kategori/şehir sıralaması, aylık trend, ürün bazında aylık trend, belirli bir ürün/kategori/şehirle sınırlama

**Sohbet:** `--interactive` eklenirse terminal açık kalır ve takip soruları önceki soruya göre anlaşılır: "Kasım'da en çok satan 3 ürün" → "Peki Ekim?" → "Bir de kâra göre sırala" → "Sadece Ankara'da?". Sohbet geçmişi olarak modele son 3 sorunun metni ve modelin seçtiği `query` argümanları gider; önceki cevapların rakamları ve ürün adları geçmişe girmez.

**Kısa özet:** Soruların çoğunun cevabını doğrudan Python yazar. Kısa kalıbı henüz olmayan sorularda modele hesaplanan sonuçtan 1-3 cümlelik bir özet yazdırılabilir. Özetteki her rakam hesaplanan sonuçta birebir geçmelidir (sayı bekçisi); tek bir rakam tutmazsa özet gösterilmez.

```powershell
python -m src.cli ask-ai examples/synthetic_sales.csv --config examples/synthetic_mapping.json --reference-date 2026-04-15 --tools --interactive --question "Mart'ta en çok satan ürünler"
```

Dosyanın sipariş biçimi (her satır bir sipariş, günlük sipariş özeti veya her ürün satırında tekrar eden sipariş toplamı) eşleme ayarında saklanır: [sipariş biçimi](docs/GENERAL_DATA_GUIDE.md#sipariş-biçimi-türkçe-soru-akışı).

Soru başına maliyet yaklaşık $0.0001'dir; özet yazılan sorularda bir istek daha gider.

**Gizlilik:** Satış dosyası ve dosyanın satırları hiçbir zaman gönderilmez. Araç seçiminde modele yalnızca soru metni (sohbette önceki soruların metni ve seçilen argümanlar) gider. **Komut satırında özet yazılan sorularda sorunuz ve hesaplanan toplamlar** (sıralamadaki ürün/kategori adları ve değerleri dahil) da sağlayıcıya gider; dosya adı ve sütun adları gönderilmez. İstekler yalnızca veriyi saklamayan (ZDR) sağlayıcılara gider. Özeti kapatmak için `--no-summary` ekleyin veya `.env` dosyasına `SALES_SUMMARY=off` yazın. Trendyol API'sinde özet yoktur: hesaplanan rakamlar modele gitmez.

`--tools` verilmezse `ask-ai`, projenin ilk ve dar kapsamlı akışını kullanır (OpenAI veya yerel Ollama). Bkz. [ilk soru akışı](docs/AI_QUESTION_FLOW.md) ve [yerel model rehberi](docs/LOCAL_MODEL_SETUP.md).

## Soru sormadan rapor

Proje, CSV veya Excel satış dosyasından açıklamalı bir HTML raporu da üretir. Rapor bilgisayarınızda hesaplanır; dil modeli ve anahtar gerekmez.

**Masaüstü ekranı:** `start_app.cmd` dosyası ya da `python -m src.app`. Dosyanızı seçin; `Satış Tutarı` veya `Net Satış` gibi başlıklar tanınırsa rapor açılır, belirsizlik varsa ilgili ayar gösterilir.

**Komut satırı:**

```powershell
python -m src.cli analyze examples/synthetic_sales.csv --config examples/synthetic_mapping.json --output work/demo.html
python -m src.cli inspect kendi_dosyam.csv --template work/taslak.json
```

Satış tutarı zorunludur; diğer analizler dosyadaki alanlara göre açılır. Sütun eşleştirme, dönem karşılaştırma ve gider ayarları [genel veri rehberinde](docs/GENERAL_DATA_GUIDE.md), yapılandırılmış sorular [analitik soru rehberinde](docs/ANALYTICAL_QUESTIONS.md) anlatılır.

## Testler

```powershell
python -m unittest discover -s tests
```

Testler sentetik veri kullanır, modele istek göndermez ve [CI](.github/workflows/tests.yml) içinde çalışır. Hangi dosyanın neyi denetlediği [test rehberindedir](tests/README.md).

## Model değerlendirmesi

Birim testler Python hesabını model çağırmadan doğrular. Değerlendirme seti ise soruyu gerçek modele sorar ve sonucu baştan sona kontrol eder. Set 122 Türkçe sorudan oluşur. Gruplar şunlardır: dönem, karşılaştırma, sıralama, trend, filtre, oran, kırılım, süzme, takip, para ve davranış. Takip sorularında önce bir soru sorulur, ardından aynı sohbette "Peki Ekim?" gibi bir devam sorusu gelir. Her soru için üç şey kontrol edilir:

- Model `query` tool'una doğru argument'leri yazdı mı?
- Sonuçtaki rakam, sabit bir test dosyası üzerinde bağımsız pandas hesabıyla aynı mı?
- Hesap yapılmaması gereken sorularda kullanıcıya soruyor mu?

```powershell
python -m eval --present --summary
python -m eval --only 39,45
python -m eval --group Oran
```

Güncel sonuç: varsayılan model `deepseek/deepseek-v4-flash` (yalnızca fp8/bf16 sağlayıcılar) ile 121/122 (22 Aralık 2026). Kalan soruda model istenen kırılımı atlayıp dönem soruyor; yanlış rakam üretmiyor. Bir çalıştırma yaklaşık $0.014 tutar.

- Sorular ve beklenen çağrılar: [eval/cases.py](eval/cases.py)
- Bağımsız hesap: [eval/data.py](eval/data.py)
- Model seçiminin gerekçesi ve karşılaştırma: [docs/MODEL_SELECTION.md](docs/MODEL_SELECTION.md)

Her çalıştırma `eval/reports/` altına HTML ve JSON raporu yazar ve önceki çalıştırmaya göre bozulan ya da düzelen soruları listeler. Set OpenRouter anahtarı ister ve ücretli API çağrısı yaptığı için CI'da çalışmaz. Model, prompt veya `query` şeması değiştiğinde elle çalıştırılır.

## Devam planı

Türkçe sorular komut satırında ve Trendyol dosyaları için yerel API'de çalışıyor. Sıradaki adımlar:

1. Yükleme, genel bakış ve soru ekranları olan bir web arayüzü.
2. Trendyol satıcısının ürün maliyetini girmesi ve kâr sorularının cevaplanması.
3. Kalıcı hesap: şu an yüklenen veri 24 saatlik oturum boyunca durur.

Biten aşamalar ve alınan kararlar [yol haritasında](docs/ROADMAP.md), gerçek kullanıcılara açılmadan önce yapılacaklar [yayın planında](docs/PUBLIC_RELEASE_PLAN.md). Proje henüz internette yayında değildir.

## Belgeler

Bütün rehberlerin listesi: [docs/README.md](docs/README.md). Katkı vermek için: [CONTRIBUTING.md](CONTRIBUTING.md).

## Başlangıç: Superstore vaka çalışması

Proje, ABD'deki Superstore örnek satış verisinin keşifsel analiziyle başladı. Bugünkü hesap ve doğrulama temeli o çalışmada kuruldu. [Grafikli notebook](notebooks/01_sales_eda.ipynb) (İngilizce) GitHub'da görüntülenir; bulgular ve yöntem [vaka çalışması belgesindedir](docs/SUPERSTORE.md).

## Lisans

[MIT](LICENSE). Kodu kullanabilir, değiştirebilir ve dağıtabilirsiniz; telif ve lisans notunun korunması yeterlidir. Lisans yalnızca kodu kapsar; Superstore verisinin dağıtım hakları ayrıdır (bkz. [veri notları](data/README.md)).
