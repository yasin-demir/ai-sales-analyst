# Otomatik kontroller

Proje kökünden bütün testler:

```powershell
python -m unittest discover -s tests
```

Testler Superstore CSV'sini değil, açıkça sentetik sipariş satırlarını kullanır. Bütün testler çevrimdışı çalışır ve CI'da özel veri olmadan koşar.

## Türkçe soru akışı (tool calling)

Bu testler `src/sales_tools.py` ve ona bağlı hesap modüllerini, gerçek modeli çağırmadan kontrol eder. Modelin cevabı test içinde sahte olarak verilir.

- `test_sales_tools.py`: `query` şeması, modelin çağrısının doğrulanması (bilinmeyen araç, `enum` dışı değer, eksik zorunlu alan), argument'lere göre hesap fonksiyonunun seçilmesi ve uçtan uca `answer_with_tools`.
- `test_period_resolver.py`: dönem formlarının tarih aralığına çevrilmesi, gelecekteki ve belirsiz dönemler, sorudaki yıl/ay ile modelin yazdığı formun karşılaştırılması.
- `test_query_rank.py`, `test_query_trend_filters.py`, `test_query_ratios.py`, `test_query_breakdown.py`: sıralama, aylık trend, filtreler, oranlar, kırılımlı trend ve gruplu dönem karşılaştırması.
- `test_order_format.py`: dosya ayarındaki sipariş biçimi (`orders`); ayarın doğrulanması ve saklanması, tekrar eden sipariş toplamının bir kez sayılması, satır ve günlük özetle sipariş sayımı, desteklenmeyen dökümlerde dürüst cevap ve terminal bayrakları.
- `test_summary.py`: kısa model özeti ve sayı bekçisi; Türkçe rakam okuma, uydurma/yuvarlanmış rakamın yakalanması, ret nedenleri, modele dosya adı gitmemesi, özetin sohbet geçmişine girmemesi, `--no-summary` ve `SALES_SUMMARY=off`.
- `test_tool_conversation.py`: sohbet hafızası; geçmişin mesajlara çevrilmesi, modele rakam ve dosya adı gitmemesi, son 3 tur sınırı, takip kurallarının yalnızca geçmişle gönderilmesi, takipte yıl/ay kontrolleri ve `ask-ai --tools --interactive`.
- `test_query_sign_change.py`: yalnızca zararda/kârda olanları süzme (`only`) ve gruplu karşılaştırmayı farka göre sıralama (`sort_by`).
- `test_period_sales.py`, `test_period_profit.py`, `test_period_quantity.py`, `test_order_counts.py`: tek dönem toplamları.
- `test_llm_openrouter.py`: OpenRouter isteğinin biçimi ve sağlayıcı ayarları.

Modelin gerçekten doğru argument'leri seçip seçmediği birim testlerle değil, gerçek modele soru soran değerlendirme setiyle ölçülür: `python -m eval` (bkz. README'deki "Model değerlendirmesi" bölümü).

## Cevap metni ve sözleşmesi

- `test_contracts_v2.py`, `test_answer_v2.py`, `test_selection.py`: ikinci sürüm sözleşme; sorgu, sonuç durumu, kapsam ve cevabın yuvaları.
- `test_answer_selection.py`, `test_money_selection.py`: sonuçtan doğru yuvaların seçilmesi (satış, iade, para fişi).
- `test_answer_writer.py`, `test_breakdowns.py`, `test_product_changes.py`: yuvalardan yazılan metin ve düğmeler; Türkçe ekler, aylık kırılım, düşen ve artan ürünler.
- `test_answer_detail_parts.py`: cevabın ayrıntı bölümü.
- `test_late_orders.py`: ekstrenin son 7 gününe değen cevaplardaki uyarı ve iki rakam isteyen sorular.
- `test_answer_package.py`, `test_day_package.py`, `test_insights.py`, `test_presentation.py`: kısa kalıbı olmayan soruların cevabı.
- `test_answer_wording.py`, `test_date_text.py`: yanıltıcı cümleler ve gün önde yazılan tarihler.

## Trendyol dosyaları

Bütün Excel dosyaları test sırasında uydurma satırlarla üretilir.

