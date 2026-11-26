"""Yerel CSV dosyası üzerinde basit ve denetlenebilir hesaplamalar."""

import csv
from decimal import Decimal, InvalidOperation
from pathlib import Path


def summarize_csv(path: Path) -> dict:
    """Satır sayısını, satışları ve varsa kârı hesapla."""
    try:
        return _read_summary(path, "utf-8-sig")
    except UnicodeDecodeError:
        return _read_summary(path, "cp1252")


# Verilen kodlamayla CSV’yi satır satır okuyup satış ve kâr toplamlarını çıkar.
def _read_summary(path: Path, encoding: str) -> dict:
    with path.open(newline="", encoding=encoding) as handle:
        # Her CSV satırını sütun adıyla erişilebilen bir sözlük olarak oku.
        reader = csv.DictReader(handle)
        if not reader.fieldnames or "Sales" not in reader.fieldnames:
            raise ValueError("CSV içinde 'Sales' sütunu bulunamadı. Dosya başlıklarını kontrol edin.")
        # Kâr alanı isteğe bağlıdır. Toplama sırasında bu sütunun varlığını kullan.
        has_profit = "Profit" in reader.fieldnames
        # Para toplamlarını ondalık hassasiyetle, satır sayısını ayrı bir sayaçla biriktir.
        sales = Decimal("0")
        profit = Decimal("0")
        count = 0
        for row in reader:
            count += 1
            sales += _number(row.get("Sales"), reader.line_num, "Sales")
            if has_profit:
                profit += _number(row.get("Profit"), reader.line_num, "Profit")
    if count == 0:
        raise ValueError("CSV contains no order lines.")
    return {"rows": count, "sales": sales, "profit": profit if has_profit else None}


# CSV hücresini parasal hesap için Decimal sayısına dönüştür ve hatada satırı belirt.
def _number(value: str | None, line: int, column: str) -> Decimal:
    try:
        # Hücredeki boşlukları temizle ve parasal değeri ondalık sayıya çevir.
        number = Decimal((value or "").strip())
        if not number.is_finite():
            raise InvalidOperation
        return number
    except InvalidOperation as exc:
        raise ValueError(f"CSV satırı {line}: {column} sayısal değil: {value!r}") from exc


# Analiz fonksiyonları load_sales veya validate_sales ile doğrulanmış bir pandas tablosu alır.
# Yuvarlama ve para birimi biçimini ekran veya rapor belirler. Hesap sonuçlarını sayı türünde tut.
# Hesaptan önce gerekli sütunları kontrol et. Eksik alanı anlaşılır bir hatayla bildir.
def _columns(frame, columns):
    # Beklenen sütunlarla gerçek sütunların farkı, hesap için eksik alanları verir.
    missing = set(columns) - set(frame.columns)
    if missing:
        raise ValueError(f'Missing analysis columns: {sorted(missing)}')

def _margin(profit, sales):
    """Toplam satış sıfırsa marjı tanımsız değer (NaN) olarak bırak."""
    return profit.div(sales.where(sales.ne(0))).mul(100)

# Tüm tablonun satır, benzersiz sipariş, satış, kâr ve zarar özetini üret.
def overall_metrics(frame):
    _columns(frame, ['Sales', 'Profit', 'Order ID'])
    # Satış ve kâr farklı sütunlardan toplanır. Marj bu iki toplam üzerinden hesaplanır.
    sales = float(frame['Sales'].sum())
    profit = float(frame['Profit'].sum())
    # Bir sipariş birden fazla ürün satırı içerebilir. Sipariş sayımında her kimliği bir kez say.
    orders = int(frame['Order ID'].nunique())
    return {'rows': len(frame), 'sales': sales, 'profit': profit,
            'profit_margin': profit / sales * 100 if sales else float('nan'),
            'orders': orders, 'average_order_value': sales / orders if orders else float('nan'),
            'gross_loss': float(-frame.loc[frame['Profit'].lt(0), 'Profit'].sum()),
            'positive_profit': float(frame.loc[frame['Profit'].gt(0), 'Profit'].sum())}

