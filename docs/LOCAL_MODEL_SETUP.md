# Anahtarsız yerel AI kullanımı

> **Not:** Bu belge, projenin ilk soru akışını yerel Ollama ile çalıştırmayı anlatır. Güncel soru akışı (`ask-ai --tools`) 8 Aralık 2026'dan beri yalnızca OpenRouter ile çalışır. Bkz. [mimari](ARCHITECTURE.md) ve [model seçimi](MODEL_SELECTION.md).

## Kurulan sistem ve kontrol sonucu

6 Kasım 2026 tarihinde bu bilgisayara Ollama 0.40.15 ve `qwen3:4b` kuruldu. Modelin kimliği `359d7dd4bcda`, indirme boyutu yaklaşık 2,5 GB. Yerel servis `127.0.0.1:11434` adresinde çalışıyor. Model soruyu yorumlar; tarihleri ve satış/kâr rakamlarını mevcut Python analiz kodu hesaplar. OpenAI anahtarı veya bulut modeline geçiş yoktur.

Sıra: kurulum ve model dosyası doğrulandı → bağımsız soru yorumlama kontrolü yapıldı → kontroller geçtikten sonra analiz bağlantısı eklendi → gerçek model ve sentetik CSV ile tüm akış çalıştırıldı.

İlk kontrol 7/8 geçti: açık bir kısmi ay isteğinde model kapsam dışı cevap yerine açıklama istedi. Türkçe karar kuralları netleştirildi; farklı ifadeler eklenince 11/12 geçti. Test cümlelerinden farklı dört örnekle tam ay/kısmi ay/belirsiz dönem ayrımı gösterildi; 6 Kasım'daki eski kapsamın son kontrolü **12/12** geçti. 7 Kasım'da satış değişiminin sipariş sayısı/ortalama sipariş tutarı katkılarını soran yeni niyet eklendi; açık dönemli sürücü sorusu hazır, dönem belirtmeyen sürücü sorusu açıklama ister. Güncel 14 soruluk yerel kabul kontrolü `qwen3:4b` ile **14/14** geçti. Bu örnek kümesi bütün olası cümleler için doğruluk garantisi değildir.

Yerel bağlantı ve CLI için altı çevrimdışı test bulunuyor. Tüm proje testleri bu çalıştırmada **128/128** geçti. Gerçek model + örnek CSV kontrolünde Eylül/Ekim satış değişimi %20, kâr değişimi %25 olarak doğrulandı.

## Örnek dosyayla kullan

Proje kökünden:

```powershell
.\.venv\Scripts\python.exe -X utf8 -m src.cli ask-ai examples/completed_months_sales.csv --config examples/completed_months_mapping.json --reference-date 2026-11-06 --provider ollama --model qwen3:4b --question "Son iki tamamlanmış ayda satış ve kâr nasıl değişti?" --output work/local_ai_answer.json
```

Örnek veriler sentetiktir. Beklenen: Eylül satış 100.000 TRY, kâr 12.000 TRY; Ekim satış 120.000 TRY, kâr 15.000 TRY. Kasım kaydı bu iki tamamlanmış ayın dışında kalır.

