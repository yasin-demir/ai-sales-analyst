# Kararlar ve teslim aşamaları

## Ayrı ve sınırlandırılmış grafik üretimi

Sayısal sorular ve varsayılan JSON raporları Matplotlib yüklemez. İsteğe bağlı HTML raporları, mevcut kabul/bellek/depolama bütçeleri içinde, sonlandırılabilir ayrı bir çizim sürecinde çalışır. Agg başlatma, süreç genelinde çizim kilidi, sahiplenilmiş figürler, stil geri yükleme ve hata sonrası temizlik mevcut yerel grafik üreticisini de kapsar. Eşzamanlı kullanıcı rapor istekleri ve aynı süreç içindeki çizim ayrı ayrı test edilir. Bkz. [grafik üretimi](RENDERING.md).

## İlk API akışının kabulü

İlk uç noktalar şunları destekler: yükleme; durum, önizleme ve doğrulanmış alanların birlikte döndürülmesi; onaylanmış ayarlardan hazırlama; yapılandırılmış sorular ve silme. Hazırlanmış tek bir anlık görüntü iki farklı sorguda yeniden kullanılır. Boş seçim ve yetersiz dönem verisi, mevcut durum ve uyarılarıyla birlikte HTTP 200 analitik sonuç olarak kalır. Entegrasyon senaryoları yanıtların tamamını belirlenimci dosya köprüsüyle karşılaştırır. Gerçek bir TCP duman testi de özet ve aylık sorguları ve silmeyi kontrol eder. Bkz. [ilk API akışı](FIRST_API_FLOW.md).

## Servis paketi 4: yerel oturum sahipliği ve yaşam döngüsü

Yalnızca yerel bilgisayarda (loopback) çalışan bir FastAPI prototipi, sahipliği sunucunun verdiği ve doğruladığı Bearer oturumlarından türetir. Veri kümesi kimliği tek başına erişim vermez. Kaynak, sorgu, rapor ve silme işlemleri sahibine göre sınırlandırılır. Sabit süre sonu, iptal, kalıcı silme günlüğü, başlangıçta ve periyodik temizlik ve devam eden işlemler için kiralama mekanizması uygulanmıştır. Her depo, işletim sistemi kilidiyle korunan tek bir API sürecine aittir. Bkz. [sahiplik ve yaşam döngüsü](OWNERSHIP_AND_LIFECYCLE.md). Çalıştırma ve kaynak kotaları ile sıralı grafik üretimi sahiplenilmiş serviste uygulanmıştır; bkz. [kaynak profili](RESOURCE_LIMITS.md) ve [grafik üretimi](RENDERING.md).

## Servis paketi 3: yönetilen yüklemeler ve hazırlanmış anlık görüntüler

`DatasetService`; yükleme, önizleme, eşleme onayı, hazırlama ve sabitlenmiş sorguları birbirinden ayırır. Kaynak baytlar salt okunur olarak kopyalanır; SHA-256 özeti yükleme sırasında hesaplanır. Atomik meta veri, onaylanmış ayarları ve hazırlama geçmişini korur. Hazırlanmış tablolar; kaynak, ayar ve içe aktarıcı sürümüyle tanımlanan, bellekte tutulan özel anlık görüntülerdir. Sıcak sorgular kaynak dosyayı okumaz, yeniden normalleştirme veya özet hesaplama yapmaz. Yeniden başlatmadan sonra soğuk tablo bir kez geri yüklenir. Bkz. [hazırlanmış veri servisi](PREPARED_DATA_SERVICE.md). Paket 4, HTTP sahiplik ve yaşam döngüsü sınırını ekler; sahiplenilmiş servis ayrıca yapılandırılabilir kaynak kotaları uygular.

## Servis paketi 2: ayrı analitik işleyiciler

`run_question` artık altı ayrı özel işleyiciye yönlendirir. Doğrulama, filtreleme, para birimi ayrımı, zarflar ve genel durum ortak kalır. Ayrıştırmadan önce kaydedilen yetmiş dört sentetik senaryo, uyarı sırası ve hatalar dahil, yeniden düzenlenmiş çıktılarla birebir eşleşir. Verinin değiştirilmediği ve yönlendirme sınırları test edilir. Test paketinin tamamı (171 test) geçer ve v1 şema kontrolleri tutarlıdır. Bkz. [işleyici sorumlulukları ve uyumluluk](QUESTION_HANDLERS.md).

