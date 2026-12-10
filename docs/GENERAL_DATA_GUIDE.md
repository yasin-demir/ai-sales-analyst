# General CSV/XLSX workflow

This workflow analyzes sales records with reviewed field meanings. It does not automatically understand arbitrary accounting, survey, medical, or unrelated datasets. Every input record is assumed to be one observation at the user's stated grain; raw rows are not automatically called orders.

## Desktop use

The local desktop app starts with `python -m src.app` or the repository's `start_app.cmd` after environment setup. An installed package also provides `sales-analyst-desktop`.

1. **Dosya seç ve raporu aç** accepts a CSV or XLSX file. It uses recognized headers and checks common number and date formats. The automatic path tries UTF-8 first. It also accepts CSV text decoded identically by Windows-1252 and Windows-1254, and starts with the first Excel sheet.
2. If the sales header and formats can be determined, the app saves a standalone HTML report in `AI Sales Analyst/Raporlar` under the user's home directory and opens it in the browser. **Satış keşfi** starts with products, sales totals and observed dates. The product preview lists up to ten groups by net sales and includes net quantity when available. Detailed analysis, full tables, charts and data quality are expandable. If records fail data validation, the quality details open immediately.
3. If the configuration is ambiguous, the app opens **Gelişmiş ayarlar** and keeps the fields it identified. The advanced workflow also supports other CSV encodings, Excel sheet selection, period comparisons, saved JSON profiles, and explicit order-expense settings. The review checkbox confirms manual settings before generating a report.

No account, external language model, server upload, or API key is needed. The HTML and JSON outputs themselves contain business results and should be shared intentionally.

## Command workflow

```powershell
python -m src.cli inspect examples/minimal_sales.csv --template work/draft.json
python -m src.cli analyze examples/minimal_sales.csv --config work/draft.json --confirm-mapping --save-config work/reviewed.json --output work/report.html --json-output work/report.json
python -m src.cli analyze examples/minimal_sales.csv --config work/reviewed.json --output work/next_report.html
```

The inspect command creates an unreviewed draft. The first analyze command is appropriate only after the draft's field meanings and formats have been reviewed. Saved reviewed settings avoid repeating that step for the same schema. CLI exit codes: 0 ready, 1 invalid request/configuration or I/O failure, 2 quality report only because the data need attention.

## Analysis requirements

| Analysis | Required mapped fields |
|---|---|
| Sales summary | sales |
| Monthly and calendar-month sales | sales, date |
| Product sales | sales, product_id and/or product |
| Category or region sales | sales, category or region |
| Profit and margin | sales, profit |
| Product gross-loss concentration | profit, product_id and/or product; sales remains the import minimum |
| Discount distributions | discount, profit; sales remains the import minimum |
| Discount-band profitability | sales, profit, discount |

Order IDs are optional. Average order value is calculated only when usable order IDs exist. Empty dimension labels disable the relevant grouping rather than being assigned invented categories. No profit is inferred from sales or an ambiguously labelled cost column.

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

## Formatting and policy examples

- `1.234,50`: decimal comma, thousands dot. `1,234.50`: decimal dot, thousands comma. Grouping positions are validated; malformed grouping is rejected.
- CSV delimiters and encodings are explicit. A non-UTF-8 Turkish file may need cp1254; the system does not silently guess between incompatible encodings.
- Default date format is ISO year-month-day. `03/04/2026` requires a reviewed day/month/year or month/day/year format. Native Excel date/numeric cells are preserved independently of text display format. Uncalculated formula cells without cached values may appear missing and must be resolved in the source workbook.
- Percent discounts such as `%20` or `20%` use `percent`; `0.20` uses `fraction`. Excel percentage cells often store a fraction even when displayed as 20%; the preview and selected units determine interpretation.
- Negative sales are rejected unless `allow_returns` is enabled. Enabled returns remain signed, and no original-sale linkage is inferred. Zero/nonpositive net sales yield an undefined profit margin.
- Multiple currencies are partitioned into separate sections and totals. No exchange rate is invented. A configured single currency conflicting with the source is an error. Without any currency definition, labels say source units rather than dollars.
- Invalid-row policy defaults to stop. Explicit exclusion records every excluded logical record number, and the result scope changes accordingly. Fully repeated records are warned about and retained; there is no automatic deduplication.
- Inputs and configuration files cannot be overwritten by report outputs through the CLI. Output HTML and JSON paths must be distinct. User-provided labels are HTML-escaped.

## Limitations

This is a local early release for small and medium tabular sales extracts, not a tested enterprise-scale ingestion system. No memory/row-count guarantee or independent usability study exists yet. Desktop support requires Python with Tk; some Linux installations need an OS Tk package. The Windows construction/settings smoke tests do not replace full cross-platform user testing.

Reports currently use English, while the desktop workflow is Turkish. XLSX is supported; legacy XLS, multiple header rows, merged business tables, accounting exports requiring row-grain transformation, and other file types are not automatically normalized. The configured mapping remains a human business-definition decision.
