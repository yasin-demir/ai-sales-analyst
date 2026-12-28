# Belgeler

Belgeler Türkçedir; kod adları ve commit mesajları İngilizcedir.

## Buradan başlayın

| Belge | Ne anlatır? |
|---|---|
| [Mimari](ARCHITECTURE.md) | Bir Türkçe soru cevaba nasıl dönüşür, hangi dosya ne iş yapar |
| [Mimari çizimleri](ARCHITECTURE_DIAGRAMS.md) | Üç çizim: büyük resim, parçalar ve bir sorunun adım adım yolu |
| [API akışı](FIRST_API_FLOW.md) | Yükleme, soru, genel bakış ve silme istekleri; Trendyol uçları |
| [Yol haritası](ROADMAP.md) | Biten aşamalar, alınan kararlar, sıradaki adımlar |
| [Yayın planı](PUBLIC_RELEASE_PLAN.md) | Gerçek kullanıcılara açılmadan önce yapılacaklar |

## Soru ve cevap

| Belge | Ne anlatır? |
|---|---|
| [Model seçimi](MODEL_SELECTION.md) | Hangi model ve sağlayıcı, hangi ölçümle seçildi |
| [Cevap kalıbı](../eval/CEVAP_KALIBI.md) | Cevap metninin kuralları ve örnekleri |
| [Altın cevaplar](../eval/ALTIN_CEVAPLAR.md) | Otomatik ölçülen beş örnek cevap |
| [Analitik sorular](ANALYTICAL_QUESTIONS.md) | Dil modeli olmadan sorulan yapılandırılmış sorular |

## Dosya ve rapor

| Belge | Ne anlatır? |
|---|---|
| [Genel veri rehberi](GENERAL_DATA_GUIDE.md) | CSV ve Excel eşleştirme, biçimler, sipariş ve gider ayarları |
| [Örnek dosyalar](../examples/README.md) | Sentetik örneklerin ne gösterdiği |
| [Test rehberi](../tests/README.md) | Hangi test dosyası neyi denetler |

## Servisin iç işleyişi

| Belge | Ne anlatır? |
|---|---|
| [Oturum ve veri ömrü](OWNERSHIP_AND_LIFECYCLE.md) | Kimlik, sahiplik, süre sonu ve silme |
| [Kaynak sınırları](RESOURCE_LIMITS.md) | Dosya, bellek, kuyruk ve süre sınırları |
| [Hazırlanmış veri hizmeti](PREPARED_DATA_SERVICE.md) | Bir kez hazırlanan verinin tekrar tekrar sorgulanması |
| [Grafik üretimi](RENDERING.md) | Grafikli HTML raporunun ayrı süreçte üretilmesi |
| [Soru sözleşmeleri, sürüm 1](API_CONTRACT_V1.md) | Yapılandırılmış sorguların istek ve yanıt modelleri |
| [Soru işleyicileri](QUESTION_HANDLERS.md) | Yedi analizin koddaki karşılığı |

## Projenin önceki aşamaları

| Belge | Ne anlatır? |
|---|---|
| [Superstore vaka çalışması](SUPERSTORE.md) | Projenin başladığı veri analizi, bulgular ve metrik tanımları |
| [İlk soru akışı](AI_QUESTION_FLOW.md) | `--tools` olmadan çalışan "son iki tamamlanmış ay" akışı |
| [Yerel model rehberi](LOCAL_MODEL_SETUP.md) | Bu ilk akışın anahtarsız, Ollama ile kullanımı |
