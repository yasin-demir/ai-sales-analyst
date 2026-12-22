# Model seçimi

Bu belge, `query` tool'unu seçen beyin için şu ayarların neden seçildiğini anlatır:

- **Model:** `deepseek/deepseek-v4-flash` (OpenRouter)
- **Sağlayıcı:** yalnızca Cohere ve DeepInfra; ikisi de isteği saklamaz (ZDR) ve modeli fp8/bf16 çalıştırır
- **`max_tokens`:** 2048

Ayarlar `src/llm_openrouter.py` içindedir.

## Bugünkü sonuç

| Tarih | Soru sayısı | Değişiklik | Doğru |
|---|---|---|---|
| 8 Aralık 2026 | 62 | Model seçildi, fp4 sağlayıcılar çıkarıldı | 62/62 |
| 11 Aralık 2026 | 83 | Yalnızca ZDR sağlayıcılar: Cohere / DeepInfra | 81/83 / 82/83 |
| 22 Aralık 2026 | 122 | Trendyol para soruları ve yeni cevap kalıbı | 121/122 |

22 Aralık çalıştırması $0.014 tuttu (soru başı yaklaşık $0.0001) ve 145 saniye sürdü. Kalan soruda (#68) model istenen kırılımı atlayıp dönem soruyor; yanlış rakam üretmiyor.

**11 Aralık: ZDR.** Önceki sağlayıcı Baidu isteği saklamama güvencesi vermiyordu. İstek artık `zdr: true` ile yalnızca iki sağlayıcıya gider. Diğer ZDR sağlayıcıları 2–4 kat pahalı olduğu için dışarıda bırakıldı. Bedeli şu: ikisi birden çalışmazsa kullanıcı bağlantı hatası görür.

**18 Aralık: süre sınırı.** Altı istekten biri sağlayıcıda 60 saniye asılı kaldı. İstek artık 25 saniyede kesilir ve bir kez yeniden gönderilir.

Aşağıdaki bölümler modelin ilk seçildiği 8 Aralık ölçümünü anlatır.

## Nasıl ölçüldü

Ölçüm `python -m eval` ile yapıldı. O günkü değerlendirme seti 62 Türkçe sorudan oluşuyordu: dönem, karşılaştırma, sıralama, trend, filtre, oran ve davranış soruları. Her soru gerçek modele sorulur ve üç şey kontrol edilir:

1. **Çağrı:** Model doğru argument'leri yazdı mı?
2. **Rakam:** Sonuçtaki sayı, `eval/data.py`'nin bağımsız pandas hesabıyla aynı mı?
3. **Davranış:** Hesap yapılmaması gereken sorularda kullanıcıya soruyor mu?

Test verisi sabittir (sabit seed). Bugün 2026-12-08 kabul edilir.

## 8 Aralık sonuçları

| Kurulum | Doğru (62 soru) | 62 soru maliyeti | Sağlayıcı |
|---|---|---|---|
| GLM 5.3 Flash, en ucuz sağlayıcı (eski ayar) | 58/62 | $0.0057 | Relace (fp4) |
| GLM 5.3 Flash, yalnızca fp8/bf16 | 62/62 | $0.0128 | Baidu, Inceptron, Near AI (fp8) |
| **DeepSeek V4 Flash, fp8/bf16, max_tokens 2048 (seçilen)** | **62/62** | **$0.0061** | Baidu (fp8) |

Eski ayarda yanlış çıkan 4 soru (#31, #39, #41, #52) ayrıca dört kurulumda 4'er kez soruldu (16 deneme):

| Kurulum | Doğru / 16 |
|---|---|
| GLM 5.3 Flash, fp4 | 11 |
| GLM 5.3 Flash, fp8 | 16 |
| DeepSeek V4 Flash | 16 |
| Gemini 3.5 Flash Lite | 15 (soru başı ~8 kat pahalı) |

## Bulgular

**1. Sıkıştırılmış (fp4) sağlayıcılar doğruluğu düşürüyor.**
En ucuz sağlayıcılar modelin ağırlıklarını fp4'e sıkıştırarak çalıştırıyor. Bu durumda model, filtreyle birlikte sıralama istendiğinde ("İstanbul'da en çok satan 3 ürün") veya dönemsiz trend sorulduğunda `group_by` yazmayı unutuyordu. Ayrıca `temperature: 0` olmasına rağmen cevaplar çalıştırmadan çalıştırmaya değişiyordu.

Aynı model ve aynı prompt fp8 sağlayıcıda 62/62 verdi. Yani sorun prompt'ta değildi. Bu yüzden istek `provider.quantizations: ['fp8', 'bf16']` ile sınırlandı.

**2. DeepSeek düşünme token'ları `max_tokens` sınırına çarpıyordu.**
DeepSeek V4 Flash, tool'u çağırmadan önce düşünür (reasoning) ve bu token'lar `max_tokens`'a dahildir. 512 sınırında, aynı soru 8 kez sorulduğunda 2'sinde düşünme sınırı doldurdu ve cevap kesildi (`finish_reason: length`).

Sınır 2048'e çıkarıldı. Normal bir soru 150–400 token kullanır ve ücret kullanılan token kadardır. Bu yüzden maliyet değişmedi. Takılan bir soru en fazla yaklaşık $0.0004 tutar.

**3. Seçim gerekçesi.**
DeepSeek V4 Flash, eski ayarla aynı fiyata (soru başı yaklaşık $0.0001) tam doğruluk verdi. GLM 5.3 Flash fp8 ile de tam doğruluk verdi, ama 2,3 kat daha pahalı.

## Yeniden üretmek

```powershell
.venv\Scripts\python -m eval --present --summary
```
```powershell
.venv\Scripts\python -m eval --model z-ai/glm-5.3-flash --quant fp4
```
```powershell
.venv\Scripts\python -m eval --model z-ai/glm-5.3-flash --quant fp8,bf16
```

Yukarıdaki tablo bütün sağlayıcılara açık ayarla ölçüldü. Bugünkü kod yalnızca Cohere ve DeepInfra'ya izin verdiği için başka model veya fp4 denemesi sağlayıcı bulamayabilir; önce `src/llm_openrouter.py` içindeki `only` listesi değiştirilmelidir.

Her çalıştırma `eval/reports/` altına bir HTML ve bir JSON raporu yazar. Bu klasör git'e girmez.

## Sınırlar

- Her kurulum tam setle bir veya iki kez çalıştırıldı. Sonuçlar güçlü bir işarettir, istatistiksel kanıt değildir.
- OpenRouter'da fiyatlar ve sağlayıcılar değişir. Model veya prompt değiştiğinde set yeniden çalıştırılmalıdır.
