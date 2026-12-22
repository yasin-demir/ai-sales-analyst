# Yayın planı

Proje bugün yalnızca yerel bilgisayarda çalışır. Bu belge, gerçek satıcılara açılmadan önce yapılacakları listeler. Ürünün sıradaki adımları [yol haritasındadır](ROADMAP.md).

## Hazır olanlar

- Trendyol ekstresi ve ürün listesinin tanınması, ekstre toplamıyla karşılaştırma, soru ve genel bakış uçları.
- Oturum sahipliği, süre sonu, silme ve kaynak sınırları.
- Dosyanın satırlarını modele göndermeyen, yalnızca veriyi saklamayan (ZDR) sağlayıcıları kullanan soru akışı.
- [MIT](../LICENSE) kod lisansı ve tamamen sentetik örnek dosyalar.

## Yayından önce

1. **Farklı satıcıların dosyaları.** Okuyucular az sayıda gerçek dosyayla denendi. Birkaç farklı mağazanın ekstresiyle tanınmayan satır türleri ve toplam farkları kontrol edilmeli.
2. **Kişisel veri (KVKK).** Aydınlatma metni, saklama süresi, silme hakkı ve yurt dışındaki model sağlayıcısına giden soru metni açıklanmalı. Hukuki metinler uzman görüşü ister.
3. **Hesap ve güvenlik.** Bugünkü oturum, gerçek kişi hesabı değildir. İnternete açılmadan önce giriş, istek sınırı, şifreli bağlantı ve işletim sistemi düzeyinde bellek sınırı gerekir.
4. **Kullanıcı denemesi.** 3–5 satıcı kendi dosyasıyla denemeli. Ölçüt: yardım almadan dosya yükleyip bir cevabı kendi sözleriyle doğru açıklayabilmeleri.
5. **Ekran kabulü.** Telefon düzeni, klavyeyle gezinme, renk karşıtlığı ve hata mesajları gerçek ekranda denenmeli.
6. **Sürüm.** İlk sürüm etiketi, değişiklik özeti ve geri dönüş planı.

## Kapsam dışı

- Superstore verisinin yeniden dağıtımı: kaynağı ve lisansı doğrulanmamıştır (bkz. [veri notları](../data/README.md)).
- Her tür veriyi analiz etme iddiası. Ürün satış dosyaları içindir.

## Açık dağıtım sorunu

Paket temiz bir Windows ve Python 3.13 ortamına kuruldu, ama Windows Uygulama Denetimi yeni indirilen bir pandas DLL dosyasını çalışma anında engelledi. Güvenlik ayarı değiştirilmedi. Bu yüzden temiz bir Windows kurulumunda çalışma henüz doğrulanmadı.
