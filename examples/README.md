# Sentetik örnekler

Bu klasördeki bütün kayıtlar açıkça uydurulmuş test ve tanıtım verisidir; gerçek müşteri kayıtları veya gerçek iş kanıtı değildir.

- **Yerelleştirilmiş örnek** (`synthetic_sales.csv`): noktalı virgülle ayrılmış alanlar, ondalık virgül, nokta ile binlik ayırıcı, yüzde olarak indirimler ve TRY kullanır.
- **En küçük örnek** (`minimal_sales.csv`): yalnızca tarih, ürün ve satış tutarı içerir. Bu yüzden kâr/zarar analizi bilerek kullanılamaz.
- **Eşlemeler:** Örnek eşleme dosyaları yalnızca bu örnek dosyalar için gözden geçirilmiştir.
- **İndirim kârlılığı:** `question_discount_profitability.json`, indirim aralığına göre ağırlıklı marj için yapılandırılmış isteği gösterir. `synthetic_sales.csv` ve `synthetic_mapping.json` ile çalıştırılır.
- **Satış değişiminin kaynakları:** `order_change_sales.csv`, dönemler arası satış değişiminin ayrıştırılmasını gösterir: Ocak'ta 100 TRY'lik 10 sipariş, Şubat'ta 150 TRY'lik 8 sipariş. `question_sales_change_drivers.json` bu örneğin isteği, `order_change_mapping.json` da gözden geçirilmiş alan eşlemesidir.