def segment_performance(frame, by):
    """Satış ve kârı grup başına toplayıp marjı bu toplamlardan hesapla. Eksik grup değerlerini görünür tut."""
    # frame satış tablosu, by gruplama sütunu veya sütunlarıdır.
    # Örneğin Category verilirse sonuçta her gözlenen kategori için bir satır oluşur.
    # Tek sütun adı da birden çok sütun da aynı gruplama işlemine liste olarak girsin.
    by = [by] if isinstance(by, str) else list(by)
    if not by:
        raise ValueError('At least one grouping column is required.')
    _columns(frame, by + ['Sales', 'Profit'])
    # Her grup için satış ve kâr toplamını, ayrıca gruptaki satış satırı sayısını çıkar.
    result = frame.groupby(by, dropna=False, observed=True).agg(
        Total_Sales=('Sales', 'sum'), Total_Profit=('Profit', 'sum'), Sales_Count=('Profit', 'size'))
    # Grup marjı toplam kârın toplam satışa oranıdır. Böylece farklı tutardaki satırlar doğru ağırlığı taşır.
    result['Profit_Margin'] = _margin(result['Total_Profit'], result['Total_Sales'])
    return result

def discount_profile(frame):
    """Satırları kâr durumuna göre ayır ve her grup için ağırlıksız indirim özetleri hesapla."""
    import numpy as np
    _columns(frame, ['Profit', 'Discount'])
    # Zarar, başa baş ve kâr satırlarını indirim özetinden önce aynı tabloda etiketle.
    groups = frame.assign(Profit_Status=np.select(
        [frame['Profit'].lt(0), frame['Profit'].gt(0)], ['Loss', 'Positive profit'], default='Break-even'))
    # Her kâr durumunda kaç satır olduğunu ve indirimlerin nasıl dağıldığını göster.
    result = groups.groupby('Profit_Status', observed=True).agg(
        Order_Lines=('Profit', 'size'), Total_Profit=('Profit', 'sum'),
        Average_Discount=('Discount', 'mean'), Median_Discount=('Discount', 'median'),
        Q1_Discount=('Discount', lambda s: s.quantile(.25)), Q3_Discount=('Discount', lambda s: s.quantile(.75)))
    for column in ('Average_Discount', 'Median_Discount', 'Q1_Discount', 'Q3_Discount'):
        result[column] *= 100
    return result

# Ürün kodu farklı adlarla yer alabiliyor. Grup anahtarı bunları ve kategori bağlamını ayrı tutar.
PRODUCT_KEYS = ['Category', 'Sub-Category', 'Product ID', 'Product Name']

def product_gross_losses(frame):
    """Yalnızca zararlı satırlardan ürün başına brüt zararı pozitif tutar olarak hesapla."""
    _columns(frame, PRODUCT_KEYS + ['Profit'])
    # Sadece negatif kâr satırlarını topla. Başındaki eksiyle brüt zararı pozitif büyüklük olarak göster.
    losses = -frame.loc[frame['Profit'].lt(0)].groupby(PRODUCT_KEYS, dropna=False, observed=True)['Profit'].sum()
    # Eşit değerlerin sırasını sabit tutarak ilk N sonucun tekrar üretilebilmesini sağla.
    return losses.sort_index().sort_values(ascending=False, kind='stable').rename('Gross_Loss')

