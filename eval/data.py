"""Değerlendirme setinin sabit test dosyası ve beklenen rakamları kodumuzdan BAĞIMSIZ hesaplayan pandas.

Dosya her çalıştırmada aynı satırlarla üretilir (sabit seed). Bugün 2026-12-08 kabul edilir.
- 2026-06-01 – 2026-12-08 arası, her gün 1-5 sipariş, sipariş başına 1-2 satır.
- Ağustos 2026 hiç kayıt içermez (boş ay uyarısı denensin).
- Satırların ~%6'sının ardından bir iade satırı gelir: eksi adet, eksi tutar, eksi kâr.

Beklenen değerler src/ altındaki hiçbir hesap fonksiyonunu kullanmaz: aynı tanım burada düz pandas ile yeniden
yazılır. İki taraf aynı sonucu verirse hem modelin seçimi hem Python hesabı doğrulanmış olur.
"""
from datetime import date, timedelta
from pathlib import Path
import random

import pandas as pd

TODAY = date(2026, 12, 8)
FIRST_DAY = date(2026, 6, 1)
RETURN_RULE = {'method': 'negative_quantity'}
COLUMNS = {'date': 'tarih', 'order_id': 'siparis_no', 'product': 'urun', 'category': 'kategori',
           'region': 'sehir', 'quantity': 'adet', 'sales': 'satis', 'profit': 'kar'}
PRODUCTS = [  # ürün, kategori, birim fiyat, birim kâr
    ('Masa Lambası', 'Aydınlatma', 450, 90), ('Avize', 'Aydınlatma', 2200, 380),
    ('Kahve Fincanı', 'Mutfak', 120, 35), ('Döküm Tava', 'Mutfak', 950, 160),
    ('Çaydanlık', 'Mutfak', 600, -40),
    ('Kırlent', 'Ev Tekstili', 180, 50), ('Nevresim Takımı', 'Ev Tekstili', 1300, 210),
    ('Duvar Saati', 'Dekorasyon', 380, -25), ('Vazo', 'Dekorasyon', 260, 70), ('Çerçeve', 'Dekorasyon', 150, 40),
]
WEIGHTS = [8, 2, 14, 4, 6, 9, 3, 5, 6, 7]
REGIONS = ['İstanbul', 'Ankara', 'İzmir', 'Bursa', 'Antalya']


def write_dataset(path):
    """Sabit test dosyasını yaz ve yolunu döndür."""
    rng = random.Random(7)
    lines = [','.join(COLUMNS.values())]
    day, order = FIRST_DAY, 1000
    while day <= TODAY:
        if day.month != 8:
            for _ in range(rng.randint(1, 5)):
                order += 1
                region = rng.choice(REGIONS)
                for _ in range(rng.choice([1, 1, 1, 2])):
                    name, category, price, margin = rng.choices(PRODUCTS, WEIGHTS)[0]
                    qty = rng.choice([1, 1, 1, 2, 3])
                    lines.append(f'{day},S{order},{name},{category},{region},{qty},{price * qty},{margin * qty}')
                    if rng.random() < 0.06:
                        lines.append(f'{day},S{order},{name},{category},{region},-1,{-price},{-margin}')
        day += timedelta(days=1)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    return path


def load(path):
    frame = pd.read_csv(path, encoding='utf-8')
    frame.columns = list(COLUMNS)
    frame['date'] = pd.to_datetime(frame['date'])
    return frame


def select(frame, start, end, filters=None):
    rows = frame[(frame.date >= pd.Timestamp(start)) & (frame.date <= pd.Timestamp(end))]
    for field, labels in (filters or {}).items():
        rows = rows[rows[field].isin(labels)]
    return rows