## Servis paketi 1: katı sözleşmeler ve istek tipleri

Kütüphanenin doğrudan kullanımında görülen "unhashable type" hataları regresyon testleriyle kapsanır ve kontrollü bir ValueError'a dönüştürülür. Altı Pydantic v2 istek/yanıt varyantı ve tiplendirilmiş bir dosya/kalite zarfı, dosya köprüsünü giriş ve çıkışta doğrular. Sürüm 1 JSON şemaları dışa aktarılır ve kontrol edilir; mevcut yanıt JSON'u korunur. Bkz. [sözleşme rehberi](API_CONTRACT_V1.md). Sonraki paketler işleyicileri, hazırlanmış veriyi ve yerel HTTP sahiplik sınırını ekler. Tam çalıştırma kotaları ve grafik eşzamanlılığı daha sonraki işlerdir.

## Son öğrenme adımı: tamamlanmış ay soru akışı

Bağımsız olarak test edilen bir takvim kuralı, mevcut belirlenimci dönem karşılaştırmasını besler. İsteğe bağlı `ask-ai` komutu, yalnızca filtresiz ve dar kapsamlı "son iki tamamlanmış ay" sorusunu OpenAI veya yerel Ollama yapılandırılmış çıktısıyla yorumlar. Sayısal cevaplar hesap sonuçlarından üretilir. `compare-months` yapay zekâ olmadan çalışır. Sağlayıcı sözleşmesi testleri çevrimdışıdır. Yerel Qwen3 4B ayrıca on iki canlı yorumlama senaryosunu ve sentetik dosyadan cevaba kontrolünü geçti. Bulut kabulü için hâlâ kimlik bilgisi ve model erişimi gerekir. HTTP API yapılandırılmış soruları kabul eder; MCP ve masaüstü sohbeti gelecekteki işlerdir. Bkz. [öğrenme rehberi](AI_QUESTION_FLOW.md) ve [yerel kurulum sonuçları](LOCAL_MODEL_SETUP.md).
## Bu yerel sürümde uygulananlar

1. Düzenlemeden önce mevcut notebook'lar ve kaynak dosyalar yedeklendi. Kişisel keşif notebook'u ve kaynak CSV korundu.
2. Yükleme ve doğrulama ile yeniden kullanılabilir KPI, segment, indirim, ürün zararı, takvim/zaman, zarar örtüşmesi, ürün havuzu ve marj köprüsü fonksiyonları eklendi. Kesin ondalıklı eski özet kullanılmaya devam ediyor.
3. Sentetik testler şunları kapsar: geçersiz veri, ağırlıklı metrikler, brüt/net mutabakat, zararsız ve sıfır paydalı durumlar, eksik dönemler, ürün anahtarları, örtüşme, marj ayrıştırması, verinin değiştirilmemesi ve JSON komut sözleşmeleri.
4. Notebook ortak fonksiyonları çağırır. Kesin örnek sayısı kontrolleri ve sabit Pareto yüzdeleri kaldırıldı. Sayısal bulgular güncel hesaplardan üretilir. Tekrarlanan özet blokları ve boş son hücre kaldırıldı; dokuz grafik kaldı.
5. Hedefli takip kontrolleri, en büyük bölgesel zarar havuzlarını ürün zararlarıyla ilişkilendirir ve 2016–2017 marj değişimini mutabık kılar.
6. README, metrik sözleşmesi, kaynak parmak izi, Windows ortam anlık görüntüsü, CI birim test iş akışı ve tekrarlanabilir bir notebook entegrasyon komutu eklendi.

## Bilinçli kapsam sınırları

Notebook tarihî bir Superstore vaka çalışması olarak kalır. Veri anlık görüntüsüne özgü segment adları, açıklayıcı grafik düzenleri ve 2016–2017 teşhis aralığı, vaka çalışmasına ait açık seçimlerdir. Yeniden kullanılabilir fonksiyonlar 9.994 satır, 48 ay ya da belirli sayıda zarar grubu varsaymaz. Ürün ana veri eşlemeleri, muhasebe maliyet alanları, nedensel etkiler veya kurtarma tahminleri uydurulmadı.