# En zararlı ilk N ürünün toplam brüt zarardaki payını hesapla.
def loss_concentration(frame, limits=(10, 20, 50)):
    import pandas as pd
    if not limits or any(not isinstance(n, int) or isinstance(n, bool) or n <= 0 for n in limits):
        raise ValueError('Top-N limits must be positive integers.')
    # Önce ürün bazında sıralanmış brüt zararı çıkar. İlk N paylarının ortak paydası tüm ürünlerin zararıdır.
    losses = product_gross_losses(frame)
    total = float(losses.sum())
    rows = [{'Scope': f'Top {n} product groups', 'Groups_Included': min(n, len(losses)),
             'Gross_Loss': float(losses.head(n).sum()),
             'Loss_Share': float(losses.head(n).sum()) / total * 100 if total else 0.0} for n in limits]
    last = max(limits)
    # En geniş ilk N seçiminin dışında kalan ürünlerin brüt zararını ayrıca topla.
    outside = float(losses.iloc[last:].sum())
    rows += [{'Scope': f'Outside top {last}', 'Groups_Included': max(0, len(losses)-last),
              'Gross_Loss': outside, 'Loss_Share': outside / total * 100 if total else 0.0},
             {'Scope': 'All loss-making lines', 'Groups_Included': len(losses), 'Gross_Loss': total,
              'Loss_Share': 100.0 if total else 0.0}]
    return pd.DataFrame(rows).set_index('Scope')

# Zararlı satırları kategori ve bölgeye göre toplayıp en büyük zararları öne çıkar.
def category_region_losses(frame):
    _columns(frame, ['Category', 'Region', 'Sales', 'Profit'])
    # Negatif kârları pozitif zarar büyüklüğüne çevirip kategori ve bölge bazında topla.
    result = frame.assign(Gross_Loss=(-frame['Profit']).clip(lower=0)).groupby(
        ['Category', 'Region'], dropna=False, observed=True).agg(
            Total_Sales=('Sales', 'sum'), Net_Profit=('Profit', 'sum'), Gross_Loss=('Gross_Loss', 'sum'))
    total = result['Gross_Loss'].sum()
    result['Loss_Share'] = result['Gross_Loss'] / total * 100 if total else 0.0
    return result.sort_values('Gross_Loss', ascending=False, kind='stable')

def time_performance(frame, frequency='M'):
    """Yalnızca kaydı bulunan dönemleri hesapla. Eksik ayları sıfır satış olarak doldurma."""
    if frequency not in ('M', 'Y'):
        raise ValueError('Frequency must be M or Y.')
    _columns(frame, ['Order Date', 'Sales', 'Profit'])
    # Sipariş tarihini ay veya yıl etiketine çevirerek aynı dönemin satırlarını birlikte topla.
    result = frame.groupby(frame['Order Date'].dt.to_period(frequency)).agg(
        Total_Sales=('Sales', 'sum'), Net_Profit=('Profit', 'sum'))
    result['Profit_Margin'] = _margin(result['Net_Profit'], result['Total_Sales'])
    result.index.name = 'Order year' if frequency == 'Y' else 'Order month (YYYY-MM)'
    return result

def calendar_month_performance(frame):
    """Önce her yıl-ay için toplamları hesapla, sonra aynı takvim ayının toplamlarını karşılaştır."""
    import calendar
    # Her yıl-ay için bir satış toplamı elde et. Sonraki adım bunları Ocak, Şubat gibi takvim aylarında karşılaştırır.
    monthly = time_performance(frame)
    result = monthly.assign(Month_Number=monthly.index.month).groupby('Month_Number').agg(
        Years_Observed=('Total_Sales', 'size'), Mean_Monthly_Sales=('Total_Sales', 'mean'),
        Min_Monthly_Sales=('Total_Sales', 'min'), Max_Monthly_Sales=('Total_Sales', 'max'))
    result.index = result.index.map(lambda month: calendar.month_name[month])
    result.index.name = 'Calendar month'
    return result