def value(rows, metric):
    """Bir satır kümesinin ölçüsü. Kayıt yoksa None (araç 'kayıt yok' demeli)."""
    if rows.empty:
        return None
    sales, qty = rows.sales.sum(), rows.quantity
    if metric == 'sales':
        return float(sales)
    if metric == 'units':
        return float(qty.sum())                       # net adet (iadeler düşülmüş)
    if metric == 'profit':
        return float(rows.profit.sum())
    if metric == 'orders':
        return float(rows.order_id.nunique())
    if metric == 'returns':
        return float(-qty[qty < 0].sum())             # iade edilen adet
    if metric == 'margin':
        return float(rows.profit.sum() / sales * 100) if sales > 0 else None
    if metric == 'avg_order_value':
        return float(sales / rows.order_id.nunique())
    if metric == 'return_rate':
        sold = qty[qty > 0].sum()
        return float(-qty[qty < 0].sum() / sold * 100) if sold > 0 else None
    raise ValueError(metric)


def _sign_ok(number, only):
    """only yoksa her değer; 'negative' yalnızca < 0, 'positive' yalnızca > 0 (sıfır ikisine de girmez)."""
    return only is None or (number is not None and (number < 0 if only == 'negative' else number > 0))


def ranking(rows, metric, group_by, order, limit, only=None):
    """[(etiket, değer), ...] — araçla aynı sıra: değer, eşitlikte etiket alfabetik."""
    values = [(str(label), value(part, metric)) for label, part in rows.groupby(group_by)]
    values = [item for item in values if item[1] is not None and _sign_ok(item[1], only)]
    values.sort(key=lambda item: item[0])
    values.sort(key=lambda item: item[1], reverse=order == 'desc')
    return values[:limit]


def months(start, end):
    first, last = pd.Timestamp(start), pd.Timestamp(end)
    out, year, month = [], first.year, first.month
    while (year, month) <= (last.year, last.month):
        out.append(f'{year}-{month:02d}')
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return out


def trend(rows, metric, start, end):
    """{'2026-09': değer}. Kaydı olmayan ay: toplam ölçülerde 0, oranlarda None."""
    keyed = rows.assign(month=rows.date.dt.strftime('%Y-%m'))
    ratio = metric in ('margin', 'avg_order_value', 'return_rate')
    result = {}
    for month in months(start, end):
        part = keyed[keyed.month == month]
        result[month] = value(part, metric) if not part.empty else (None if ratio else 0.0)
    return result


def breakdown(rows, metric, group_by, start, end, order, limit):
    """[(etiket, {'2026-09': değer})] — dönem geneline göre ilk `limit` grup, araçla aynı sırada."""
    totals = [(str(label), value(part, metric)) for label, part in rows.groupby(group_by)]
    totals = [item for item in totals if item[1] is not None]
    totals.sort(key=lambda item: item[0])
    totals.sort(key=lambda item: item[1], reverse=order == 'desc')
    return [(label, trend(rows[rows[group_by].astype(str) == label], metric, start, end))
            for label, _ in totals[:limit]]


def grouped_compare(rows_now, rows_before, metric, group_by, order, limit, sort_by='value', only=None):
    """[(etiket, yeni değer, önceki değer)] — iki dönemde görünen bütün gruplar, yeni değere (sort_by='value')
    veya farka (sort_by='change') göre sıralı; only o değerin işaretine göre süzer.

    Bir dönemde kaydı olmayan grubun değeri toplam ölçülerde 0, oranlarda None.
    """
    ratio = metric in ('margin', 'avg_order_value', 'return_rate')
    labels = sorted({str(label) for label in rows_now[group_by]} | {str(label) for label in rows_before[group_by]})

    def of(rows, label):
        part = rows[rows[group_by].astype(str) == label]
        return value(part, metric) if not part.empty else (None if ratio else 0.0)

    table = [(label, of(rows_now, label), of(rows_before, label)) for label in labels]

    def basis(item):
        if sort_by == 'change':
            return None if item[1] is None or item[2] is None else item[1] - item[2]
        return item[1]

    table.sort(key=lambda item: (basis(item) is None,
                                 0 if basis(item) is None else (-basis(item) if order == 'desc' else basis(item))))
    return [item for item in table if _sign_ok(basis(item), only)][:limit]
