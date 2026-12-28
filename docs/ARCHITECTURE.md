# Mimari: doğal dilde soru → tool calling → Python hesabı

Bu belge, kullanıcının Türkçe sorusunun cevaba nasıl dönüştüğünü anlatır. Kapsam, native tool calling kullanan soru akışıdır (`src/sales_tools.py`).

**Ana ilke: model seçer, Python hesaplar.** Model hiçbir hesap yapmaz ve hiçbir rakam üretmez. Yalnızca tek bir aracı (`query`) hangi argument'lerle çağıracağını seçer. Dosyayı okumak, dönemi çözmek, hesaplamak ve cevap metnini yazmak Python'un işidir.

Belge boyunca tek bir örnek soru kullanılır:

> **"Geçen ay en çok satan 3 ürün hangisi?"** (bugün: 10 Aralık 2026)

---

## Akışın tamamı

```
Kullanıcı
   │  "Geçen ay en çok satan 3 ürün hangisi?"
   ▼
┌──────────────┐
│ Kapı         │  cli.py  ·  api.py (Trendyol dosyaları)  ·  web arayüzü (planlanan)
└──────────────┘
   │  answer_with_tools(soru, dosya, ayarlar, bugün)
   ▼
┌──────────────────────────────────────────────────────────────────────┐
│ Beyin: src/sales_tools.py                                             │
│                                                                      │
│  1. build_payload     soru + system prompt + query şeması            │
│  2. send              OpenRouter API → model                         │
│  3. parse_tool_calls  modelin çağrısını doğrula (enum, zorunlu alan)  │
│  4. resolve_period    dönem formu → gerçek tarihler                  │
│     resolve_filters   "Ankara'da" → dosyadaki gerçek etiket          │
│  5. run_tool_calls    argument'lere göre hesap fonksiyonunu seç       │
│  6. hesap             dosyayı oku ve hesapla                          │
│  7. cevap             yuvaları seç, kısa metni ve düğmeleri yaz       │
└──────────────────────────────────────────────────────────────────────┘
   │
   ▼
Cevap: kısa metin + en fazla bir tablo ya da grafik + düğmeler + ayrıntı
```

---

## 1. Model ile Python arasındaki sınır

| Model | Python |
|---|---|
| Soruyu okur | Dosyayı okur |
| `query` aracını ve argument'lerini seçer | Argument'leri doğrular |
| Dönemi bir **form** olarak yazar (`months_ago: 1`) | Formu **gerçek tarihlere** çevirir |
| Hiçbir kodu ve dosyayı görmez | Hesabı yapar ve cevap metnini yazar |

Model ile Python arasında yalnızca metin gidip gelir. Model bir şey çalıştırmaz. Yalnızca "şu aracı şu argument'lerle çalıştırın" diye bir istek yazar.

## 2. İstek ve cevap

**Modele giden istek (payload):**

```
model:    deepseek/deepseek-v4-flash
messages: [system: kurallar, user: "Geçen ay en çok satan 3 ürün hangisi?"]
tools:    [query aracının şeması]
```

Payload'u kapı değil, beyin hazırlar (`build_payload`). Kapı soruyu yalnızca düz metin olarak iletir.

**Modelden gelen cevap:**

```
tool_calls: query(
    metric   = "sales",                                       ← "satan"
    period   = {"type": "relative_month", "months_ago": 1},   ← "geçen ay"
    group_by = "product",                                     ← "ürün"
    order    = "desc",                                        ← "en çok"
    limit    = 3                                              ← "3"
)
```

Her argument, sorudaki bir ifadeden gelir.

## 3. Araç şeması: `query`

Tek bir araç vardır. Bilgi aracın adında değil, argument'lerinde taşınır.