def loss_pool_overlap(frame, top_n=50):
    """Her kategori-bölge grubunun en yüksek zararlı ürünlerini seç ve ortak ürünleri karşılaştır."""
    if not isinstance(top_n, int) or isinstance(top_n, bool) or top_n <= 0:
        raise ValueError('top_n must be a positive integer.')
    _columns(frame, PRODUCT_KEYS + ['Region', 'Profit'])
    # Önce tüm veri içinde en zararlı ürünleri seç. Sonra bunların her kategori-bölgedeki payını ölç.
    leaders = product_gross_losses(frame).head(top_n).index
    negative = frame.loc[frame['Profit'].lt(0)].copy()
    # Seçilen ürün grubunda bulunan zarar satırlarını işaretle.
    included = negative.set_index(PRODUCT_KEYS).index.isin(leaders)
    negative['Gross_Loss'] = -negative['Profit']
    negative['Top_Product_Loss'] = negative['Gross_Loss'].where(included, 0)
    result = negative.groupby(['Category', 'Region'], dropna=False, observed=True).agg(
        Gross_Loss=('Gross_Loss', 'sum'), Top_Product_Loss=('Top_Product_Loss', 'sum'))
    result['Within_Pool_Share'] = _margin(result['Top_Product_Loss'], result['Gross_Loss'])
    return result.sort_values('Gross_Loss', ascending=False, kind='stable')

def loss_pool_products(frame, pools=2, top_per_pool=5):
    """En yüksek brüt zararlı kategori-bölge gruplarındaki en zararlı ürünleri sıralar."""
    import pandas as pd
    if pools <= 0 or top_per_pool <= 0:
        raise ValueError('Pool and product counts must be positive.')
    # Önce en çok zarar biriken kategori-bölge gruplarını seç. Her grubun en zararlı ürünleri ayrı hesaplanır.
    leaders = category_region_losses(frame).head(pools).index
    pieces = []
    for category, region in leaders:
        subset = frame.loc[frame['Category'].eq(category) & frame['Region'].eq(region)]
        detail = product_gross_losses(subset).head(top_per_pool).reset_index()
        detail['Region'] = region
        pieces.append(detail)
    return pd.concat(pieces, ignore_index=True) if pieces else pd.DataFrame(columns=PRODUCT_KEYS + ['Gross_Loss', 'Region'])

def margin_bridge(frame, by='Category', start=2016, end=2017):
    """Marj değişimini yüzde puan olarak simetrik biçimde bileşenlerine ayırır. Sonuç gözlenen değişimi betimler.

    Her segment için değişim(ağırlık * marj) = değişim(ağırlık) * ortalama(marj)
    + ortalama(ağırlık) * değişim(marj). Her segmentin iki yılda da satışı pozitif olmalıdır.
    """
    import pandas as pd
    if start == end:
        raise ValueError('Two distinct years are required.')
    _columns(frame, [by, 'Order Date', 'Sales', 'Profit'])
    # İki yılın segment tablolarını sakla. Böylece satış payları ve marjlar yan yana karşılaştırılabilir.
    yearly = {}
    for year in (start, end):
        subset = frame.loc[frame['Order Date'].dt.year.eq(year)]
        if subset.empty:
            raise ValueError(f'No observations for year {year}.')
        yearly[year] = segment_performance(subset, by)
    a, b = yearly[start], yearly[end]
    if set(a.index) != set(b.index) or a['Total_Sales'].le(0).any() or b['Total_Sales'].le(0).any():
        raise ValueError('Margin bridge requires matching segments with positive sales in both years.')
    # Aynı segmentler iki yılda da yan yana gelsin diye tablolarda ortak sıra kullan.
    a, b = a.sort_index(), b.sort_index()
    # w0 ve w1 segmentin toplam satıştaki payı, m0 ve m1 ise iki yıldaki kâr marjı.
    w0, w1 = a['Total_Sales']/a['Total_Sales'].sum(), b['Total_Sales']/b['Total_Sales'].sum()
    m0, m1 = a['Profit_Margin'], b['Profit_Margin']
    return pd.DataFrame({'Start_Sales_Share': w0*100, 'End_Sales_Share': w1*100,
                         'Start_Margin': m0, 'End_Margin': m1,
                         'Mix_Contribution_pp': (w1-w0)*(m0+m1)/2,
                         'Within_Contribution_pp': (w0+w1)/2*(m1-m0)})