- `test_trendyol_statement.py`, `test_trendyol_products.py`, `test_trendyol_orders.py`: ekstre, ürün listesi ve sipariş dosyası okuyucuları.
- `test_trendyol_sales_table.py`, `test_trendyol_money.py`, `test_query_money.py`: ekstreden satış ve para tabloları; hakediş, komisyon ve kesintiler.
- `test_trendyol_api.py`, `test_trendyol_questions.py`: dosya yükleme, uyarılar, Türkçe soru ve genel bakış uçları.
- `test_trendyol_synthetic.py`: on binlerce hareketlik bir yılda hız ve tutarlılık. Yavaş Excel okuma testi yalnızca `TRENDYOL_BIG_EXCEL=1` ile çalışır.

## Değerlendirme araçları

`test_eval_runner.py`, `test_eval_judge.py`, `test_golden.py` ve `test_answer_rules.py`, `eval/` klasöründeki ölçüm araçlarını model çağırmadan denetler: yeniden deneme, kalite yargıcı, altın cevaplar ve okunabilirlik kuralları.

## API ve servis

`test_api_flow.py`; yüklemeyi, incelemeyi, gözden geçirilmiş hazırlamayı, aynı anlık görüntü üzerinde iki farklı soruyu, anlamca boş ve yetersiz sonuçları ve silmeyi doğrular. `test_resources.py`; akış hâlinde girdi sınırlarını, depolama ve bellek kotalarını, kuyruk kabulünü ve gerçek süreç sonlandırmayı kapsar. `test_rendering.py`; eşzamanlı kullanıcı raporlarını, aynı süreç içinde sıralı çizimi, stil ve veri yalıtımını, figür ve dosya temizliğini, çizim zaman aşımlarını ve hiç Matplotlib yüklemeyen sayısal uç noktaları kontrol eder. Bkz. [API akışı](../docs/FIRST_API_FLOW.md), [kaynak sınırları](../docs/RESOURCE_LIMITS.md) ve [grafik üretimi](../docs/RENDERING.md).

`test_owned_api.py`; yerel HTTP oturum kimlik doğrulamasını, oturumlar arası bütün veri kümesi işlemlerini, veri kümesi/hazırlama/rapor bağını, süre sonunu, iptali, başlangıçta ve periyodik temizliği, devam eden işlem sırasında silmeyi, depolama hatalarını ve kalıcı silme kayıtlarını sınar. `python tools/verify_local_api.py` ayrıca gerçek bir TCP kabul akışı için geçici bir yerel Uvicorn süreci başlatır ve sonra durdurur. Bkz. `docs/OWNERSHIP_AND_LIFECYCLE.md`.

`test_datasets.py` yönetilen yükleme ve hazırlanmış veri servisini kapsar: yükleme sırasında özet hesaplama ve değiştirilemez kopyalar, ayrı inceleme ve hazırlama, eski cevaplarla birebir uyumluluk, sıcak sorgularda sıfır dosya okuma/normalleştirme/özet hesaplama, sürüm yalıtımı, kalıcı meta veri ve soğuk geri yükleme, eşzamanlılık, başarısız atomik yayın ve yerel Excel girdileri. Servis ve sınırları `docs/PREPARED_DATA_SERVICE.md` içinde anlatılır. `python tools/prepared_data_demo.py` akışın tamamını sentetik veri üzerinde çalıştırır.

## Sözleşmeler ve işleyiciler

`test_question_handler_compatibility.py`, sonuçların ve hataların tamamını `tests/fixtures/question_outputs_before_handlers.json` içinde saklanan 74 sentetik, yeniden düzenleme öncesi senaryoyla karşılaştırır. Rakamlar, durumlar, kayıt ve uyarı sırası ve hata mesajları korunur. Ayrıca verinin değiştirilmediğini, ayrı işleyici yönlendirmesini, ortak filtreleme ve para birimi ayrımını ve erken reddi kontrol eder. Bu anlık görüntü altı işleyici ayrıştırılmadan önce alınmıştır; bir yeniden düzenlemeyi geçirmek için yeniden üretilmemelidir. Bkz. `docs/QUESTION_HANDLERS.md`.