| Argument | Zorunlu | Değerler | Görevi |
|---|---|---|---|
| `metric` | ✅ | `enum`, satış dosyasından: sales, units, profit, returns, orders, margin, avg_order_value, return_rate; Trendyol ekstresinden: payout, commission, shipping, discounts, tax, store_fees, deductions (toplam kesinti) | Hangi ölçü |
| `period` | ✅ | 10 tipli form: relative_month, relative_day, date, month, year, year_to_date, range, last_n, same_days_last_month, unspecified | Hangi dönem |
| `compare_to` | | `period` ile aynı form | Karşılaştırılan önceki dönem |
| `group_by` | | `enum`: product, category, region, month | Sıralama veya aylık trend |
| `breakdown` | | `enum`: product, category, region | Aylık trendi gruplara ayırma |
| `order` | | `enum`: desc, asc | En çok / en az |
| `limit` | | 1–50 | Kaç satır |
| `filters` | | product / category / region ad listeleri | Belirli bir ürün, kategori veya şehirle sınırlama |
| `only` | | `enum`: negative, positive | Sıralamada yalnızca zararda (düşen) veya kârda (artan) olanlar |
| `sort_by` | | `enum`: value, change, drop, rise | Gruplu karşılaştırmada yeni değere, farka, düşene veya artana göre sıralama |

- **`enum`**, modelin yazabileceği değerleri sınırlar. Böylece model kelime uyduramaz.
- **`required`**, her çağrıda yazılması gereken alanları belirtir. Dönem söylenmemişse model `period.type = "unspecified"` yazar.

**Neden tek araç?** Önceki tasarımda her ölçü ayrı bir araçtı (`get_total_sales`, `get_net_profit`...). Her birinin argument'i yalnızca "bu ay" ve "geçen ay" alabiliyordu. "Ankara'da en az kâr eden 2 kategori" gibi bir soru, o tasarımda ayrı ayrı araçlar gerektirirdi. Tek araçta ise argument'lerin bir birleşimidir.

## 4. Model argument'leri nasıl seçer: açıklamalar

Model, bir argument'i ne zaman kullanacağını şemadaki `description` metinlerinden ve system prompt'tan öğrenir. Örneğin `group_by` açıklamasında şu satır bulunur:

```
'satışlarım aylara göre nasıl gidiyor' → month
```

Python bu açıklamaları okumaz, bunlar yalnızca model içindir. Bir argument'in anlamı iki ayrı yerde, iki biçimde yazılıdır:

| | Model için | Python için |
|---|---|---|
| `metric` | `enum` + `description` | `METRICS` sözlüğü |
| `period` | `description`: "bu ay=0, geçen ay=1" | `period_resolver.py` |

## 5. Kelimeden fonksiyona: `METRICS` sözlüğü

Model `"sales"` yazar, Python bu metni bir fonksiyona çevirir:

```python
METRICS = {
    "sales":  (..., satış hesabı),
    "profit": (..., kâr hesabı),
    ...
}
fonksiyon = METRICS[call["metric"]]
```

Model `METRICS`'i görmez. Bağlantıyı aynı kelime kurar. İki tarafın farklılaşmaması için şemadaki `enum` doğrudan sözlükten üretilir:

```python
'metric': {'type': 'string', 'enum': list(METRICS), ...}
```

## 6. Fonksiyon seçimi

Hangi hesabın çalışacağını önce `group_by` (ve `breakdown`, `compare_to`), sonra `metric` belirler (`run_tool_calls`):

| Durum | Çalışan fonksiyon | Dosya |
|---|---|---|
| `breakdown` var | `breakdown_trend_answer` | `query_breakdown.py` |
| `group_by = month` | `trend_answer` | `query_trend.py` |
| `group_by` = product / category / region | `ranked_answer` | `query_rank.py` |
| ↳ ve `compare_to` var | `grouped_compare_answer` | `query_breakdown.py` |
| `group_by` yok | `METRICS[metric]` (tek toplam) | `period_sales.py`, `period_profit.py`... |
| `metric` bir oran (margin, avg_order_value, return_rate) | `ratio_*` karşılıkları | `query_ratios.py` |
| `metric` bir para ölçüsü (payout, commission, shipping...) | `money_result` | `query_money.py` |

Örnek soruda `group_by = "product"` olduğu için `ranked_answer` çalışır. Diğer argument'ler o fonksiyona bilgi olarak geçer: `metric` neye göre sıralanacağını, `order` sıralamanın yönünü, `limit` de kaç satır gösterileceğini belirler.

`only` ve `sort_by` yeni bir fonksiyon açmaz; aynı fonksiyona geçen birer ayardır. `only`, sıralanmış listeyi işarete göre süzer (`ranked_answer`, `ratio_ranked_answer`, `grouped_compare_answer`). `sort_by = change` ise `grouped_compare_answer`'ın satırları yeni dönemin değeri yerine iki dönem arasındaki farka göre sıralamasını sağlar.

