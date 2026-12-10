# Herkese açık kullanım ve yayın planı

## Yerelde hazır olanlar

- Yeteneğe göre çalışan CSV/XLSX içe aktarma, yeniden kullanılabilir ve gözden geçirilmiş eşlemeler, yerel ayar ve iade kuralları, para birimine göre ayırma ve şeffaf kalite raporları.
- Yerel bir masaüstü dosya/eşleme iş akışı, HTML/JSON sonuçları, kurulabilir Python paketi giriş noktaları ve açıkça sentetik olduğu belirtilen demo dosyaları.
- Otomatik analiz, içe aktarma ve rapor testleri, kaynak dosyaların korunması ve mevcut Superstore vaka çalışması notebook'u.

## Herkese açık yayından önce

1. Proje sahibinin açık bir kod lisansı seçmesi gerekiyor; sahip adına hiçbir fikrî mülkiyet lisansı belirlenmedi. Superstore verisinin yeniden dağıtım hakları ve indirme kaynağı ayrı bir konudur ve doğrulanmamıştır. Sentetik örnekler, gerçek veriyi içermeden iş akışını gösterebilir.
2. Hedef kullanıcılardan 3–5 kişi ve onların hassas olmayan örnek dışa aktarımlarıyla kısa bir pilot yapılmalı. Pilot; eşleme terimlerini, tarih ve indirim ayarlarını ve raporun anlaşılırlığını doğrulamalı. Başarı ölçütü: kullanıcıların kodda değişiklik yapmadan akışı tamamlaması ve sonuçların paydasını ve sınırlarını açıklayabilmesi.
3. Türkçe ve İngilizce rapor/arayüz dili seçenekleri, erişilebilir renkler ve metinler, klavyeyle gezinme, küçük ekran düzeni ve işe yarar hata mesajları kullanıcı kabul testlerinden geçmeli. İnsanların gerçek kullanımı, programatik bir duman testinden daha geniştir.
4. İmzalı ya da başka bir yolla doğrulanmış bir Windows çalıştırılabilir dosyası veya kurulum programı, Python kurma engelini ortadan kaldırır. Bu; ayrı paketleme, güncelleme, bütünlük ve antivirüs kontrolleri gerektirir. Mevcut wheel bağımsız bir çalıştırılabilir dosya değil, kurulabilir bir Python paketidir.
5. Belgeler şunları içermeli: 2 dakikalık bir tanıtım, birbirinden farklı üç sentetik kaynak şeması, örnek rapor ekran görüntüleri, destek ve sorun bildirme şablonları ve bir uyumluluk/bilinen sınırlar tablosu.
6. Sürümlü yayınlar ayrı bir adım olarak kalır. Yapılandırılmış barındırılan test iş akışı push ve pull request'lerde çalışır; sonuçları yerel kontrollerden ayrı raporlanır. Barındırılan bir uygulama dağıtımı veya veri kümesi yeniden dağıtımı buna dahil değildir.

## Ürün konumlandırması

İlk hedef kitle, tablo biçiminde satış dışa aktarımları olan ve açıklanabilir, yerel bir rapora ihtiyaç duyan kişilerdir: küçük işletmeler, öğrenciler ve analistler. Ürün her türlü veriyi analiz ettiğini iddia etmemelidir. Güvenilir alan eşlemesine sahip, odaklı bir satış kullanımı; evrensel ama güvenilmez yorumlardan daha faydalıdır.

Sonraki yetenekler pilottan gelen kanıtlara göre eklenebilir: tarih/segment filtreleri, kaydedilmiş profillerle tekrar çalıştırma karşılaştırmaları, kaynağa özgü içe aktarma şablonları ve seçilen tabloların dışa aktarımı. Bir dil modeli arayüzü isteğe bağlıdır. İş tanımları, aritmetik veya nedensel açıklamalar uydurmak yerine belirlenimci sonuçları açıklamalıdır.


### Gözlenen dağıtım sınırı

Temiz ortamda kurulum başarılı oldu, ancak pandas yeni bir yerel DLL yüklediğinde çalıştırma Windows Uygulama Denetimi tarafından engellendi. Hiçbir güvenlik ayarı değiştirilmedi. Mevcut ortamdaki testler geçiyor; temiz kurulumda çalışma anı kabulü bir yayın kapısı olarak kalıyor. Onaylanmış mevcut bağımlılıklarla yapılan paketleme testleri, temiz bir bağımlılık kurulumunun başarılı sayılması için yeterli değildir.
