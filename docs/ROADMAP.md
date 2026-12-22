# Yol haritası

Son güncelleme: 22 Aralık 2026.

## Bugünkü durum

- Trendyol satıcısı iki dosyasını yerel API'ye yükler, Türkçe soru sorar ve genel bakışı alır.
- Diğer CSV ve Excel satış dosyalarına komut satırından Türkçe soru sorulur.
- Web arayüzü ve internette çalışan bir sürüm yoktur.

## Biten aşamalar

| Aşama | Sonuç | Ayrıntı |
|---|---|---|
| Superstore analizi | Notebook, metrik tanımları, doğrulanmış hesap fonksiyonları | [Vaka çalışması](SUPERSTORE.md) |
| Genel veri akışı | Sütun eşleştirme, CSV ve Excel, HTML raporu, masaüstü ekranı | [Genel veri rehberi](GENERAL_DATA_GUIDE.md) |
| Yapılandırılmış sorular | Yedi analiz, filtreler, dönem karşılaştırma | [Analitik sorular](ANALYTICAL_QUESTIONS.md) |
| Yerel API | Oturum, veri sahipliği, süre sonu, kaynak sınırları, grafikli rapor | [API akışı](FIRST_API_FLOW.md) |
| İlk soru akışı | "Son iki tamamlanmış ay" sorusu, OpenAI veya Ollama ile | [İlk soru akışı](AI_QUESTION_FLOW.md) |
| Tek `query` aracı | Serbest Türkçe soru, sohbet, 122 soruluk değerlendirme seti | [Mimari](ARCHITECTURE.md) |
| Yeni cevap kalıbı | Kısa cevap, en fazla bir tablo ya da grafik, düğmeler | [Cevap kalıbı](../eval/CEVAP_KALIBI.md) |
| Trendyol dosyaları | Ekstre ve ürün listesinin tanınması, para ölçüleri, API'de soru ve genel bakış | [Trendyol uçları](FIRST_API_FLOW.md#trendyol-dosyaları) |

## Sıradaki adımlar

1. **Web arayüzü:** yükleme, genel bakış ve soru ekranları. Görünüm kuralları [DESIGN.md](../DESIGN.md) dosyasındadır.
2. **Maliyet girişi ve kâr:** ekstrede ürün maliyeti yok. Satıcı maliyeti girince kâr soruları cevaplanacak.
3. **Kalıcı hesap:** yüklenen veri bugün 24 saatlik oturumla birlikte silinir.
4. **Gerçek kullanıcılar:** önce [yayın planındaki](PUBLIC_RELEASE_PLAN.md) maddeler tamamlanacak.

## Bilinen eksikler

- Tek bir ürün için "sattım ve elime ne geçti" gibi iki rakamlı sorular hâlâ eski, uzun metinle cevaplanıyor.
- Ekstrede müşterinin şehri yok; Trendyol dosyalarıyla şehir soruları cevaplanamıyor.
- Siparişler ekstreye birkaç gün geç geçiyor. Son 7 güne değen cevaplar rakamın artabileceğini söylüyor.
- Değerlendirme setinde bir soru (#68) modelin yanlış araç seçimi yüzünden kalıyor.

## Değişmeyen kararlar

- **Model hesap yapmaz.** Her rakam Python'dan gelir ve bir döneme, filtreye ve kaynağa kadar izlenebilir.
- **Tahmin yok.** Veri yetmiyorsa sistem nedenini söyler. Kayıt olmayan ay sıfır gösterilmez.
- **Satış, iadeler düşülmeden yazılır;** hemen yanında iadelerden sonra kalan tutar verilir.
- **Kâr, maliyet bilinmeden söylenmez.** Trendyol'un ödediği para (hakediş) kâr diye sunulmaz.
- **Kişisel veri alınmaz.** Alıcı adı ve adresi taşıyan sipariş dosyası geri çevrilir.
- **Tahminleme ve fiyat önerisi yok.** Bunlar ayrı bir test dönemi ve daha zengin maliyet ve talep verisi ister.