## 7. Hesaptan önce: doğrulama ve dönem çözme

Model yanılabilir. Bu yüzden Python, hesaba başlamadan önce şunları yapar:

1. **Doğrulama** (`parse_tool_calls`): bilinmeyen bir araç, `enum` dışı bir değer ya da eksik bir zorunlu alan varsa hiçbir hesap yapılmaz.
2. **Yıl ve ay kontrolü** (`choose_tools`): sorudaki yıllar ve aylar, modelin yazdığı formla karşılaştırılır. Örneğin model "Mart 2025" sorusunda yılı unutursa düzeltilir. Düzeltilemiyorsa kullanıcıya sorulur.
3. **Dönem çözme** (`resolve_period`): form, bugünün tarihine göre gerçek tarihlere çevrilir.
   - `months_ago: 1` → 1 Kasım – 30 Kasım 2026
   - `months_ago: 0` → 1 Aralık – 10 Aralık 2026. Devam eden ay bugünde kesilir.
4. **Filtre çözme** (`resolve_filters`): "Ankara'da" ifadesi dosyadaki `Ankara` etiketiyle eşleşir. Dosyada olmayan bir ad gelirse kullanıcıya sorulur.

Bir sorun çıktığında sistem tahmin yürütmez, kullanıcıya sorar. Yanlış bir rakam göstermektense soru sormak tercih edilir:

| Durum | Davranış |
|---|---|
| Toplam sorusunda dönem yok ("Ne kadar sattım?") | "Hangi dönemi soruyorsun?" |
| Sıralama sorusunda dönem yok ("En çok satan ürünler?") | Dosyanın tamamı kullanılır |
| Dönem gelecekte | Hesap yapılmaz, açıklanır |
| Dönemde hiç kayıt yok | Bu durum açıkça söylenir, 0 gösterilmez |

## 8. Ölçme: değerlendirme seti (`eval/`)

Modelin doğru seçim yaptığı varsayılmaz, ölçülür.

```powershell
.venv\Scripts\python -m eval
```

122 sabit soru gerçek modele sorulur (22 Aralık 2026 sonucu: 121/122). Her soru için üç kontrol yapılır:

1. **Çağrı:** Model beklenen argument'leri mi yazdı?
2. **Rakam:** Sonuç, `eval/data.py` içinde ayrı ve bağımsız yazılmış bir pandas hesabıyla aynı mı?
3. **Davranış:** Cevaplanamayacak sorularda hesap yerine kullanıcıya soruyor mu?

Bir açıklama, model ya da hesap kodu değiştiğinde set baştan sona tekrar çalıştırılır ve sonuçlar karşılaştırılır. Örnek: 8 Aralık 2026 değerlendirmesi, en ucuz sağlayıcıların modeli fp4'e sıkıştırdığını ve bunun hatalara yol açtığını gösterdi. Sağlayıcılar fp8/bf16 ile sınırlandı ([model seçimi](MODEL_SELECTION.md)).

Cevap metninin okunabilirliği ayrıca denetlenir: en fazla 4 satır ve satırda en fazla 3 rakam. Kurallar [cevap kalıbında](../eval/CEVAP_KALIBI.md), denetimi `eval/answer_rules.py` içindedir.

## 9. Cevabın yazılması

Hesap bitince cevabı da Python yazar:

1. **Seçim** (`answer_selection.py`, `money_selection.py`): sonuçtan cevabın yuvaları doldurulur: ana rakam, kıyas, iade, not, tablo, grafik. Burada metin yoktur; yuvaların biçimi `contracts_v2.Selection` ile denetlenir.
2. **Metin** (`answer_writer.py`): yuvalardan 2–4 kısa satır ve düğmeler yazılır. İlk satır sorunun cevabıdır.
3. **Geç gelen siparişler** (`late_orders.py`): dönem ekstrenin son 7 gününe değiyorsa rakamın artabileceği söylenir.
4. **Ayrıntı** (`answer_detail_parts.py`): listenin uzun hâli, notlar ve hesabın nasıl yapıldığı.

Aynı cevap `contracts_v2.AnswerResponse` olarak da üretilir; içinde her sonucun durumu ve kapsamı vardır. API metni, tabloyu ve grafik tarifini ayrı alanlarda döndürür.

## 10. Kısa özet ve sayı bekçisi

