# Genel veri rehberi

> Trendyol ekstresi ve ürün listesi bu eşleştirmeyi gerektirmez: [Trendyol dosyaları](FIRST_API_FLOW.md#trendyol-dosyaları).

Bu akış, alan anlamları onaylanmış satış kayıtlarını analiz eder. Rastgele muhasebe, anket, sağlık veya satışla ilgisi olmayan veri setlerini kendiliğinden anlamaz. Her kayıt, kullanıcının belirttiği düzeyde tek bir gözlem kabul edilir; ham satırlar kendiliğinden sipariş sayılmaz.

## Masaüstü kullanımı

Ortam kurulduktan sonra yerel masaüstü uygulaması `python -m src.app` komutuyla veya depodaki `start_app.cmd` ile başlar. Paket olarak kurulduğunda `sales-analyst-desktop` komutu da gelir.

1. **Dosya seç ve raporu aç** bir CSV veya XLSX dosyası alır. Tanıdığı sütun başlıklarını kullanır ve yaygın sayı ve tarih biçimlerini denetler. Otomatik yol önce UTF-8'i dener. Windows-1252 ve Windows-1254 ile aynı biçimde okunan CSV metinlerini de kabul eder. Excel'de ilk sayfadan başlar.
2. Satış sütunu ve biçimler belirlenebiliyorsa uygulama, kullanıcının ana klasöründeki `AI Sales Analyst/Raporlar` altına tek başına açılabilen bir HTML raporu kaydeder ve tarayıcıda açar. **Satış keşfi** ürünler, satış toplamları ve gözlenen tarihlerle başlar. Ürün önizlemesi net satışa göre en fazla on grubu listeler; varsa net adedi de gösterir. Ayrıntılı analiz, tam tablolar, grafikler ve veri kalitesi açılır bölümlerdedir. Doğrulamadan geçemeyen kayıtlar varsa kalite ayrıntıları hemen açılır.
3. Ayar belirsizse uygulama **Gelişmiş ayarlar** ekranını açar ve tanıdığı alanları korur. Gelişmiş akış başka CSV kodlamalarını, Excel sayfası seçimini, dönem karşılaştırmalarını, kaydedilmiş JSON profillerini ve açıkça belirtilen sipariş gideri ayarlarını da destekler. Onay kutusu, rapor üretilmeden önce elle yapılan ayarları onaylar.

Hesap, dış dil modeli, sunucuya yükleme veya API anahtarı gerekmez. HTML ve JSON çıktıları işletme sonuçlarını içerdiği için bilinçli olarak paylaşılmalıdır.

## Komut satırı akışı

```powershell
python -m src.cli inspect examples/minimal_sales.csv --template work/draft.json
python -m src.cli analyze examples/minimal_sales.csv --config work/draft.json --confirm-mapping --save-config work/reviewed.json --output work/report.html --json-output work/report.json
python -m src.cli analyze examples/minimal_sales.csv --config work/reviewed.json --output work/next_report.html
```

`inspect` komutu onaylanmamış bir taslak oluşturur. İlk `analyze` komutu ancak taslaktaki alan anlamları ve biçimler gözden geçirildikten sonra çalıştırılmalıdır. Kaydedilen onaylı ayar, aynı sütun düzenindeki dosyalarda bu adımı tekrarlamayı gereksiz kılar. Komut satırı çıkış kodları: 0 hazır; 1 geçersiz istek veya ayar ya da okuma/yazma hatası; 2 veriler dikkat gerektirdiği için yalnızca kalite raporu üretildi.

## Analiz gereksinimleri

| Analiz | Eşlenmesi gereken alanlar |
|---|---|
| Satış özeti | sales |
| Aylık ve takvim ayı satışları | sales, date |
| Ürün satışları | sales, product_id ve/veya product |
| Kategori veya bölge satışları | sales, category veya region |
| Kâr ve kâr marjı | sales, profit |
| Ürünlerde brüt zarar yoğunlaşması | profit, product_id ve/veya product; içe aktarma için sales yine gerekir |
| İndirim dağılımları | discount, profit; içe aktarma için sales yine gerekir |
| İndirim aralığına göre kârlılık | sales, profit, discount |

Sipariş numarası isteğe bağlıdır. Ortalama sipariş tutarı yalnızca kullanılabilir sipariş numaraları varsa hesaplanır. Boş grup etiketleri ilgili gruplamayı kapatır; uydurma kategori atanmaz. Kâr, satıştan veya anlamı belirsiz bir maliyet sütunundan çıkarılmaz.

## Sipariş biçimi (Türkçe soru akışı)

Dosyalar siparişi farklı biçimlerde yazabilir. Bu, sorunun değil dosyanın özelliğidir; bu yüzden eşleme ayar dosyasında (`mapping.json`) bir kez onaylanıp saklanır. Ayar yoksa siparişler benzersiz sipariş numarasıyla sayılır ve tutarlar satır satır toplanır.

```json
"orders": {"count": "order_id", "column": null, "total_per_order": true}
```

| Alan | Değer | Anlamı |
|---|---|---|
| `count` | `order_id` (varsayılan) | Siparişler benzersiz sipariş numarasıyla sayılır |
| | `rows` | Sipariş numarası yok; her satır bir sipariştir |
| | `column` | Günlük özet dosyası; o günün sipariş sayısı `column` alanında adı verilen sütundadır |
| `total_per_order` | `true` | Satış tutarı siparişin toplamıdır ve siparişin her ürün satırında tekrar eder; tutar sipariş başına bir kez sayılır. Sipariş numarası gerekir. |

Terminalde `--one-row-per-order`, `--order-count-column SÜTUN` ve `--sales-total-per-order` bayrakları `--tools` ile de kullanılabilir. Bayraklar o çalıştırma için kayıtlı ayarın üstüne yazılır, ayar dosyasını değiştirmez.

Sınırlar: Bu biçimler dönem toplamlarında (satış, kâr, sipariş sayısı) ve iki dönem karşılaştırmasında kullanılır. Tutar sipariş toplamıysa ürün, kategori, bölge veya ay bazındaki tutar dökümleri ve oranlar; sipariş numarası yoksa sipariş sayısı dökümleri ve ortalama sipariş tutarı hesaplanmaz. Sistem bu durumda yanlış rakam göstermek yerine nedenini söyler ve sorulabilecek dönem toplamını önerir.

## Pilotta ürün kârlılığı

Giderli pilot profili tek para birimi ve sipariş kalemi düzeyindeki bir dosya kullanır. Sipariş numarası, tarih, ürün kodu, adet, net satış, ürün maliyeti, komisyon ve işletmenin ödediği kargo eşleştirilir. Birim liste fiyatı ve satır indirim tutarı, satış tutarıyla uzlaşıyorsa fiyat ve indirim etkileri ayrı gösterilir.

1. Kaynaktaki birkaç çok ürünlü sipariş için komisyonu ve kargoyu pazaryeri panelindeki kesinti toplamlarıyla ayrı ayrı karşılaştırın. Dosyada görünen eşit tutarlar tek başına tekrar kanıtı değildir.
2. Masaüstünde gider sütunlarını eşleştirip kayıt biçimlerini seçin. Ürün maliyeti birim veya satır tutarı olabilir. Komisyon ve kargo için ürün satırı, her satırda tekrarlanan sipariş toplamı veya yalnızca bir satırda bulunan sipariş toplamı seçilebilir. **Giderleri sipariş bazında önizle** düğmesi kaynak tutarları ve hesaba alınan toplamları gösterir.
3. Bir sipariş gideri ürünler arasında mutlak satış payıyla dağıtılır. Tüm ürünlerin satış tutarı sıfırsa eşit pay kullanılır. Eksik veya yapılandırmayla tutarsız giderler doğrulama gerektirir. Satış ve iadesi aynı kimlikle karışan siparişlerde ortak gider ayrıştırılamıyorsa gider hesabı gösterilmez. İadeler etkinse gider iadeleri kaynakta işaretli olmalıdır.
4. Eşleştirmeyi doğrulayıp kaydedin. İki dönem seçerek HTML raporunda farkı, ürün etkilerini, ilgili siparişleri ve müdahale hesaplayıcısını açın.

Sentetik pilotu komut satırından çalıştırma:

```powershell
python -m src.cli analyze examples/pilot_profitability.csv --config examples/pilot_profitability_mapping.json --comparison examples/pilot_profitability_periods.json --output work/pilot_profitability.html --json-output work/pilot_profitability.json
```

Sentetik panel karşılıkları. SYN-100 için toplam komisyon 4.500 TRY ve kargo 3.000 TRY. SYN-200 için toplam komisyon 5.400 TRY ve kargo 5.520 TRY. Profil komisyonu satır bazında toplar ve tekrarlanan kargoyu bir kez sayar. SKU-A katkısı 4.000 TRY'den 2.400 TRY'ye iner. Adet etkisi +600 TRY, birim maliyet etkisi −1.320 TRY, kargo etkisi −880 TRY'dir. Bu doğrulama gerçek işletme mutabakatından ayrıdır.

## Biçim ve kural örnekleri

- `1.234,50`: ondalık virgül, binlik nokta. `1,234.50`: ondalık nokta, binlik virgül. Basamak gruplarının yeri denetlenir; hatalı gruplama reddedilir.
- CSV ayırıcıları ve kodlamaları açıkça belirtilir. UTF-8 olmayan Türkçe bir dosya cp1254 gerektirebilir; sistem birbiriyle uyumsuz kodlamalar arasında sessizce tahmin yürütmez.
- Varsayılan tarih biçimi ISO yıl-ay-gündür. `03/04/2026` gibi bir değer için gün/ay/yıl veya ay/gün/yıl biçimi onaylanmalıdır. Excel'in kendi tarih ve sayı hücreleri, ekranda görünen metin biçiminden bağımsız olarak korunur. Önbellekte değeri olmayan, hesaplanmamış formül hücreleri boş görünebilir; bunların kaynak çalışma kitabında çözülmesi gerekir.
- `%20` veya `20%` gibi yüzde indirimler için `percent`, `0.20` için `fraction` kullanılır. Excel'in yüzde hücreleri ekranda %20 görünse de çoğu zaman 0,20 saklar; yorumu önizleme ve seçilen birim belirler.
- `allow_returns` açılmadıkça negatif satışlar reddedilir. Açıldığında iadeler işaretiyle (eksi) kalır ve özgün satışla bağlantı varsayılmaz. Net satışı sıfır veya negatif olan gruplarda kâr marjı tanımsızdır.
- Birden fazla para birimi ayrı bölümlere ve toplamlara ayrılır. Döviz kuru uydurulmaz. Ayarda tek para birimi belirtilmişse ve kaynakla çelişiyorsa bu bir hatadır. Hiç para birimi tanımı yoksa etiketler dolar yerine "kaynak birimi" der.
- Geçersiz satır kuralı varsayılan olarak durmaktır (`stop`). Açıkça dışarıda bırakma (`exclude`) seçilirse dışarıda kalan her kaydın numarası yazılır ve sonucun kapsamı buna göre değişir. Birebir tekrar eden kayıtlar için uyarı verilir ama kayıtlar korunur; kendiliğinden tekilleştirme yapılmaz.
- Komut satırında rapor çıktıları girdi dosyalarının ve ayar dosyalarının üzerine yazamaz. HTML ve JSON çıktı yolları farklı olmalıdır. Kullanıcıdan gelen etiketler HTML'de güvenli biçimde kaçırılır (escape).

## Sınırlar

Bu, küçük ve orta boy tablo biçimindeki satış dökümleri için yerel bir erken sürümdür; kurumsal ölçekte denenmiş bir veri alma sistemi değildir. Henüz bellek veya satır sayısı garantisi ya da bağımsız bir kullanılabilirlik çalışması yoktur. Masaüstü sürümü Tk içeren bir Python gerektirir; bazı Linux kurulumlarında işletim sisteminin Tk paketi ayrıca kurulmalıdır. Windows'taki kurulum ve ayar duman testleri, platformlar arası tam kullanıcı testinin yerini tutmaz.

Masaüstü akışı Türkçedir. HTML raporunun satış keşfi özeti Türkçe, ayrıntılı analiz bölümleri, grafikler ve tanımlar ise şimdilik İngilizcedir. XLSX desteklenir; eski XLS dosyaları, birden fazla başlık satırı, birleştirilmiş hücreli işletme tabloları, satır düzeyine dönüştürülmesi gereken muhasebe dökümleri ve diğer dosya türleri kendiliğinden düzenlenmez. Sütun eşlemesi, insanın vermesi gereken bir iş tanımı kararı olarak kalır.
