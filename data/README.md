# Yerel veri ve kaynağı

Çalışılan veri `Sample - Superstore.csv` dosyasıdır; veri dosyaları Git'e eklenmez. `source_manifest.json`, yerel anlık görüntünün parmak izini, boyutunu ve tarih aralığını kaydeder. Bir özet değeri (hash) dosyanın kimliğini belirler; dosyanın gerçekliğini veya yeniden dağıtım iznini kanıtlamaz.

Orijinal indirme adresi, yayıncı/sürüm ve yeniden dağıtım lisansı bağımsız olarak doğrulanmamıştır. Hiçbir kaynak bağlantısı veya lisans uydurulmamıştır. Bu alanlar manifest dosyasında açıkça "bilinmiyor" olarak kalır ve veri yeniden dağıtılmadan önce belgelenmelidir. Ham müşteri ve sipariş satırları ne depoda ne de sentetik testlerde bulunur.

Tutarların dolar olarak gösterilmesi projenin Superstore kuralını izler; CSV'de bağımsız olarak doğrulanmış bir para birimi veya maliyet kapsamı bilgisi yoktur. Analiz, bir şirketin güncel genel muhasebe sonuçlarını temsil etmez.

Doğrulama; negatif ve sıfır kârlı satırları korur, eksik zorunlu kimlikleri ve geçersiz sayı/tarih değerlerini reddeder ve aynı Product ID'ye ait birden fazla adı bileşik ürün grupları olarak saklar. İş kayıtlarını sessizce tekilleştirmez veya onarmaz. CLI özeti, tam analitik raporlardan bilerek daha dar bir sözleşmeye sahiptir: Sales zorunlu, Profit isteğe bağlıdır.
