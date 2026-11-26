# Anahtarsız yerel AI kullanımı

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

`--provider ollama` yerel modeli seçer. Bu seçenek olmadan eski OpenAI varsayılanı korunur. `--model` verilmezse `OLLAMA_MODEL`, o da yoksa `qwen3:4b` kullanılır. `.env` otomatik okunmaz. `--reference-date` işletmenin referans takvim tarihidir; dosyada bulunmayan aylar sıfır kabul edilmez.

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

```powershell
.\.venv\Scripts\python.exe -X utf8 -m src.cli ask-ai examples/synthetic_sales.csv --config examples/synthetic_mapping.json --reference-date 2026-04-05 --provider ollama --interactive --question "Son iki tamamlanmış ayda satış ve kâr nasıl değişti?"
```

İlk cevaptan sonra **Peki hangi ürünlerde?** yazın. Proje önceki iki ayı korur ve
dosyadaki kârı ürün bazında karşılaştırır. Ürün kimliği varsa aynı barkodu tek
ürün sayar, varsa tek anlamlı ürün adını da gösterir. Kayıt sayıları, dönem
toplamları ve ürün farkları cevapta yer alır. Adet bilgisi uygunsa asistan
en çok düşen ürünün net satış adedini karşılaştırmayı önerir. Boş bir satır
girmek veya giriş akışını sonlandırmak sohbeti kapatır. `--output` son yanıtı JSON
olarak kaydeder.

Etkileşimli dönem karşılaştırması, önce sonucu ardından aylık satış ve net kâr
toplamlarını yan yana bir tabloda gösterir. Teknik uyarılar sayısal JSON çıktısında saklanır. Ürün ve adet
takibinde Ollama, soruya ve analiz kapsamına göre kısa bir giriş üretebilir. İkinci çağrı yanıt vermezse hesaplanmış
cevap gösterilir. Masaüstü uygulamasında bu sohbet akışı yer almıyor.

## Giderlerden sonra üründen ne kalıyor?

Son tamamlanmış ayın ürün maliyeti, komisyon ve kargo verisi varsa aşağıdaki örneği çalıştırın.

```powershell
.\.venv\Scripts\python.exe -X utf8 -m src.cli ask-ai examples/pilot_profitability.csv --config examples/pilot_profitability_mapping.json --reference-date 2026-03-05 --provider ollama --interactive --question "Son tamamlanmış ayda kargo ve komisyon çıkınca hangi üründen ne kadar kaldı?"
```

Şubat 2026 örneğinde SKU-B’den 6.840 TL, SKU-A’dan 2.400 TL kalır. Asistan satış ve üç gideri
aynı tabloda gösterir. Satış tutarları farklıysa toplamda önde olan ürün ile satış parasının
daha büyük bir kısmını bırakan ürün ayrı ayrı açıklanabilir.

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

Resmi kaynaklar: [Windows kurulumu](https://docs.ollama.com/windows), [Qwen3 4B](https://ollama.com/library/qwen3:4b), [yapılandırılmış çıktı](https://docs.ollama.com/capabilities/structured-outputs).