Kısa kalıbı henüz olmayan sorularda modele tek bir ek istek gidebilir (`src/summary.py`). Yuvalardan yazılan cevaplarda ve API'de bu istek yapılmaz. İstekte araç yoktur; yalnızca soru ve Python'un yazdığı cevap bulunur. Model bu cevabı 1-3 cümleyle özetler. Model yine hesap yapmaz: özetteki rakamlar cevaptan kopyalanır.

**Sayı bekçisi.** Özetteki her rakam, modele gönderilen cevapta veya soruda **değer olarak** birebir geçmelidir. `1.500 TL` ile `1500 TL` veya `%60` ile `%60,00` aynı değer sayılır; `1,6 kat`, yuvarlanmış `%59,9` veya iki ayın modelce toplanmış hali sayılmaz. Bekçi şu durumlarda özeti atar ve kullanıcı yalnızca şablon cevabı görür: tanınmayan bir rakam, "4 bin" gibi kısaltma, 600 karakteri aşan metin, yarım kalmış veya araç çağıran cevap, bağlantı hatası.

| Modele gider | Modele gitmez |
|---|---|
| Soru, hesaplanan toplamlar, sıralamadaki grup adları ve değerleri, "Öne çıkanlar" | Dosyanın satırları, dosya adı ve sütun adları ("Dayanak:" paragrafları çıkarılır) |

- Yalnızca tamamen hesaplanmış (`status: ok`) cevaplar özetlenir. Özet sohbet geçmişine girmez.
- `answer_with_tools(..., summarize=False)` varsayılan olarak kapalıdır; açıp açmamaya kapı karar verir. Terminalde özet varsayılan olarak açıktır: `--no-summary` veya `.env` içindeki `SALES_SUMMARY=off` ile kapatılır.
- Bekçi rakamların doğru olduğunu garanti eder, cümlenin anlamını garanti etmez. Bu yüzden şablon cevap her zaman özetin altında "Ayrıntılar" başlığıyla gösterilir.
- Ölçüm: `python -m eval --summary` her cevaba özet ister ve bekçiyi geçme oranını raporlar.

## 11. Kapılar

Kapı soruyu alır, beyne (`answer_with_tools`) verir ve cevabı gösterir. Kapıda hesap yapılmaz.

| Kapı | Dosya | Bu akışa bağlı mı? |
|---|---|---|
| Terminal | `src/cli.py` | ✅ `ask-ai --tools` ile; `--interactive` ile sohbet |
| Masaüstü uygulaması | `src/app.py` | ❌ Dosya yükleme ve rapor üretme |
| Yerel API, Trendyol uçları | `src/api.py`, `src/trendyol_answers.py` | ✅ `POST /v1/trendyol/questions` |
| Yerel API, `/v1/datasets` | `src/api.py` | ❌ Yapılandırılmış istek alır |

**Sohbet hafızası.** Hafızayı model değil Python tutar. `answer_with_tools` her cevapta bir `conversation` listesi döndürür; kapı bunu bir sonraki soruda `history` olarak geri verir (terminalde `tool_conversation` bunu yapar). Python bu listeyi `history_messages` ile OpenAI mesajlarına çevirir:

```
system:    kurallar (+ geçmiş varsa takip kuralları)
user:      "Kasım'da en çok satan 3 ürün"
assistant: tool_calls → query(metric=sales, period=Kasım, group_by=product, limit=3)
tool:      "Sonuç kullanıcıya gösterildi."      ← rakam ve ürün adı yok
user:      "Peki Ekim?"
```