`--provider ollama` yerel modeli seçer. Bu seçenek olmadan eski OpenAI varsayılanı korunur. `--model` verilmezse `OLLAMA_MODEL`, o da yoksa `qwen3:4b-instruct` kullanılır (8 Aralık 2026'dan beri; Thinking sürümü `qwen3:4b` hâlâ `--model qwen3:4b` ile seçilebilir). 8 Aralık'ta 14 soruluk kontrol `qwen3:4b-instruct` ile 45 saniyede **11/14** geçti; üç hata da "geçen aya göre" tipi sorularda açıklama istemek yerine `unsupported` döndü (yanlış rakam üretilmedi). `.env` otomatik okunmaz. `--reference-date` işletmenin referans takvim tarihidir; dosyada bulunmayan aylar sıfır kabul edilmez.

### Yeni beyin: native tool calling (`--tools`)

`--tools`, soruyu `src/sales_tools.py` üzerinden cevaplar ve 8 Aralık 2026'dan beri yalnızca **OpenRouter** ile çalışır (yerel Ollama bu yoldan kaldırıldı). Anahtar `.env` dosyasındaki `OPENROUTER_API_KEY` satırından okunur. Model `--model` ile, o yoksa `OPENROUTER_MODEL` ile, o da yoksa `deepseek/deepseek-v4-flash` olarak seçilir. İstek, modeli fp8/bf16 çalıştıran en ucuz sağlayıcıya gider; fp4'e sıkıştıran sağlayıcılar kullanılmaz (8 Aralık 2026 değerlendirmesinde fp4 doğruluğu düşürdü). Modele yalnızca soru metni ve araç tanımları gider; satış verisi bilgisayardan çıkmaz. Model tek bir `query` aracını çağırır: `metric` (sales, units, profit, returns, orders), dönem, isteğe bağlı `compare_to` ve isteğe bağlı `group_by` (product, category, region) ile `order`/`limit`. `group_by` verilince `src/query_rank.py` ölçüyü grup bazında sıralar ("geçen ay en çok satan 5 ürün", "zarar ettiren ürünler", "şehirlere göre sipariş"); paylar bütün grupların toplamına göre hesaplanır, para birimleri ayrı sıralanır. Grup bazında iki dönem karşılaştırması, tek ürün/kategori filtresi ve aylık trend henüz yoktur; model bunları desteklenmiyor diye söyler. Model ölçüyü ve kullanıcının söylediği dönemi bir forma yazar. Tarihleri `src/period_resolver.py`, rakamları ve farkı Python hesaplar. Karşılaştırma sorularında model ikinci dönemi `compare_to` alanına yazar. Python dönem sırasını düzeltir, aynı iki dönemi ve ay adı yerine göreli ay yazılmasını yakalayıp kullanıcıya sorar, eşit olmayan dönem uzunluklarında uyarır. Şimdilik `--interactive`, Trendyol ve sipariş biçimi seçenekleriyle birlikte kullanılamaz.

```powershell
.\.venv\Scripts\python.exe -X utf8 -m src.cli ask-ai examples/completed_months_sales.csv --config examples/completed_months_mapping.json --reference-date 2026-11-15 --tools --question "Ekim satışım Eylül'e göre nasıl?"
```

Beklenen: Ekim 120.000 TL, Eylül 100.000 TL, fark 20.000 TL artış (%20). 8 Aralık 2026'da `qwen3:4b-instruct` ile 16 soruluk deneme (`learning/adim4_karsilastirma.py`, 10 tek dönem + 6 karşılaştırma) Python korumalarıyla 16/16 doğru dönemlere çözüldü (Ollama dönemi). OpenRouter modelleri aynı betikle denenir: `learning\adim4_karsilastirma.py [model]`.

Satış farkının bileşenlerini sormak için sipariş numaralı sentetik dosya:

```powershell
.\.venv\Scripts\python.exe -X utf8 -m src.cli ask-ai examples/order_change_sales.csv --config examples/order_change_mapping.json --reference-date 2026-03-05 --provider ollama --model qwen3:4b --question "Son iki tamamlanmış ayda satış artışı sipariş sayısından mı, ortalama sipariş tutarından mı kaynaklandı?" --output work/local_ai_sales_drivers.json
```

Beklenen ayrıştırma: sipariş sayısı katkısı `-250 TRY`, ortalama sipariş tutarı katkısı `+450 TRY`, toplam satış farkı `+200 TRY`. Bu katkılar aritmetik ayrıştırmadır; nedensellik kanıtlamaz.

## Kontrolleri yeniden çalıştır

```powershell
.\.venv\Scripts\python.exe -X utf8 tools/verify_ai_intents.py --provider ollama --model qwen3:4b
.\.venv\Scripts\python.exe -m unittest discover -s tests -q
```

İlk komut dosya analizi yapmadan 14 sentetik soruyu gerçek yerel modele gönderir. İkinci komut ağ gerektirmeyen otomatik testleri çalıştırır. Model tag'i değişirse veya prompt düzenlenirse gerçek yorumlama kontrolünü tekrarlamak gerekir.

## Çalıştırma notları

Ollama Windows uygulaması arka planda açık olmalıdır. Başlat menüsünden Ollama açılabilir. Yeni terminalde `ollama list` kurulu, `ollama ps` yüklü modelleri gösterir. İlk model açılışı daha uzun sürebilir. Kontrol sırasında RTX 3050'de modelin bir kısmı CPU/RAM, bir kısmı GPU üzerinde çalıştı; tamamen GPU'ya sığdığı varsayılmıyor.

İsteklerde 4096 token bağlam sınırı, 512 çıkış tokenı sınırı ve sıcaklık 0 kullanılır. Bu görev için düşünme modu kapalıdır. Yanıt kesilirse/geçersizse analiz çalışmaz. Bağlantı zaman aşımı 120 saniyedir. Soru ve sentetik öğretici örnekler yerel modele gider. Etkileşimli modda cevap girişi için yerel modele soru ve analiz kapsamı verilir. Satış dosyasının kendisi gönderilmez.

Varsayılan kullanım tek soruyu cevaplar. Terminalde takip soruları için aynı komuta
`--interactive` ekleyin. Sohbet aynı dosya ve referans tarihiyle sürer.

### Kısa sohbet komutları

Etkileşimli sohbeti ilk soruyu yazmadan da açabilirsin.

```powershell
.\.venv\Scripts\python.exe -X utf8 -m src.cli ask-ai examples/pilot_profitability.csv --config examples/pilot_profitability_mapping.json --reference-date 2026-02-28 --provider ollama --interactive
```

| Komut | Ne yapar? |
|---|---|
| `geri` / `ileri` | Oturumdaki önceki veya sonraki başarılı cevabı açar. |
| `özet` | Şu anki takip zincirinin başlangıç cevabını açar. |
| `tekrar` | Görünen cevabı yeniden gösterir. |
| `yardım` / `komutlar` / `?` | Bu cevapta kullanılabilir takip komutlarını gösterir. |
| `sorular` | Başlangıç sorularından örnekler gösterir. |
| `devam` / `göster` / `evet` | Geçerli takip önerisini açar. |

Aynı oturumda **Bu ay bana ne kadar kaldı? → zararlar → geri → ileri → özet**
yazmayı deneyebilirsin. `geri`, `ileri`, `özet` ve `tekrar` önceki cevabı yeniden
hesaplamadan gösterir. Geri döndükten sonra yeni ve başarılı bir soru cevaplarsan
ilerideki cevapların yerini yeni cevap alır.

Tek kelimelik kısa komutlar bir harf eksik, fazla veya farklı yazıldığında ya da
yan yana iki harf yer değiştirdiğinde tanınabilir. Örneğin bir takip önerisi varsa
**eved**, **evt**, **evett** ve **eevt** ifadeleri **evet** olarak işlenir. Yazım
birden fazla komuta uyuyorsa asistan seçenekleri gösterip kararını sorar.

| Kısa takip | Hangi ayrıntıyı açar? |
|---|---|
| `günlük` | Önceki satış tutarı, satış adedi, iade veya iptal cevabının günlük tablosu |
| `zararlar` | Kâr cevabının aynı dönemindeki ürün zararları |
| `ortalama` | Sipariş başına ortalama satış tutarı |
| `kategoriler` / `ürünler` | Kâr farkının kategori veya ürün ayrıntısı ya da satış adedinin ürün tablosu |
| `adet` / `tutar` | Önceki ürün cevabının satış adedi veya tutar ayrıntısı |
| `giderler` | Önerilen ürün gideri veya gider dağılımı |
| `siparişler` / `eşleşmeyenler` | Trendyol iadesinin bağlı siparişleri veya eşleşmeyen kayıtları |

### Dönem karşılaştırmasıyla sohbet

```powershell
.\.venv\Scripts\python.exe -X utf8 -m src.cli ask-ai examples/synthetic_sales.csv --config examples/synthetic_mapping.json --reference-date 2026-04-05 --provider ollama --interactive --question "Son iki tamamlanmış ayda satış ve kâr nasıl değişti?"
```

İlk cevaptan sonra **Evet** veya **Peki hangi kategorilerde?** yazın. Kategori sütunu
eşlenmişse asistan aynı iki ayda kâr farkının hangi kategorilerde yoğunlaştığını
gösterir. Ürün bilgisiyle **Peki hangi ürünlerde?** diye de sorabilirsiniz.
Bir kategori iki dönemde de görünüyorsa asistan o kategorinin ürünlerine inmeyi
teklif eder ve aynı dönemleri korur.
Ürün kimliği varsa aynı barkodu tek
ürün sayar, varsa tek anlamlı ürün adını da gösterir. Kayıt sayıları, dönem
toplamları ve ürün farkları cevapta yer alır. Adet bilgisi uygunsa asistan
en çok düşen ürünün net satış adedini karşılaştırmayı önerir. Boş bir satır
girmek veya giriş akışını sonlandırmak sohbeti kapatır. `--output` son yanıtı JSON
olarak kaydeder.

Dönem karşılaştırması önce sonucu, ardından kaynak sütunları ve kullanılan kayıt
sayılarını gösterir. Kâr marjı değişimi veya satışla kârın farklı yönde hareket
etmesi gibi çıkarımlar hesaplanan değerlerden gelir. Aylık satış ve net kâr
toplamları yan yana gösterilir. Teknik uyarılar sayısal JSON çıktısında saklanır. Ürün ve adet
takibinde Ollama, soruya ve analiz kapsamına göre kısa bir giriş üretebilir. İkinci çağrı yanıt vermezse hesaplanmış
cevap gösterilir. Masaüstü uygulamasında bu sohbet akışı yer almıyor.

## Bu ay ne kadar satış yaptım?

Satış CSV veya Excel dosyasında satış tarihini `date`, toplanacak satış tutarını
`sales` olarak eşle ve eşlemeyi onayla. Para birimi sütunu varsa `currency` olarak
eşle veya dosya tek para birimindeyse ayarlarda belirt.

```powershell
.\.venv\Scripts\python.exe -X utf8 -m src.cli ask-ai examples/minimal_sales.csv --config examples/minimal_mapping.json --reference-date 2026-03-10 --provider ollama --question "Bu ay ne kadar satış yaptım?"
```

Örnekte 1–10 Mart için satış toplamı 200 USD. “Ay başından beri cirom ne kadar?”
aynı hesabı çalıştırır. Tutarlar para birimine göre ayrı gösterilir.
Yanıt kullanılan dosyayı, satış sütununu ve kayıt sayısını açıklar. `--interactive`
ile aynı kayıtlardan hesaplanan günlük satış tablosu açılabilir. Üç veya daha az
günlük tutar ilk cevapta gösterilir. Daha uzun listelerde kayıtlı gün ortalaması
ve en yüksek günlük tutar özetlenir. **Evet** veya **Gün gün göster** tam tabloyu açar.
Ortalama hesaplanırken dosyada satış kaydı olmayan günlere sıfır atanmaz.

**Geçen ay ne kadar sattım?** sorusu bir önceki takvim ayının tamamındaki
satış tutarını verir. Soruyu sohbetin başında veya örneğin **Bu ay kaç ürün
sattım?** cevabından sonra sorabilirsin. Bu cevabın **günlük** takibi de aynı ayı
kapsar.

```powershell
.\.venv\Scripts\python.exe -X utf8 -m src.cli ask-ai examples/pilot_profitability.csv --config examples/pilot_profitability_mapping.json --reference-date 2026-03-05 --provider ollama --question "Geçen ay ne kadar sattım?"
```

Örnekte 1–28 Şubat için satış toplamı 48.000 TL.

Trendyol satış veya sipariş Excel’ini de bu komutla, dosyasına uygun eşlemeyle kullan.
Her kalemin kendi tutarı varsa normal biçimde toplanır. Sipariş toplamı bütün kalemlerde
tekrar ediyorsa `order_id` sütununu eşle ve `--sales-total-per-order` ekle.
Proje bu biçimi ancak kullanıcı belirttiğinde kullanır. Tam tutarı tekrar eden
siparişin kalemlerinden bazıları iptalse güncel toplam ya da kalem tutarları gerekir.

İptaller pozitif tutarla yer alıyorsa `--returns-rule` ile aşağıdaki “Ay içinde hangi
ürünler iptal edildi?” bölümünde gösterilen durum kuralını kullan. Durum sütununu ve
iptal değerlerini dosyaya göre belirt. Eksi tutarlı iadelerin toplamı azaltması için
eşleme ayarında `allow_returns` açık olmalı. Ayrı iade Excel’i bu hesaba katılmaz.

## Bu ay kaç ürün sattım?

Satış tarihini `date`, satılan ürün adedini `quantity` olarak eşle ve eşlemeyi
onayla. Asistan ayın ilk gününden referans gününe kadar ürün adetlerini toplar.

```powershell
.\.venv\Scripts\python.exe -X utf8 -m src.cli ask-ai examples/pilot_profitability.csv --config examples/pilot_profitability_mapping.json --reference-date 2026-02-28 --provider ollama --question "Bu ay kaç ürün sattım?" --interactive
```

Örnekte toplam 240 adet ürün satıldı. Dosya iki dönemi de kapsıyorsa ve iade
hesabı iki dönemde aynı şekilde yapılabiliyorsa geçen ayın eşit uzunluktaki
dönemiyle adet ve yüzde farkı da görünür. Geçen ay daha kısaysa karşılaştırma
iki ayın ortak gün sayısıyla yapılır. İlk satırdaki toplam ay başından referans
gününe kadarki satışları kapsar. Tek bir ürün adet bazında öndeyse toplam içindeki
payı da gösterilir.

**Geçen ay ne kadar ürün sattım?** veya **Geçen ay kaç adet sattım?** diye
sorarsan bir önceki takvim ayının ürün adetleri hesaplanır. Dosya iki ayı da
kapsıyorsa bu iki tamamlanmış ayın toplamları karşılaştırılır. Örnekte
28 Şubat referansıyla ocak ayında SKU-A ve SKU-B'den 100'er adet görünür.
Dosyada aralık kaydı olmadığı için cevap bunu belirtir.

**Günlük** veya **Hangi gün ne sattım?**
yazınca 5 Şubat'ta SKU-A'dan 120, SKU-B'den 120 adet sattığını ve gün toplamını
görürsün. Bu döküm için ürün kodu veya ürün adı eşlenmiş olmalı. **Ürünler** veya
**Hangi ürünlerden kaçar tane?** yazınca her ürünün dönem toplamı açılır.
İki takip de ilk cevabın tarih aralığını kullanır.

Dosyada iptaller işaretleniyorsa iptal kuralını `--returns-rule` ile ver.
Eksi adetleri işlemek için `allow_returns` ayarını açabilir veya dosyaya uygun
işlem kuralını verebilirsin. İade hareketleri sipariş kimliği ve ürün bilgisiyle
özgün satışa bağlanabildiğinde cevap satılan, iade edilen ve geriye kalan
adetleri açıklar. Eşleşme doğrulanamazsa cevap brüt satış adedini verir.

## Bu ay kaç sipariş aldım?

Asistan referans tarihine göre ayın ilk gününden o güne kadar dosyadaki siparişleri sayar.
Tarih sütununu eşleyip ayar dosyasında `mapping_reviewed` değerini `true` yap.

```powershell
.\.venv\Scripts\python.exe -X utf8 -m src.cli ask-ai examples/order_change_sales.csv --config examples/order_change_mapping.json --reference-date 2026-02-05 --provider ollama --question "Bu ay kaç sipariş aldım?"
```

Örnek sonuç 3 sipariş. Sayım dosyanın biçimine göre yapılır.

| Dosya biçimi | Ayar | Hesap |
|---|---|---|
| Sipariş kimliği olan dosya | Kimlik sütununu `order_id` olarak eşle | Aynı kimlik bir kez sayılır. |
| Her satır bir sipariş | Komuta `--one-row-per-order` ekle | Dönemdeki satırlar sayılır. |
| Her gün için tek toplam satırı | Komuta örneğin `--order-count-column "Orders"` ekle | Dönemdeki günlük sipariş sayıları toplanır. |

Son iki biçimde tarih eşlemesi yeterlidir. Satış tutarı veya ürün adedi gerekmez.
Sonuç, yüklenen dosyanın kapsadığı siparişlere dayanır. Dönemde hiç kayıt yoksa asistan bunu bildirir.
Aynı kayıtların satış tutarı doğrulanabiliyor ve tek para birimi kullanılıyorsa
**“Bu ay sipariş başına ortalama kaç liralık satış yaptım?”** diye sorabilirsiniz.
Sipariş sayısı cevabı da bu koşullarda ortalamayı teklif eder. Ayrı bir iade veya
iptal kuralı verilmişse satış ve sipariş kapsamları farklı olabileceği için ortalama gösterilmez.

## Bu ay bana ne kadar kaldı?

Ay başından referans gününe kadar satış ve kâr için tarih ile satış sütunlarını eşle.
Dosyada doğrulanabilen bir kâr sütunu varsa asistan onu toplar ve gider içeriğinin
dosyadan belirlenemediğini söyler. Onaylı gider ayarları varsa satıştan ürün
maliyeti, komisyon ve kargo çıkarılarak da hesap yapılabilir. Bu giderlerden biri
doğrulanamıyorsa eksik tutar sıfır kabul edilmez.

```powershell
.\.venv\Scripts\python.exe -X utf8 -m src.cli ask-ai examples/pilot_profitability.csv --config examples/pilot_profitability_mapping.json --reference-date 2026-02-28 --provider ollama --interactive --question "Bu ay bana ne kadar kaldı?"
```

Örnekte 48.000 TL satıştan ürün maliyeti, komisyon ve kargo çıktıktan sonra 9.240 TL
kalır. **Peki hangi ürünlerde zarar ettim?** dersen aynı tarih aralığı ve hesap
dayanağı korunur. Ürünün dönem toplamındaki net sonucu ile yalnızca zarar yazan
satırların toplamı ayrı gösterilir. Takip teklifine **Evet** veya **Göster** diye
de cevap verebilirsin. **“Bu ay hangi ürünlerde zarar ettim?”**
sorusunu doğrudan da sorabilirsin.

## Giderlerden sonra üründen ne kalıyor?

Son tamamlanmış ayın ürün maliyeti, komisyon ve kargo verisi varsa aşağıdaki örneği çalıştırın.

```powershell
.\.venv\Scripts\python.exe -X utf8 -m src.cli ask-ai examples/pilot_profitability.csv --config examples/pilot_profitability_mapping.json --reference-date 2026-03-05 --provider ollama --interactive --question "Son tamamlanmış ayda kargo ve komisyon çıkınca hangi üründen ne kadar kaldı?"
```

Şubat 2026 örneğinde SKU-B’den 6.840 TL, SKU-A’dan 2.400 TL kalır. Asistan satış ve üç gideri
aynı tabloda gösterir. Satış tutarları farklıysa toplamda önde olan ürün ile satış parasının
daha büyük bir kısmını bırakan ürün ayrı ayrı açıklanabilir.
En çok para bırakan iki ürünün satış tutarı eşitse asistan kalan para farkını
ve bu farkı oluşturan gider kalemlerini açıklar.
**Gider dağılımını göster** dersen ürün maliyeti, komisyon ve kargo toplamlarını
aynı dönem için gösterir. Giderler negatif değer içermiyorsa toplam giderdeki payları da hesaplar.

## Ay içinde hangi ürünlerden iade geldi?

İade işareti rapor biçimine göre değişir. Aynı biçimdeki dosyalarda aynı JSON kuralını kullanın.
`--returns-rule` ile aşağıdaki yöntemlerden birini seçebilirsiniz.

| Rapor biçimi | JSON kuralı |
|---|---|
| Eksi satış tutarı iade anlamına geliyor | `{"method":"negative_sales"}` |
| Eksi adet iade anlamına geliyor | `{"method":"negative_quantity"}` |
| Durum sütunu iade türünü gösteriyor | `{"method":"status","column":"İşlem Türü","values":["İade"]}` |
| Dosya yalnızca iade satırları içeriyor | `{"method":"all_rows"}` |

Tarih alanı iadenin işlendiği tarihi, satış tutarı alanı ise iade satırındaki parasal tutarı
göstermelidir. Eksi değerler kullanılıyorsa satış eşleme ayarlarında `allow_returns` açık olmalıdır.
Satış ve iade bir aradaysa, eksi değeri iade kuralı olarak ancak rapor o şekilde
düzenlenmişse kullanın.

```powershell
.\.venv\Scripts\python.exe -X utf8 -m src.cli ask-ai examples/returns_multi_currency.csv --config examples/returns_mapping.json --returns-rule examples/returns_negative_sales_rule.json --reference-date 2026-03-05 --provider ollama --question "Geçen ay hangi ürünlerden iade geldi?"
```

Örnekte Şubat ayında B ürünü için 1 iade satırı ve 100 TL iade tutarı görünür.
Adet alanı eşlenirse tablo adet toplamını da içerir. Para birimleri ayrı gösterilir.
“Bu ay” sorusu ayın ilk gününden verilen referans gününe kadar bakar.
Bu özet, iadeyi özgün satışla henüz eşleştirmez.
İade ve iptal özetleri en yüksek kayıt ya da adet sayısına sahip ürünü belirtir.
Birden fazla gün varsa **Gün gün göster**, aynı dönemin kayıt ve tutar dağılımını açar.

## Ay içinde hangi ürünler iptal edildi?

Dosya bir işareti sipariş iptali olarak tanımlıyorsa kurala `"event":"cancellation"`
ekleyin. Örneğin UCI Online Retail verisinde fatura numarası `C` ile başlıyorsa
işlem iptaldir. Bu işareti `InvoiceStatus` sütununa aktardıysanız kural şu olur.

```json
{"method":"status","column":"InvoiceStatus","values":["C"],"event":"cancellation"}
```

Bu kuralla “Geçen ay hangi ürünler iptal edildi?” veya “Bu ay hangi ürünler iptal edildi?”
diye sorabilirsiniz. İade sorusu için iade kayıtlarını tanımlayan bir kural gerekir.
`event` alanı yazılmayan eski kurallar iade kuralı olarak çalışır.

## Trendyol iade Excel'iyle tek dosyada çalışma

Trendyol Partner iade Excel’ini yerel Ollama ile doğrudan okuyabilirsiniz. Satış veya eşleme
dosyasına ihtiyaç duyulmaz. Raporun ilk sayfasında barkod, sipariş numarası ve ilgili
iade tarihi bulunmalıdır. Komuttaki yol örnektir.
Çalıştırmadan önce kendi Excel dosyanızın tam yoluyla değiştirin.

```powershell
.\.venv\Scripts\python.exe -X utf8 -m src.cli ask-ai "C:\Dosyalar\trendyol-iade.xlsx" --provider ollama --trendyol-returns --interactive --question "Bu ay hangi ürünlerden iade geldi?"
```

- “İade geldi” sorusu satıcıya teslim tarihine bakar. Teslim tarihi boş olan kayıtlar
  bu hesaba girmez.
- “İade talebi açıldı” sorusu iade talep tarihine bakar.
- Çıktı barkod, iade kaydı sayısı, sipariş numarası ve ilgili tarihi gösterir. Dosyada
  açık bir iade adedi sütunu varsa adet de gösterilir.
- Varsayılan referans tarihi bilgisayarın yerel tarihidir. Aynı örneği daha sonra
  tekrarlamak için `--reference-date YYYY-MM-DD` verilebilir.

### İadeleri satış siparişine bağlama

İade Excel’ine ek olarak satış Excel’ini `--sales-file` ile verin. Aşağıdaki iki örnek
yolu kendi dosyalarınızın tam yoluyla değiştirin.

```powershell
.\.venv\Scripts\python.exe -X utf8 -m src.cli ask-ai "C:\Dosyalar\trendyol-iade.xlsx" --sales-file "C:\Dosyalar\trendyol-satis.xlsx" --provider ollama --trendyol-returns --interactive --question "Bu ay hangi ürünlerden iade geldi?"
```

Asistanın önerisine “Evet” diyebilir veya “Peki bunlar hangi siparişlerime ait?” yazabilirsiniz.
Satış Excel’inde sipariş numarası, barkod ve sipariş tarihi aranır. İki dosyada kalem kimliği
varsa o bilgi kullanılır. Aksi durumda sipariş numarası ve barkodla tek satış kaydı aranır.
Birden fazla aday ya da eşleşme yoksa çıktı bunu gösterir. Aynı dönem korunur ve satış tarihi,
iade tarihi ve iki dosyanın kayıt numaraları tabloda gösterilir. Bu çıktı iade oranı hesaplamaz.
**Eşleşmeyenleri göster** dersen sorunlu kayıtlar ve eşleşmeme nedenleri ayrı görünür.

### Satılan ürünlerin iade oranı

Aynı iki Excel dosyasıyla **“Geçen ay sattıklarımın yüzde kaçı iade edildi?”** diye sorun.
Bir dönem seçildikten sonra **“O ay sattıklarımın yüzde kaçı iade edildi?”** de yazabilirsiniz.
Satış Excel’inde `Adet`, iade Excel’inde `İade Adedi` bulunmalıdır. Satış Excel’indeki açıkça
iptal edilmiş sipariş satırları satış adedinden ayrılır.

Hesap, seçilen ayın satışlarını esas alır ve yalnızca o satışlara bağlanan, referans tarihine
kadar **satıcıya teslim edilmiş** iadelerin adetlerini toplar. Örneğin Mart satışının 3 Nisan’daki
teslimi, 5 Nisan itibarıyla hesaplanan Mart oranına girer. İade dosyası bu nedenle hesap
tarihine kadar teslim edilen iadeleri içermelidir. Eksik adet, belirsiz bağlantı veya satılan
adedi aşan iade varsa program hangi bilginin doğrulanması gerektiğini söyler.
Yanıt en çok iade gelen ürünü, satılan ve iade edilen adetleriyle öne çıkarır.
**Bağlı siparişleri göster** diyerek aynı satış dönemi için o iadelerin eşleştiği kayıtları açabilirsiniz.

## Sohbet için soru listesi ve uygulama sırası

### Bugün terminalde sorulabilenler

- **Dönem.** “Son iki tamamlanmış ayda toplam satışım ve kârım neydi?”, “Satışım ve kârım nasıl değişti?” Tam sipariş numaraları varsa satış farkında sipariş sayısının ve sipariş başına tutarın payı da hesaplanabiliyor.
- **Satış tutarı.** “Bu ay ne kadar satış yaptım?” ay başından bugüne, “Geçen ay ne kadar sattım?” önceki takvim ayının tamamındaki satış tutarını verir.
- **Satış adedi.** “Bu ay kaç ürün sattım?” ve “Geçen ay ne kadar ürün sattım?” soruları ilgili dönemin satış adedini ve veri uygunsa önceki ayla farkını gösterir. `günlük` ve `ürünler` aynı dönemi kullanır.
- **Kâr ve ürün zararı.** “Bu ay bana ne kadar kaldı?”, “Peki hangi ürünlerde zarar ettim?” Aynı ay başından bugüne hesabı ve dayanağı kullanılır.
- **Sipariş sayısı.** “Bu ay kaç sipariş aldım?”, “Ay başından beri kaç sipariş geldi?” Dosya biçimine göre sipariş kimlikleri, sipariş satırları veya günlük toplamlar kullanılır.
- **Ürün takibi.** “Son iki ayda kâr en çok hangi ürünlerde düştü?”, “Peki en çok düşen ürünün satış adedi nasıl değişti?” Adet sorusu, veri uygunsa önceki ürün cevabından devam eder.
- **Üründen kalan para.** “Geçen ay maliyet, komisyon ve kargo çıkınca en çok hangi üründen para kaldı?” Cevap, veriye göre satışına oranla daha çok para bırakan ürünü de gösterir.
- **İade ve iptal.** “Bu ay hangi ürünlerden iade geldi?”, “Geçen ay hangi ürünler iptal edildi?” Genel dosyada işlem türü dosya kuralıyla tanımlanır.
- **Trendyol.** “Geçen ay hangi ürünler için iade talebi açıldı?”, “Hangi iadeler satıcıya ulaştı?”, “Bunlar hangi siparişlerime ait?”, “O ay sattıklarımın yüzde kaçı iade edildi?” Eşleştirme ve oran için aynı mağazanın satış Excel’i de gerekir. Oran için iki dosyada adet bilgisi gerekir.

### Python hesabı hazır olan sohbet adayları

| İşletmecinin sorabileceği sorular | Mevcut hesap ve gereken veri |
|---|---|
| **Kârım satışımın yüzde kaçı?** | Dönem özeti hazır. Ay başından bugüne kâr cevabı, pozitif satış varsa bunu her 100 birim satış başına kalan tutar olarak da gösterir. |
| **Geçen aya göre ne kadar fark var?** Bu ayın ilk 15 günü geçen ayın ilk 15 gününe göre nasıl? Geçen yılın aynı ayında nasıldım? | Tarih aralığı verilen iki dönemi karşılaştıran hesap hazır. Sohbette şu anda son iki tamamlanmış ay seçilebiliyor. |
| **Son altı ay satış ve kâr nasıl gitti?** En çok satış yaptığım ay hangisi? Hangi aylarda zarar ettim? | Ay ay satış ve kâr tablosu hazır. En yüksek ay veya zarar görülen aylar tablodan seçilebilir. |
| **En çok satan ürünüm hangisi?** En çok para bırakan ürün hangisi? Satışına göre en az para bırakan ürün hangisi? Hangi ürün toplam satışımın ne kadarını oluşturuyor? | Ürün gruplama ve tutar sıralaması hazır. “En çok satan” ifadesinde satılan adet mi, satış tutarı mı sorulduğu belirlenmeli. Adede göre sıralama için adet hesabı ayrıca bağlanmalı. |
| **Geçen ay zarar en çok hangi ürünlerde birikti?** Hangi ürünler toplamda zarar ettirdi? Zarar yazan satışların ne kadarı ilk beş üründen geldi? | Zarar yazan satırları ürün bazında toplayan hesap ve ürünün dönem sonundaki net sonucu ayrı hesaplanabiliyor. Kâr alanı ile ürün kodu veya adı gerekir. |
| **Hangi kategoride ya da bölgede en çok satış veya kâr yaptım?** Nerede çok satıp satışa oranla az kazandım? Yalnız bir barkoda bakabilir miyiz? | Ürün, kategori ve bölge gruplaması ile tarih ve alan filtreleri hazır. Seçilen gruplama sütunu gerekir. Yalnızca barkodu olan mağaza için ürün gruplaması yeterli. |
| **İndirimli satışlarda bana daha az para mı kaldı?** En çok hangi indirim aralığında para kaldı? Zarar yazan satışlarda indirim genelde ne kadardı? | İndirim aralıklarına göre kârlılık ile kâr ve zarar durumuna göre indirim dağılımı hesapları hazır. Satış, kâr ve indirim gerekir. |
| **Bu ürünün kâr farkında adet, fiyat, komisyon ve kargonun payı ne?** Bu fark hangi siparişlerden geliyor? Fiyatı veya kargoyu değiştirirsem aynı satış adedinde ne kalır? | Giderli pilot raporu, uygun veride farkın sayısal bileşenlerini ve sipariş ayrıntılarını hesaplıyor. HTML raporunda aynı adet varsayımıyla senaryo denenebiliyor. Sohbet bu ayrıntıların tamamını sunmuyor. |
| **Zarar hangi kategori ve bölgelerde birikiyor?** En çok zarar yazan ürünler aynı bölgelerde mi? Bir kategoride kâr oranı değişirken satış dağılımının payı neydi? | Superstore notebook’unda ve raporunda kullanılan ayrıntılı analizler var. İstenen ürün ve gruplama alanlarının mağaza dosyasında bulunması gerekir. |

### Ek veri veya yeni hesap gerektiren sorular

- “Hangi ürünün iade oranı geçen aya göre arttı?” ve “En sık iade nedeni ne?” Ürünlerin satış ve iade eşleşmesinden dönem farkı çıkarılmalı. Neden analizi için iade nedeni alanı gerekir.
- “Geçen ay müşterilere kaç lira geri ödedim?”, “İadeler kârımdan ne kadar götürdü?” Geri ödeme ve ilgili gider veya kesinti kayıtları gerekir.
- “Pazaryeri hesabıma ne kadar yatırdı?” ve “Hangi siparişin ödemesi eksik?” Hakediş ve ödeme kayıtları gerekir.
- “Hangi barkodun stoğu bitmek üzere?” ve “Hangi ürün elimde bekliyor?” Stok ve stok hareketi gerekir.
- “En çok satış hangi kanaldan geldi?” Kanal alanı ve kanala göre gruplama gerekir. “Reklama harcadığım para satışa ve kazanca ne kattı?” sorusu için reklam gideri ve satışla ilişkilendirme verisi gerekir.

### 10 temel soru için geliştirme sırası

| Öncelik | Soru | Yapılacak iş |
|---|---|---|
| 1 | **Bu ay ne kadar satış yaptım?** | Terminal akışı tamamlandı. Ay başından bugüne satış tutarı ve dönem tarihleri gösteriliyor. |
| 2 | **Bu ay bana ne kadar kaldı?** | Terminal akışı hazır. Dosyadaki kârı veya doğrulanmış giderlerle hesaplanan kalan tutarı ve dayanağını gösteriyor. |
| 3 | **Bu ay kaç sipariş aldım?** | Terminal akışı tamamlandı. Sipariş kimliği, sipariş başına tek satır ve günlük özet biçimleri örnek dosyalarla canlı modelde doğrulandı. |
| 4 | **Bu ay kaç adet ürün sattım?** | Terminal akışı hazır. İlk cevap, veri uygunsa günlük ve ürün bazında adet tablolarını öneriyor. |
| 5 | **Bu ay sipariş başına ortalama kaç liralık satış yaptım?** | Terminal akışı hazır. Uygun dosyada aynı dönem ve kapsamın toplam satış tutarı sipariş sayısına bölünüyor. |
| 6 | **Geçen aya göre satışlarım arttı mı?** | Bu ayın satışını geçen ayın aynı uzunluktaki kısmıyla karşılaştır. İki tarih aralığını göster. |
| 7 | **Bu ay hangi ürünlerde zarar ettim?** | Tek başına veya kâr cevabının devamında çalışıyor. Ürünün toplam kâr veya zararını ve zarar yazan satışların tutarını ayrı gösteriyor. |
| 8 | **Bu ay en çok hangi ürün sattı?** | Adet veya satış tutarı ölçüsünü sorudan belirle. Belirsizse kullanıcıya sor. |
| 9 | **Bu ay en çok hangi üründen kâr ettim?** | Ürünleri dönem içindeki toplam kâra göre sırala ve kârın dayandığı alanları belirt. |
| 10 | **Bu ay en çok hangi ürün iade edildi?** | Mevcut iade akışı öne çıkan ürünü ve sıralama ölçüsünü gösteriyor. Adet bilgisi eksikse kayıt sayısı kullanılıyor. |

Sıradaki geliştirme adımı bu ayın satışını geçen ayın aynı uzunluktaki kısmıyla karşılaştırmak.
İndirim, uzun dönem eğilimi ve ayrıntılı ürün filtreleri temel soru setinden sonra ele alınacak.
Aynı mağazadan kişisel bilgileri çıkarılmış satış ve iade Excel’leri geldiğinde Trendyol iade listesi, satış eşleşmesi ve adet bazlı oran gerçek dosyalarla ayrıca kontrol edilecek.

Her soru ailesi için aynı isteğin birkaç günlük söylenişini dene. Sonucu kaynak dosyayla karşılaştır. En azından eksik sütun, seçilen dönemde kayıt bulunmaması ve önceki cevabın tarih aralığını koruyan takip sorusu örneklerini kontrol et. Ay başından bugüne özeti için kâr, zarar ve başa baş durumlarını da dene.

Resmi kaynaklar: [Windows kurulumu](https://docs.ollama.com/windows), [Qwen3 4B](https://ollama.com/library/qwen3:4b), [yapılandırılmış çıktı](https://docs.ollama.com/capabilities/structured-outputs).
