# Analitik sorular ve sonuç sözleşmesi

Sürüm 1 Pydantic istek/yanıt modelleri `src/contracts.py` içindedir. Dosya köprüsü istekleri girdi okunmadan önce, üretilen yanıtları da döndürmeden önce doğrular. Bkz. [sözleşme rehberi](API_CONTRACT_V1.md) ve `docs/schemas/` altındaki dışa aktarılmış JSON şemaları. [Yerel HTTP prototipi](OWNERSHIP_AND_LIFECYCLE.md) aynı sözleşmeleri hazırlanmış veri kümeleri ve doğrulanmış oturum sahipliğiyle kullanır.

`src/questions.py` içindeki fonksiyonlar, genel içe aktarıcının ürettiği standart ve doğrulanmış alanlar üzerinde çalışır. Doğal dildeki niyeti tahmin etmez, kârı satıştan türetmez, para birimlerini birleştirmez ve üretilmiş kod çalıştırmaz. Yerel FastAPI katmanı bu fonksiyonları kimliği doğrulanmış, hazırlanmış veri sorguları üzerinden çağırır. İsteğe bağlı bir CLI doğal dil bağdaştırıcısı da bunları dar kapsamlı "son iki tamamlanmış ay" senaryosu için kullanır; bkz. [AI soru akışı](AI_QUESTION_FLOW.md).

## Desteklenen sorular

| Kullanıcının sorusu | Herkese açık fonksiyon / niyet | Önemli gereksinimler |
|---|---|---|
| Bu tarih/segment kapsamında satış, kâr ve marj nedir? | `summarize_sales` / `summary` | satış; kâr ve sipariş kimlikleri yalnızca varsa |
| Hangi bölge/kategori/ürünün marjı en düşük veya zararı en yüksek? | `rank_segments` / `segment_performance` | açık gruplama; kârlılık/zarar metrikleri için kâr |
| Satış, kâr ve marj iki dönem arasında nasıl değişti? | `compare_periods` / `period_comparison` | açık, örtüşmeyen taban/güncel aralıklar ve tarih |
| Bir ay/yıl önceki dönemle veya önceki yılla nasıl karşılaştırılır? | `compare_previous_period`, `previous_period_bounds` | açık YYYY-MM veya YYYY etiketi; M/Y sıklığı |
| Aylık satış/kâr/brüt zarar örüntüsü nasıl? | `monthly_trend` | tarih ve satış; kâr isteğe bağlı |
| Brüt zarara en çok hangi ürünler katkıda bulunuyor? | `rank_product_losses` / `loss_concentration` | kâr ve bir ürün kimliği/etiketi |
| İndirim dağılımları kâr sonucuna göre nasıl farklılaşıyor? | `compare_discounts` / `discount_comparison` | indirim ve kâr |
| Ağırlıklı kâr marjı indirim aralıklarına göre nasıl değişiyor? | `discount_profitability` | satış, kâr ve normalleştirilmiş indirim |

`discount_profitability` her kaydı sabit bir aralığa yerleştirir: tam olarak %0, ardından >%0–10, >%10–20 ve bu şekilde >%90–100'e kadar. Her aralık için kayıt sayısını, satışı, kârı, brüt zararı, zararlı kayıt oranını ve ağırlıklı marjı (`sum(profit) / sum(sales) * 100`) raporlar. Aralığın satışı pozitif değilse marj tanımsızdır. Aralıklar betimleyicidir; indirimlerin kâr değişimine neden olduğunu göstermez. Düşük hacimli aralıkların temkinli yorumlanabilmesi için kayıt sayıları görünür kalır. Mevcut `discount_comparison` farklı bir soruyu cevaplar: zararlı, pozitif kârlı ve başa baş kayıtlar arasında indirim dağılımlarını karşılaştırır.

Dönem karşılaştırmaları, iki dönemde de sipariş kimlikleri eksiksizse satış değişiminin ayrıştırmasını da içerir. Sipariş sayıları `N0`, `N1` ve ortalama sipariş tutarları `A0`, `A1` ile simetrik yöntem sipariş etkisini `(N1 - N0) * (A0 + A1) / 2`, sipariş tutarı etkisini de `(A1 - A0) * (N0 + N1) / 2` olarak hesaplar. İki katkının toplamı gözlenen satış değişimine eşittir. Bu bir aritmetik ayrıştırmadır, nedensel bir açıklama değildir. Sipariş kimlikleri eksiksiz değilse normal dönem karşılaştırması yine çalışır ve ayrıştırmanın neden hesaplanamadığını açıklar.

`apply_filters`, YYYY-MM-DD biçiminde başlangıç ve bitiş günlerini dahil eden takvim günü sınırlarını ve kategori, bölge, ürün kimliği/adı, sipariş kimliği ve para biriminde birebir üyeliği destekler. Seçilen veriyi kopyalar ve kaynağı değiştirmez. Saat dilimi içeren zaman damgalarında takvim günü analizinden önce iş yerinin saat dilimine dönüştürme yapılmalıdır. İstenen ama bulunmayan alanlar, uydurulmuş değerler değil, açıkça "kullanılamaz" sonuçlardır. Hiçbir satırın eşleşmemesi, sıfır satışlık bir gözlem değil, boş bir seçimdir.

## Ortak sonuç yapısı