- Yalnızca son 3 tur gönderilir (`MAX_TURNS`).
- Takip kuralları (`FOLLOW_UP_RULES`) yalnızca geçmiş varsa prompt'a eklenir. Her istekte gönderildiklerinde tek soruların çoğu araçsız döndü (eval 45/83).
- Yıl hizalaması sohbetteki bütün sorulara bakar ("2025 Kasım satışım" → "bir de kârı" yılı korur). "Sorudaki her ay/yıl kullanıldı mı" kontrolü yalnızca yeni soruya bakar ("Peki Ekim?" Kasım'ı kullanmak zorunda değildir).

Beyin kapılardan ayrı tutulduğu için yeni bir kapı (web arayüzü, mesajlaşma botu) eklemek beyni değiştirmeyi gerektirmez. Sıradaki kapı web arayüzüdür ([yol haritası](ROADMAP.md)).

## 12. Veri okuma

Rakamlar kullanıcının yüklediği CSV veya Excel dosyasından gelir. `src/importing.py` dosyayı okur ve onaylanmış sütun eşlemesine göre alanları yerleştirir: tarih, satış, kâr, ürün, kategori, şehir... Model dosyayı hiçbir zaman görmez.

Dosyanın sipariş biçimi de bu ayarda durur (`ImportConfig.orders`): siparişler sipariş numarasıyla mı, satırla mı, günlük özet sütunuyla mı sayılır ve tutar her ürün satırında tekrar eden sipariş toplamı mıdır. Bu, sorunun değil dosyanın özelliği olduğu için `query` aracında değil dosya ayarındadır; model onu hiç görmez. `order_options` ayarı hesap fonksiyonlarının argümanlarına çevirir. Ayarla doğru hesaplanamayan dökümlerde `_order_format_limit` yanlış rakam yerine nedenini söyler.

**Trendyol dosyaları** için eşleme onayı gerekmez:

```
yüklenen Excel
   │  trendyol_files        başlıklardan tanı: ekstre mi, ürün listesi mi?
   ▼
trendyol_statement          satırları ortak hareket biçimine çevir
trendyol_products           barkod → ürün adı
   │
   ├─ trendyol_sales_table  satış ve iadeler (soru motorunun okuduğu tablo)
   └─ trendyol_money_table  hakediş, komisyon, kargo ve diğer kesintiler
   ▼
trendyol_store              oturum boyunca sakla, ekstre toplamıyla karşılaştır
trendyol_answers            soru ve genel bakış
```

Satış sipariş gününe, iade ve hakediş işlem gününe göre sayılır.

---

## Dosya haritası

| Dosya | Görevi |
|---|---|
| `src/sales_tools.py` | Şema, system prompt, doğrulama, fonksiyon seçimi, `answer_with_tools` |
| `src/llm_openrouter.py` | OpenRouter'a istek (model, sağlayıcı kısıtları, `max_tokens`) |
| `src/answer_selection.py`, `src/money_selection.py` | Sonuçtan cevabın yuvaları |
| `src/answer_writer.py` | Yuvalardan kısa metin ve düğmeler |
| `src/answer_detail_parts.py` | Cevabın ayrıntı bölümü |
| `src/late_orders.py` | Ekstrenin son günlerindeki eksik siparişler |
| `src/contracts_v2.py`, `src/answer_v2.py` | Sorgu ve cevabın ikinci sürüm sözleşmesi |
| `src/answer_package.py`, `src/day_package.py`, `src/presentation.py` | Yuvalı kalıbı olmayan soruların cevabı |
| `src/summary.py` | Kısa model özeti ve sayı bekçisi |
| `src/insights.py` | "Öne çıkanlar": değişimin kaynağı, dönemin sırası, yoğunlaşma |
| `src/period_resolver.py` | Dönem formu → tarih aralığı, yıl/ay kontrolleri |
| `src/query_filters.py` | Ürün/kategori/şehir adlarını dosyadaki etiketlerle eşleme |
| `src/query_rank.py` | Ürün/kategori/şehir sıralaması |
| `src/query_trend.py` | Aylık trend |
| `src/query_breakdown.py` | Gruplara ayrılmış trend ve gruplu dönem karşılaştırması |
| `src/query_ratios.py` | Marj, ortalama sipariş tutarı, iade oranı |
| `src/query_money.py` | Hakediş, komisyon, kargo ve diğer kesintiler |
| `src/period_*.py`, `returns.py`, `order_counts.py` | Tek toplam hesapları |
| `src/trendyol_*.py` | Trendyol dosyalarını tanıma, okuma, saklama ve cevaplama |
| `src/api.py`, `owned_datasets.py`, `sessions.py`, `resources.py` | Yerel API, oturum ve kaynak sınırları |
| `src/importing.py` | Dosya okuma ve sütun eşleme |
| `eval/` | Değerlendirme seti: sorular, bağımsız beklenen değerler, rapor |

## Eski akış

Projenin ilk soru akışı (`src/intent_ollama.py`, `src/intent_ai.py`) tool calling kullanmaz. Modelden prompt'taki örneklere göre bir JSON kararı yazmasını ister. `ask-ai` komutu `--tools` verilmezse bu yolu kullanır.
