# Katkı rehberi

## Başlamadan

- Belgeler Türkçe, kod adları ve commit mesajları İngilizcedir. Commit başlığı `feat:`, `fix:`, `docs:`, `test:` veya `chore:` ile başlar.
- **Gerçek satış dosyası, ekran görüntüsü, ürün adı ya da rakam paylaşmayın.** Hata bildirimlerinde ve testlerde yalnızca uydurma veri kullanın.
- API anahtarını yalnızca `.env` dosyasında tutun; bu dosya Git'e girmez.

## Değişiklik yaparken

1. Kurulum için [README](README.md#kurulum) adımlarını izleyin.
2. `main` dalından yeni bir dal açın.
3. Davranış değişiyorsa test ekleyin. Beklenen rakamı elle hesaplayın; koddan kopyalamayın.
4. Testleri çalıştırın:

   ```powershell
   python -m unittest discover -s tests
   ```

5. Model, prompt veya `query` şeması değiştiyse değerlendirme setini de çalıştırın. Set OpenRouter anahtarı ister ve yaklaşık $0.014 tutar:

   ```powershell
   python -m eval --present --summary
   ```

6. `src/contracts.py` değiştiyse şemaları denetleyin: `python tools/export_question_schemas.py --check`

## Değişmeyen kural

Dil modeli rakam üretmez. Yeni bir cevap türünde de rakamı Python hesaplar ve metni Python yazar. Nedeni [mimari belgesinde](docs/ARCHITECTURE.md).