Her herkese açık soru sonucunda `schema_version`, `analysis`, `question`, `status` ve para birimine göre ayrılmış `results` bulunur. Her para birimi sonucunda `scope`, `filters`, `units`, `metrics`, `records`, `warnings` ve `definitions` bulunur. Kapsam; girdi ve seçilen satır sayılarını, gözlenen tarihleri ve istenen tarih sınırlarını kaydeder. Dosya düzeyindeki cevaplar ayrıca kaynak dosyayı ve parmak izini, veri kalitesini, ham satır sayısını ve açıkça dışarıda bırakılan kayıt sayısını içerir.

Sonuçlar JSON için güvenlidir: tanımsız değerler NaN/Infinity yerine null olur. Durumlar şunları birbirinden ayırır: ok, kısmi para birimi kullanılabilirliği, boş seçim, boş sıralama, kullanılamayan alanlar, yetersiz dönem verisi ve içe aktarmada needs_attention. Geçersiz istek sözdizimi veya parametreleri açık bir ValueError yükseltir. Para birimleri arasında toplanmış bir parasal sonuç yoktur.

## Sıralama ve payda kuralları

Alanlar izin verdiğinde segment metrikleri şunları içerir: işaretli satış, net kâr, pozitif satırların kârı, brüt zarar, kayıt sayısı, zararlı kayıt sayısı/oranı, ağırlıklı marj, satış payı ve brüt zarar payı. Desteklenen sıralama metrikleri bu standart adları kullanır. Marj varsayılan olarak artan, diğer metrikler azalan sırada sıralanır. `limit` ve `min_records` gösterimi ve sıralamayı sınırlar, paydayı değil. Kapsamın tamamına ait toplamlar metriklerde kalır. Marja göre sıralamada tanımsız marjlar dışarıda bırakılır; tanımlı başka bir ölçüye göre sıralamada görünür kalır.

Brüt zarar payları, gösterim sınırı nedeniyle gizlenen gruplar dahil, aynı para birimindeki seçilen brüt zararın tamamını kullanır. Pozitif olmayan işaretli satışta satış payı ve marj tanımsızdır. Bir ürünün zararlı kayıtları olabilir ama net olarak kârlı kalabilir. Brüt zarar tutarı bir tasarruf tahmini değildir. Sipariş sayıları ve ortalama sipariş tutarları seçilen kayıtlara aittir ve filtrelerden sonra bir siparişin yalnızca bir kısmını içerebilir.

## Dönem karşılaştırma kuralları

Taban dönem, güncel dönem başlamadan bitmelidir. Dönem karşılaştırmasında ek genel tarih sınırları reddedilir, böylece iki aralıktan biri sessizce kırpılamaz; segment filtreleri desteklenir. Satış, kâr, brüt zarar, sayılar ve ortalama sipariş tutarı için mutlak değişim verilir; göreli yüzde yalnızca taban pozitifse verilir. Sıfır ya da negatif tabanın göreli büyüme oranı yoktur. Marj değişimleri göreli yüzde değil, yüzde puanıdır.

Hiç gözlem olmayan bir dönem sıfır toplam değil, insufficient_data üretir. Farklı takvim uzunlukları işaretlenir. Gözlenen işlem tarihleri istenen sınırlara ulaşmıyorsa bu işaretlenir; iki sınıra da ulaşılması bile tek başına verinin eksiksiz olduğunu kanıtlamaz. İş günü, maruz kalma, nedensellik veya mevsimsellik düzeltmesi yapılmaz. Aylık trend özetlerinde eksik aylar eksik olarak kalır.

## Komut örnekleri

```powershell
python -m src.cli questions
python -m src.cli ask examples/synthetic_sales.csv --config examples/synthetic_mapping.json --request examples/question_lowest_margin.json --output work/lowest_margin.json
python -m src.cli ask examples/synthetic_sales.csv --config examples/synthetic_mapping.json --request examples/question_month_comparison.json --output work/month_comparison.json
python -m src.cli ask examples/synthetic_sales.csv --config examples/synthetic_mapping.json --request examples/question_discount_profitability.json --output work/discount_profitability.json
python -m src.cli ask examples/order_change_sales.csv --config examples/order_change_mapping.json --request examples/question_sales_change_drivers.json --output work/sales_change_drivers.json
python -m src.cli analyze examples/synthetic_sales.csv --config examples/synthetic_mapping.json --filters examples/analysis_filters.json --comparison examples/comparison_periods.json --output work/scoped_report.html --json-output work/scoped_report.json
```

Üç istek örneği ve bütün örnek satış satırları sentetiktir. İstek çıktısı; isteğin, ayarların, filtrelerin, karşılaştırmanın veya kaynak dosyanın üzerine yazılamaz. `ask` komutu kullanılamayan veya yetersiz veri için 2 çıkış kodu döndürür; boş seçimler ve sıralamalar geçerli, açık cevaplardır. Yerel masaüstü uygulaması isteğe bağlı bir analiz kapsamı/dönem penceresi sunar. İçe aktarma ayarları ile analitik kapsam ayrı kavramlardır.

## Sonraki sınır

Bu sürüm, API'den önce gereken sorgu fonksiyonlarını ve rapor entegrasyonunu tamamlar. FastAPI uç noktaları `answer_file_question` fonksiyonunu veya saf soru fonksiyonlarını çağırabilir, aynı istek alanlarını doğrulayabilir ve aynı sonuç sözleşmesini döndürebilir. Bu adım için rastgele doğal dil yorumlaması veya modelin ürettiği aritmetik gerekmez.
