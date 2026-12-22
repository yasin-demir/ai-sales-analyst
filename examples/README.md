# Sentetik örnekler

Bu klasördeki bütün kayıtlar uydurulmuş test ve tanıtım verisidir; gerçek müşteri ya da işletme kaydı yoktur.

| Dosya | Ne gösterir? | Eşleme ve istek dosyaları |
|---|---|---|
| `synthetic_sales.csv` | Türkçe biçim: noktalı virgül, ondalık virgül, yüzde indirim, TRY | `synthetic_mapping.json`, `question_lowest_margin.json`, `question_month_comparison.json`, `question_discount_profitability.json`, `question_loss_products.json`, `analysis_filters.json`, `comparison_periods.json` |
| `minimal_sales.csv` | En küçük dosya: tarih, ürün, satış. Kâr analizi bilerek kapalıdır | `minimal_mapping.json` |
| `completed_months_sales.csv` | Son iki tamamlanmış ayın karşılaştırması | `completed_months_mapping.json` |
| `order_change_sales.csv` | Satış farkının sipariş sayısı ve sipariş tutarı payları: Ocak'ta 100 TRY'lik 10 sipariş, Şubat'ta 150 TRY'lik 8 sipariş | `order_change_mapping.json`, `question_sales_change_drivers.json` |
| `pilot_profitability.csv` | Ürün maliyeti, komisyon ve kargo düşülerek ürün kârlılığı | `pilot_profitability_mapping.json`, `pilot_profitability_periods.json` |
| `returns_multi_currency.csv` | Eksi tutarlı iadeler ve iki para birimi | `returns_mapping.json`, `returns_negative_sales_rule.json` |

`resource-limits.json`, API'nin varsayılan sınırlarını gösterir ve `--limits` ile verilir (bkz. [kaynak sınırları](../docs/RESOURCE_LIMITS.md)).

Eşleme dosyaları yalnızca bu örnekler için gözden geçirilmiştir; kendi dosyanız için yenisini hazırlayın. Çalıştırma komutları [genel veri rehberinde](../docs/GENERAL_DATA_GUIDE.md) ve [analitik soru rehberindedir](../docs/ANALYTICAL_QUESTIONS.md). Trendyol dosyası örneği yoktur; testler sentetik Excel dosyalarını çalışırken üretir.