`test_request_types.py`, kütüphanenin doğrudan kullanımında yanlış tip regresyonlarını (`analysis=[]` ve `sort_by=[]` dahil) kapsar. `test_contracts.py`; yedi Pydantic istek/yanıt varyantını, birebir JSON uyumluluğunu, bütün analitik durumları, sonlu ve katı sayıları, tarihleri, bilinmeyen alanları, kaynak ve kalite zarflarını, dosya okumadan önce doğrulamayı, iç çıktı hatalarını ve gerçek CLI dosyalarını kontrol eder. Dışa aktarılmış v1 şemaları modellerle karşılaştırılır. `python tools/export_question_schemas.py --check` şema kontrolünü bağımsız olarak yapar.

## İlk soru akışı (son iki tamamlanmış ay)

Bu akış `test_periods.py` (takvim kuralları), `test_sales_assistant.py` (elle hesaplanmış dosyadan cevaba kontrolleri), `test_intent_ai.py` (sahte bulut sözleşmesi ile CLI kodlama ve çıktı koruması) ve `test_intent_ollama.py` (anahtarsız yerel sözleşme ve CLI entegrasyonu) ile test edilir. `python tools/verify_ai_intents.py`, on dört sentetik soruyu gerçek bir sağlayıcıya sorar: varsayılan OpenAI modu `OPENAI_API_KEY`/`OPENAI_MODEL` ister; `--provider ollama` kimlik bilgisi olmadan çalışan yerel modeli kullanır. Sahte cevaplar, gerçek modelin yorumlama doğruluğunu kanıtlamaz. `test_conversation.py` bu akışın kısa takip komutlarını ve cevap geçmişini denetler. Yerel kabul sonuçları [yerel model rehberindedir](../docs/LOCAL_MODEL_SETUP.md).

## Analiz kütüphanesi

`test_analysis.py` ve ilgili testler; doğrulama hatalarını, kesin ondalıklı özet okumayı, ağırlıklı marjları, ürün kimliğini, brüt/net mutabakatı, zararsız durumları, eksik dönemleri, örtüşme paydalarını, betimleyici marj köprüsünü, verinin değiştirilmemesini ve komut JSON sözleşmelerini kontrol eder.

`test_questions.py`, elle hesaplanmış standart kayıtlarla şunları doğrular: birebir filtreleme, bitiş gününün dahil edilmesi, ağırlıklı marjlar, kapsamın tamamına göre pay paydaları, en az kayıt sayılı sıralama, sıfır ve negatif tabanlar, yüzde puanı değişimleri, eksik dönemler, önceki yıl ve artık yıl sınırları, bağımsız para birimleri, JSON için güvenli sonuç zarfları, verinin değiştirilmemesi, rapor entegrasyonu ve komut/dosya koruması.

## Genel veri ve masaüstü

`test_contribution.py`, giderli pilot dosyasında ürün katkısını ve dönem farkını elle hesaplanmış rakamlarla karşılaştırır. `test_general.py`; gözden geçirilmiş eşlemeleri, Türkçe/İngilizce sütun adı karşılıklarını, belirsiz adları, açık sayı/tarih/yüzde biçimlerini, yerel Excel hücre ve sayfalarını, yeteneğe göre yönlendirmeyi, iadeleri, para birimi ayrımını, yalnızca kalite raporlarını, kaynak dosyanın korunmasını, HTML kaçışını ve CLI çıktı sözleşmelerini kapsar. `test_desktop.py`, Windows'ta gizli pencere oluşturmayı ve inceleme/ayar geçişlerini kontrol eder; diğer sistemlerde atlanır. Gerçek kullanıcı kullanılabilirliği ve tam platformlar arası kabul ayrı yayın görevleridir.

## Gerçek veriyle notebook kontrolü

Gerçek veriyle notebook entegrasyon kontrolü ayrıdır:

```powershell
python tools/verify_notebook.py
```

Bu kontrol yerel CSV'yi gerektirir. Varsayılan olarak desteklenen iki çalışma dizininden temiz bir kernel çalıştırır ve notebook'u yeniden yazmaz. `--write`, çalıştırılmış çıktıları yalnızca kontroller başarılı olduktan sonra kaydeder; `--html PATH` bağımsız bir inceleme dosyası dışa aktarır. Kaynak anlık görüntüsündeki sayısal değerler, evrensel girdi gereksinimi olarak kullanılmaz.