Orijinal kaynak adresi ve lisansı bilinmiyor. Çekirdek paket ayrı ve temiz bir Windows/Python 3.13 ortamına kuruldu, ancak Windows Uygulama Denetimi yeni kurulan bir pandas yerel DLL'ini çalışma anında engelledi. Bu nedenle temiz ortamda çalıştırma doğrulanmadı. Paket, mevcut çalışan bağımlılıklarla ayrıca kontrol edildi; notebook ortamının tam anlık görüntüsü yeniden oluşturulmadı. Barındırılan CI, push ve pull request'lerde çalışır; sonuçları yerel kontrollerden ayrı raporlanır.

## Sonraki ürün aşamaları

1. Mevcut kütüphanenin ve raporun kabulü: teşhis yorumlarını gözden geçirmek, metrik tanımlarını ve veri kaynağını doğrulamak, ardından yetki verildiğinde commit ve push yapmak.
2. Küçük bir sorudan fonksiyona arayüz: KPI, bölge/kategori karşılaştırmaları, zarar sıralaması ve dönem seçimi için sınırlı ve açık niyetler. Desteklenmeyen sorular açık bir kapsam cevabı alır. Tamamlanma ölçütü: her rakamın bir fonksiyon sonucuna, filtrelere ve tarih aralığına kadar izlenebilmesi.
3. Bu sözleşmenin etrafında girdi doğrulaması ve entegrasyon testleri olan ince bir arayüz/API. Modelin ürettiği aritmetik veya rastgele kod çalıştırma gerekmez.
4. Belirlenimci yönlendirme ve kabul senaryoları oluştuktan sonra isteğe bağlı dil modeli açıklamaları. Değerlendirme şunları içerir: desteklenmeyen istekler, boş filtreler, payda belirsizliği, yanlış nedensellik iddiaları ve uydurulmuş rakamlar. Dış servisler ve kimlik bilgileri ayrı ve yetkilendirilmiş bir kurulum gerektirir.

Bir sonraki aşama için daha fazla grafik veya tahminleme ön koşul değildir. Tahminleme; tanımlanmış bir karar, ayrılmış bir test dönemi, bir karşılaştırma tabanı ve değerlendirme ölçütleri gerektirir. Fiyat önerileri ise daha zengin maliyet ve talep kanıtı gerektirir.


## Yerelde teslim edilen genel veri iş akışı

Sonraki sürüm şunları uygular: yeteneğe göre değişen içe aktarma gereksinimleri, gözden geçirilmiş eşleme profilleri, açık yerel ayar/tarih/indirim/iade ayarları, CSV ve XLSX girdileri, geçersiz ve tekrarlanan kayıtların şeffaf ele alınması, para birimine göre ayrılmış HTML/JSON raporları ve yerel bir masaüstü iş akışı. Superstore notebook'u korunan bir vaka çalışması olarak kalır. Herkese açık kullanım kararları ve kalan yayın kapıları [yayın planında](PUBLIC_RELEASE_PLAN.md) yer alır. Bu dosyaları kaydetmek, barındırılan bir yayın veya herkese açık bir yükleme anlamına gelmez.


### Gözlenen dağıtım sınırı

Temiz ortamda kurulum başarılı oldu, ancak pandas yeni bir yerel DLL yüklediğinde çalıştırma Windows Uygulama Denetimi tarafından engellendi. Hiçbir güvenlik ayarı değiştirilmedi. Mevcut ortamdaki testler geçiyor; temiz kurulumda çalışma anı kabulü bir yayın kapısı olarak kalıyor. Onaylanmış mevcut bağımlılıklarla yapılan paketleme testleri, temiz bir bağımlılık kurulumunun başarılı sayılması için yeterli değildir.


## Analitik soru katmanı teslim edildi

API öncesindeki dört eksik giderildi: açık tarih/segment filtreleri, taban/güncel ve önceki dönem karşılaştırmaları, genel segment kârlılığı ve para birimine göre ayrılmış, kapsamı belirtilmiş JSON cevapları. Altı açık soru niyeti şunları kapsar: özet, segment sıralaması, dönem karşılaştırması, aylık trend, ürün zararları ve indirim dağılımları. Genel raporlar ve masaüstü kapsam penceresi bu katmanı kullanır. Elle hesaplanmış testler şunları kapsar: ağırlıklı marjlar, gösterimden bağımsız paylar, pozitif olmayan tabanlar, yüzde puanı değişimleri, boş ve eksik dönemler, filtreler, para birimleri, verinin değiştirilmemesi ve dosya/CLI entegrasyonu. Bir sonraki ana aşama, kapsamsız bir keşifsel veri analizi turu değil, FastAPI'dir.
