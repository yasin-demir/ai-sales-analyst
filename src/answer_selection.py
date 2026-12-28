"""Seçici: bir query sonucundan cevabın yuvalarını (contracts_v2.Selection) doldurur. Model yok, metin yok.

Girdi run_tool_calls'ın bir sonucu ve onun v2 sonucudur. Rakamlar mümkünse aracın kendi cevabından alınır (sıralama
satırları, aylık seri, toplam); aracın vermediği gerçekleri (normal aralık, zarar adayları, değişimin nedeni, aylık
çubuklar) seçici dosyadan hesaplar.

Yuvaların kuralları (13 Aralık 2026, eval/ALTIN_CEVAPLAR.md "Kalıp"):
  tür        istekten: compare_to → comparison; group_by=month → trend; ürün/kategori/bölge → ranking;
             orders/units → count; sales/profit → total
  kıyas      tek gün: önceki 28 günün kayıtlı günlerinden olağan aralık (çeyrekler, en az 7 gün);
             trend: en yüksek / en düşük tam ay ve son ayın yönü; kıyas: eski → yeni
  not adayı  kaydı olmayan ay > LOSS_THRESHOLD üstü zarar eden ürün (cevabın döneminde) > değişimin en büyük kaynağı;
             en önemlisi not olur, kalanlar ayrıntıya (hidden_notes)
  grafik     contracts_v2.CHART_FOR; eksik veriyle kıyasta iki dönemin aylık çubukları
  düğmeler   türden ve durumdan, en fazla 2
  sayı/tutar (17 Aralık 2026 kalıbı, eval/CEVAP_KALIBI.md) satış/sipariş/adet cevabında satış ve
             adet iadeler düşülmeden; dönemin ürün tablosu (table) ve iade edilenler (returned) ayrı yuvada. Bir gün:
             olağan aralık (o da iadeler düşülmeden). Daha uzun dönem: önceki eşit dönemle değişim (tam ay → önceki
             ay; ayın başından → önceki ayın aynı günleri; diğer → hemen önceki eşit gün sayısı), değişim anlamlıysa
             en çok değişen ürün notu; tam ay dosyanın en iyi / en zayıf tam ayıysa standing. Zarar notları yalnızca
             ayrıntıya gider (soru satış). Kâr iadeler düşülmüş kalır.

Süzgeç (17 Aralık 2026): bölge/kategori/ürün süzgeçli tek dönem toplamı (satış, sipariş, adet, kâr) ve kıyas. frame
süzülmüş gelir (çağıran süzülmüş config'le load_frame); file dosyanın tamamının aralığıdır. Süzgeçte kaydı olmayan ay
"dosyada kayıt yok" değildir: eksik ay notu yazılmaz; en iyi / en zayıf ay da söylenmez. Tek gün, boş ya da dosya dışı
sonuç ve diğer türler eski yolda.

Kâr marjı ve ortalama sipariş tutarı (17 Aralık 2026): tek dönem ve kıyas (süzgeçli de). Marj = kâr ÷ iadelerden sonra
kalan satış (kâr iadeler düşülmüş olduğu için aynı taban); ortalama sipariş tutarı iadeler düşülmeden (satış ÷ sipariş),
iadelerden sonrası ayrı cümlede. Sıralama, trend ve eksik veriyle kıyas eski yolda.

Aylık kırılım (17 Aralık 2026): grup (ürün, kategori, şehir) başına tam aylar; satış, adet, sipariş (iadeler
düşülmeden) ve kâr. İlk satır son tam ayın ilki; ilk ve son kayıtlı ay arasında en çok artan ve düşen grup. Soru belli
sayıda grup istediyse (en çok satan 3 ürün) hepsi o gruplar içinden. Marj kırılımı eski yolda.

Kapsam: ayrıştırmasız, sales/orders/units/profit; sıralamalı kıyas, oranlar, "yalnızca zarardakiler"
(only) sıralamaları, boş sıralamalar ve sipariş biçimi ayarlı dosyalar henüz yok. Kapsam dışında None döner: çağıran eski yolu kullanır.
"""
from calendar import monthrange
from datetime import date, timedelta
import math

import pandas as pd

from .contracts_v2 import LOSS_THRESHOLD, MAX_TABLE_ROWS, Selection, note_rank, significant
from .date_text import period_words
from .importing import order_options, prepare, read_input

BASELINE_DAYS = 28
MIN_BASELINE_DAYS = 7
METRICS = {'sales', 'orders', 'units', 'profit', 'return_rate', 'margin', 'avg_order_value'}
RATIO_METRICS = ('margin', 'avg_order_value')
MARGIN_SAME_POINTS = 1.0  # kâr marjında bundan küçük fark "hemen hemen aynı"
COLUMN = {'sales': 'sales', 'units': 'quantity', 'profit': 'profit'}
DAY_METRICS = {'sales', 'orders', 'units'}
OTHER = 'Diğer'


def load_frame(path, config):
    """Hazırlanmış tablo (standart sütun adlarıyla) ya da kapsam dışıysa None."""
    if any(order_options(config).values()):
        return None
    quality = prepare(read_input(path, config), config, require_sales=False)
    return quality['frame'] if quality['status'] == 'ready' else None


def _round(value):
    return int(math.floor(value + 0.5))


def _round_money(value):
    """Olağan aralık bir tahmin: iki anlamlı basamak yeter (3.713 → 3.700, 599 → 600, 85 → 85)."""
    if abs(value) < 100:
        return _round(value)
    step = 10 ** (len(str(int(abs(value)))) - 2)
    return _round(value / step) * step


def _number(value):
    """Tam sayı olan değerler int (sözleşme katı tip ister; 1410.0 yerine 1410). None (hesaplanamayan oran) aynen."""
    if value is None:
        return None
    value = float(value)
    return int(value) if value.is_integer() else value


def _month_end(month):
    year, number = map(int, month.split('-'))
    return date(year, number, monthrange(year, number)[1])


def _months(start, end):
    start, end = date.fromisoformat(start), date.fromisoformat(end)
    months, year, month = [], start.year, start.month
    while (year, month) <= (end.year, end.month):
        months.append(f'{year}-{month:02d}')
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return months


def _full_months(start, end):
    """Dönemin içinde tamamen kalan aylar."""
    return [m for m in _months(start, end) if f'{m}-01' >= start and _month_end(m).isoformat() <= end]


def _span(start, end):
    return {'start': start, 'end': end}


def _in(frame, start, end):
    days = frame.date.dt.normalize()
    return frame.loc[(days >= pd.Timestamp(start)) & (days <= pd.Timestamp(end))]


def _value(frame, metric):
    if metric == 'orders':
        return frame.order_id.nunique()
    return frame[COLUMN[metric]].sum()


def _sign_column(frame):
    return 'quantity' if 'quantity' in frame else 'sales'


def _sold(frame):
    """Satış satırları; iade satırları (eksi adet ya da eksi tutar) hariç."""
    return frame.loc[frame[_sign_column(frame)] > 0]


def order_day_sales(frame, span):
    """Dönemin satışı, sipariş gününe göre ve iadeler düşülmeden: satış cevabındaki rakam."""
    return _sold(_in(frame, span['start'], span['end'])).sales.sum()


def _returned_rows(frame):
    return frame.loc[frame[_sign_column(frame)] < 0]


def _before_returns(frame, metric):
    """Satış, adet ve sipariş iadeler düşülmeden (17 Aralık 2026); kâr iadeler düşülmüş kalır."""
    return _value(frame, metric) if metric == 'profit' else _value(_sold(frame), metric)


def _is_new_total(kind, item):
    """17 Aralık kalıbıyla yazılan sayı ve tutar cevabı (kâr ve para ölçüleri sonra geçecek)."""
    return kind in ('count', 'total') and item['metric'] in DAY_METRICS


def _is_new_ranking(kind, item, frame):
    """17 Aralık kalıbıyla yazılan sıralama: satış ya da adet, ürün/kategori/bölgeye göre; iadeler düşülmeden.
    Adet sütunu yoksa eski yol (tabloda adet yazılamaz)."""
    request = item['request']
    return (kind == 'ranking' and 'quantity' in frame and request.get('group_by') in ('product', 'category', 'region')
            and (item['metric'] in ('sales', 'units') or (item['metric'] == 'orders' and 'order_id' in frame)))


def _group_totals(frame, period, group):
    """Grup başına iadeler düşülmeden adet ve tutar, dönemde iade edilen adet."""
    rows = _in(frame, period['start'], period['end'])
    sold = _sold(rows).groupby(group).agg(units=('quantity', 'sum'), sales=('sales', 'sum'))
    if 'order_id' in rows:
        sold = sold.assign(orders=_sold(rows).groupby(group).order_id.nunique())
    back = _returned_rows(rows).groupby(group).agg(units=('quantity', 'sum'), sales=('sales', 'sum')).abs()
    return sold.assign(returned=back.units.reindex(sold.index, fill_value=0),
                       returned_sales=back.sales.reindex(sold.index, fill_value=0)).rename_axis('label').reset_index()


def _ranked(item, frame, period):
    """Sıralama satırları (aracın verdiği kadar), iadeler düşülmeden; eşitlikte ada göre."""
    count = len(item['answer']['rankings'][0]['rows'])
    totals = _group_totals(frame, period, item['request']['group_by'])
    column = item['metric']  # _group_totals sütunları: units, sales
    ascending = item['request'].get('order', 'desc') == 'asc'
    return totals.sort_values([column, 'label'], ascending=[ascending, True]).head(count)


def _rank_table(ranked, metric):
    return {'type': 'ranking', 'rows': [
        {'label': row['label'], 'units': int(row['units']), 'sales': _number(row['sales']),
         'returned_units': int(row['returned']), 'returned_sales': _number(row['returned_sales']),
         **({'orders': int(row['orders'])} if metric == 'orders' else {})}
        for _, row in ranked.iterrows()]}


def _other_leader(item, frame, period, first):
    """Öbür ölçüde (tutar ↔ adet) en çok olan grup, listedeki ilkten farklıysa ("Adette ise Kahve Fincanı önde").

    En yüksek değeri birden çok grup paylaşıyorsa önde olan yoktur → None."""
    if item['request'].get('order', 'desc') != 'desc' or item['metric'] not in ('sales', 'units'):
        return None
    other = 'units' if item['metric'] == 'sales' else 'sales'
    totals = _group_totals(frame, period, item['request']['group_by'])
    top = totals.sort_values([other, 'label'], ascending=[False, True]).iloc[0]
    tied = (totals[other].round(2) == round(top[other], 2)).sum() > 1
    if top['label'] == first or tied:
        return None
    return {'metric': other, 'value': _number(top[other]), 'label': top['label']}


def _is_new_trend(kind, item, frame):
    """17 Aralık kalıbıyla yazılan trend: satış, sipariş ya da adet, aylara göre; iadeler düşülmeden."""
    return kind == 'trend' and item['metric'] in DAY_METRICS and 'quantity' in frame and 'sales' in frame


def _month_rows(frame, period):
    """Tam aylar: {ay: satış satırları} (kaydı olmayan ay boş tablo)."""
    sold = _sold(_in(frame, period['start'], period['end']))
    keys = sold.date.dt.strftime('%Y-%m')
    return {month: sold.loc[keys == month] for month in _full_months(period['start'], period['end'])}


def _unfinished_month(item, period, file):
    """Sorulan dönem dosyanın son ayına uzanıyor ama o ay bitmemişse (8 günlük Aralık) o ay; yoksa None."""
    end = min(item['period']['end'], file['end'])
    return end[:7] if end > period['end'] and end[:7] != period['end'][:7] else None


def _month_table(frame, period, metric):
    orders = metric == 'orders' and 'order_id' in frame
    back = {month: _returned(frame, _span(f'{month}-01', _month_end(month).isoformat())) or {'units': 0, 'sales': 0}
            for month in _full_months(period['start'], period['end'])}
    return {'type': 'months', 'rows': [
        {'label': month, 'units': int(rows.quantity.sum()) if not rows.empty else None,
         'sales': _number(rows.sales.sum()) if not rows.empty else None,
         **({'returned_units': back[month]['units'], 'returned_sales': back[month]['sales']} if not rows.empty else {}),
         **({'orders': None if rows.empty else int(rows.order_id.nunique())} if orders else {})}
        for month, rows in _month_rows(frame, period).items()]}


def _filled(table, item, v2_result):
    """Süzgeçli trend tablosunda satışı olmayan ay 0 (dosyada kaydı olmayan ay boş kalır)."""
    if not item.get('filters'):
        return table
    gaps = set(v2_result['coverage']['months_without_records'])
    for row in table['rows']:
        if row['sales'] is None and row['label'] not in gaps:
            row.update(units=0, sales=0, **({'orders': 0} if 'orders' in row else {}))
    return table


def _rate(frame, span):
    """(iade adedi, satılan adet) — iadeler eksi adetli satırlar, satılan iadeler düşülmeden."""
    rows = _in(frame, span['start'], span['end'])
    return int(abs(_returned_rows(rows).quantity.sum())), int(_sold(rows).quantity.sum())


def _rate_answer(item, frame, period):
    """[oran, satılan adet] aracın payı ve paydasıyla. Dosyadaki eksi satırlar aracın iade kuralıyla aynı sonucu
    vermiyorsa (iade başka bir sütunla işaretliyse) None: ürün tablosu ve önceki ay bu varsayımla hesaplanamaz."""
    ratio = item['answer']['ratios'][0]
    if (ratio['numerator'], ratio['denominator']) != _rate(frame, period):
        return None
    return [{'metric': 'return_rate', 'value': _number(round(ratio['value'], 1))},
            {'metric': 'units', 'value': _number(ratio['denominator'])}]


def _rate_change(frame, period, file, after):
    before = _previous(period, file)
    if before is None:
        return None
    back, sold = _rate(frame, before)
    if not sold:
        return None
    return {'type': 'change', 'metric': 'return_rate', 'before': _number(round(back * 100 / sold, 1)),
            'after': after, 'before_period': before, 'after_period': period}


def _return_table(frame, period, limit=MAX_TABLE_ROWS, group='product', by='sales', sold_known=True):
    """İade gelen ürünler (kategoriler, şehirler), iade tutarına (by='units': iade adedine) göre: 6'ya kadar hepsi,
    fazlası ilk 5 + "Diğer". sold_known=False: iadeler geldikleri güne göre, satılan adet yazılmaz."""
    rows = _in(frame, period['start'], period['end'])
    back = _returned_rows(rows).groupby(group).agg(units=('quantity', 'sum'), sales=('sales', 'sum')).abs()
    if back.empty:
        return None
    sold = _sold(rows).groupby(group).quantity.sum()
    back = back.assign(sold=sold.reindex(back.index, fill_value=0)).rename_axis('product').reset_index()
    back = back.sort_values([by, 'product'], ascending=[False, True])
    line = lambda label, part, products=1: {  # noqa: E731
        'label': label, 'sold_units': int(part.sold.sum()) if sold_known else None,
        'returned_units': int(part.units.sum()), 'returned_sales': _number(part.sales.sum()), 'products': products}
    if len(back) <= limit:
        return {'type': 'returns', 'rows': [line(row['product'], back.loc[[i]]) for i, row in back.iterrows()]}
    top, rest = back.iloc[:limit - 1], back.iloc[limit - 1:]
    return {'type': 'returns', 'rows': [line(row['product'], top.loc[[i]]) for i, row in top.iterrows()]
            + [line(OTHER, rest, len(rest))]}


def _is_new_profit(kind, item, frame):
    """17 Aralık kalıbıyla yazılan kâr toplamı: dosyada kâr, ürün ve adet varsa."""
    return kind == 'total' and item['metric'] == 'profit' and {'profit', 'product', 'quantity'} <= set(frame.columns)


def _profit_sums(rows):
    """Kâr tablosunun toplamları; satış sütunu varsa satırın satışı da (iadeler düşülmüş, 18 Aralık)."""
    sums = {'units': ('quantity', 'sum'), 'profit': ('profit', 'sum')}
    return {**sums, 'sales': ('sales', 'sum')} if 'sales' in rows.columns else sums


def _profit_table(frame, period, limit=MAX_TABLE_ROWS):
    """Ürün başına kâr ve elde kalan adet (iadeler düşülmüş): zarar edenler üstte, ilk 5 + "Diğer"."""
    rows = _in(frame, period['start'], period['end'])
    by = rows.groupby('product').agg(**_profit_sums(rows)).rename_axis(
        'product').reset_index()
    if by.empty:
        return None
    losses = by.loc[by.profit < 0].sort_values(['profit', 'product'])
    gains = by.loc[by.profit >= 0].sort_values(['profit', 'product'], ascending=[False, True])
    ordered = pd.concat([losses, gains])
    line = lambda label, part, products=1: {  # noqa: E731
        'label': label, 'units': int(part.units.sum()), 'profit': _number(part.profit.sum()), 'products': products,
        **({'sales': _number(part.sales.sum())} if 'sales' in part else {})}
    if len(ordered) <= limit:
        return {'type': 'profits', 'rows': [line(r['product'], ordered.loc[[i]]) for i, r in ordered.iterrows()]}
    top, rest = ordered.iloc[:limit - 1], ordered.iloc[limit - 1:]
    return {'type': 'profits', 'rows': [line(r['product'], top.loc[[i]]) for i, r in top.iterrows()]
            + [line(OTHER, rest, len(rest))]}


def _is_profit_ranking(kind, item, frame):
    """Kâr sıralaması: ürün, kategori ya da şehre göre (kategori ve şehir 19 Aralık)."""
    group = item['request'].get('group_by')
    return (kind == 'ranking' and item['metric'] == 'profit' and group in GROUPS
            and {'profit', 'product', 'quantity', group} <= set(frame.columns))


def _profit_rank_table(frame, period, figures, group='product', keep=False):
    """Kâr sıralamasının grupları (sıradaki gibi), elde kalan adetle; 6'dan çoksa ilk 5 + "Diğer". keep: sıra
    figures'ınki gibi kalır (boş taraf cevabı: en yakın grup önce)."""
    rows = _in(frame, period['start'], period['end'])
    by = rows.groupby(group).agg(**_profit_sums(rows))
    labels = [f['label'] for f in figures if f['label'] in by.index]
    if not labels:
        return None
    if all(by.loc[label, 'profit'] < 0 for label in labels) and not keep:  # zarar listesi: en büyük zarar önce
        labels = sorted(labels, key=lambda label: (by.loc[label, 'profit'], label))
    line = lambda label, part, products=1: {  # noqa: E731
        'label': label, 'units': int(part.units.sum()), 'profit': _number(part.profit.sum()), 'products': products,
        **({'sales': _number(part.sales.sum())} if 'sales' in part else {})}
    if len(labels) <= MAX_TABLE_ROWS:
        return {'type': 'profits', 'rows': [line(label, by.loc[[label]]) for label in labels]}
    top, rest = labels[:MAX_TABLE_ROWS - 1], labels[MAX_TABLE_ROWS - 1:]
    return {'type': 'profits', 'rows': [line(label, by.loc[[label]]) for label in top]
            + [line(OTHER, by.loc[rest], len(rest))]}


def _no_side(item, frame, period):
    """'Yalnız zararda olanlar' boş çıktıysa (ya da 'yalnız kârda olanlar'): bütün gruplar karşı tarafta. Cevap o
    tarafa en yakından başlayarak bütün gruplar (zararsızsa ilk en az kâr getiren); metin "zarar eden yok" der, tablo
    hepsini gösterir. Kâr sıralaması değilse None."""
    only = item['request'].get('only')
    if only not in ('negative', 'positive') or not _is_profit_ranking('ranking', item, frame):
        return None
    by = _in(frame, period['start'], period['end']).groupby(item['request']['group_by']).profit.sum()
    if by.empty:
        return None
    labels = sorted(by.index, key=lambda g: (by[g], g) if only == 'negative' else (-by[g], g))
    return [{'metric': 'profit', 'value': _number(by[label]), 'label': label} for label in labels]


def _profit_change_table(frame, change, group='product'):
    """Kâr kıyasının ürün (kategori, şehir) tablosu: iki dönemin kârı, en çok artandan en çok düşene; değişmeyenler
    dışarıda."""
    if change is None or not {group, 'profit'} <= set(frame.columns):
        return None
    side = lambda span: _in(frame, span['start'], span['end']).groupby(group).profit.sum()  # noqa: E731
    before, after = side(change['before_period']), side(change['after_period'])
    labels = sorted(set(before.index) | set(after.index), key=str)
    rows = [{'label': str(label), 'before': _number(before.get(label, 0)), 'after': _number(after.get(label, 0))}
            for label in labels]
    moved = [row for row in rows if abs(row['after'] - row['before']) >= 0.5]
    if not moved:
        return None
    moved.sort(key=lambda row: (-(row['after'] - row['before']), row['label']))
    half = MAX_TABLE_ROWS // 2
    shown = moved if len(moved) <= MAX_TABLE_ROWS else moved[:half] + moved[-half:]
    return {'type': 'profit_changes', 'group': group, 'rows': shown,
            'rose': sum(row['after'] > row['before'] for row in moved),
            'fell': sum(row['after'] < row['before'] for row in moved)}


def _is_new_comparison(kind, item):
    """17 Aralık kalıbıyla yazılan kıyas: satış, sipariş, adet; iadeler düşülmeden."""
    return kind == 'comparison' and item['metric'] in DAY_METRICS


def _is_day(kind, item, period):
    return _is_new_total(kind, item) and period['start'] == period['end']


def _previous(period, file):
    """Dönem toplamının kıyaslandığı önceki eşit dönem; dosyanın başından önceye düşerse None."""
    start, end = date.fromisoformat(period['start']), date.fromisoformat(period['end'])
    if _complete_month(period):
        last = start - timedelta(days=1)
        before = _span(last.replace(day=1).isoformat(), last.isoformat())
    elif start.day == 1 and (start.year, start.month) == (end.year, end.month):
        last = start - timedelta(days=1)
        before = _span(last.replace(day=1).isoformat(), last.replace(day=min(end.day, last.day)).isoformat())
    else:
        before = _span((start - timedelta(days=_days(period))).isoformat(), (start - timedelta(days=1)).isoformat())
    return before if before['start'] >= file['start'] else None


def _period_change(item, frame, period, file):
    before = _previous(period, file)
    if before is None:
        return None
    rows = _in(frame, before['start'], before['end'])
    if rows.empty:
        return None
    metric = item['metric']
    return {'type': 'change', 'metric': metric, 'before': _number(_before_returns(rows, metric)),
            'after': _number(_before_returns(_in(frame, period['start'], period['end']), metric)),
            'before_period': before, 'after_period': period}


def _period_cause(change, frame):
    """Değişimle aynı yönde en çok değişen ürün (iadeler düşülmeden). Sipariş sayısında ürün nedeni yok."""
    metric = change['metric']
    if ('product' not in frame or metric not in ('sales', 'units') or _one_product(frame)
            or not significant(metric, change['before'], change['after'])):
        return []
    column = COLUMN[metric]
    total = lambda span: _sold(_in(frame, span['start'], span['end'])).groupby('product')[column].sum()  # noqa: E731
    before, after = total(change['before_period']), total(change['after_period'])
    moved = after.sub(before, fill_value=0)
    moved = moved if change['after'] > change['before'] else -moved
    if moved.empty or moved.max() <= 0:
        return []
    name = moved.idxmax()
    return [{'type': 'change_cause', 'label': name, 'value': _number(moved[name] if change['after'] > change['before']
                                                                    else -moved[name]),
             'before': _number(before.get(name, 0)), 'after': _number(after.get(name, 0))}]


def _standing(item, frame, period, file):
    """Tam ay, dosyanın kayıtlı tam ayları (en az 3) arasında en iyiyse 'best', en zayıfsa 'worst'."""
    if not _complete_month(period) or item.get('filters'):
        return None
    sold = _sold(frame)
    values = {}
    for month in _full_months(file['start'], file['end']):
        rows = _in(sold, f'{month}-01', _month_end(month).isoformat())
        if not rows.empty:
            values[month] = _value(rows, item['metric'])
    month = period['start'][:7]
    if len(values) < 3 or month not in values:
        return None
    if values[month] == max(values.values()):
        return 'best'
    return 'worst' if values[month] == min(values.values()) else None


GROUPS = ('product', 'category', 'region')


def _is_changes(request):
    """Gruplu kıyas (17 Aralık kalıbı): ürün, kategori ya da şehir bazında iki dönem; tek yön ('düşen / artan
    ürünler', only) ya da iki yön birden. Satış, adet, sipariş sayısı."""
    metric, group = request['metric'], request.get('group_by')
    return ('compare_to' in request and group in GROUPS and request.get('only') in (None, 'negative', 'positive')
            and metric in ('sales', 'units', 'orders'))


def _is_profit_changes(request):
    """"Kasım'da ürünlerin kârı Ekim'e göre nasıl değişti" (19 Aralık): kâr kıyası, ürün/kategori/şehir tablosuyla;
    tek yön sorulmamış."""
    return ('compare_to' in request and request['metric'] == 'profit' and request.get('group_by') in GROUPS
            and not request.get('only'))


def _is_returns_changes(request):
    """"Kasım'da hangi ürünün iadesi Ekim'e göre arttı" (28 Aralık): iade adedi, ürün/kategori/şehir başına iki dönem."""
    return ('compare_to' in request and request['metric'] == 'returns' and request.get('group_by') in GROUPS
            and not request.get('breakdown'))


def _is_rate_changes(request):
    """Gruplu oran kıyası (19 Aralık): kâr marjı, iade oranı ya da ortalama sipariş tutarı, ürün/kategori/şehir başına iki dönem; süzgeçsiz;
    iki yön ya da tek yön ('marjı düşen kategoriler')."""
    return ('compare_to' in request and request['metric'] in RATE_SERIES
            and request.get('group_by') in GROUPS and request.get('only') in (None, 'negative', 'positive')
            and not request.get('filters')
            and not request.get('breakdown'))


BREAKDOWN_METRICS = ('sales', 'units', 'orders', 'profit', 'margin')
BREAKDOWN_SHOWN = 5  # tablo ve grafikte en fazla bu kadar grup


def _is_breakdown(request):
    """Aylık kırılım (17 Aralık): grup başına ay ay satış, adet, sipariş ya da kâr."""
    return (request.get('group_by') == 'month' and request.get('breakdown') in GROUPS and 'compare_to' not in request
            and request['metric'] in BREAKDOWN_METRICS and not request.get('only'))


def _kind(request):
    if _is_breakdown(request):
        return 'breakdown'
    if 'compare_to' in request:
        return ('comparison' if not request.get('group_by') or _is_changes(request) or _is_rate_changes(request)
                or _is_profit_changes(request) or _is_returns_changes(request) else None)
    if request.get('group_by') == 'month':
        return 'trend'
    if request.get('group_by'):
        return 'ranking'
    if request['metric'] in ('return_rate', *RATIO_METRICS):
        return 'ratio'
    return 'count' if request['metric'] in ('orders', 'units') else 'total'


def _filtered_ok(kind, item, frame, state):
    """Süzgeçli soru yeni kalıpta mı: cevaplanmış tek dönem toplamı (birden uzun dönem), kıyas ya da kırılım."""
    if kind == 'breakdown':
        return state == 'ok'
    if kind == 'ranking':
        return state == 'ok' and (_is_new_ranking(kind, item, frame) or _is_profit_ranking(kind, item, frame)
                                  or item['metric'] == 'returns'
                                  or _is_rate_series(item['request'], frame))
    if kind == 'trend':
        return state == 'ok' and (_is_new_trend(kind, item, frame) or item['metric'] == 'profit'
                                  or _is_rate_series(item['request'], frame))
    if item['metric'] in (*RATIO_METRICS, 'return_rate'):
        return True  # _select_ratio ve iade oranı seçicileri kendi denetler
    if state != 'ok' or item['period']['start'] == item['period']['end']:
        return False
    if kind == 'total' and item['metric'] == 'profit':
        return _is_new_profit(kind, item, frame)
    if kind == 'comparison' and item['metric'] == 'profit':  # süzgeçli kâr kıyası (19 Aralık)
        return {'profit', 'product'} <= set(frame.columns)
    return _is_new_total(kind, item) or (_is_new_comparison(kind, item) and not _is_changes(item['request']))


def _scope(item):
    """query_filters'ın uyguladığı süzgeçler → [{'field', 'labels'}] (alan başına bir kez, sıra korunur)."""
    scope = {}
    for applied in item.get('filters') or []:
        labels = scope.setdefault(applied['field'], [])
        labels += [label for label in applied['labels'] if label not in labels]
    return [{'field': field, 'labels': labels} for field, labels in scope.items()]


def _one_product(frame):
    return 'product' in frame and frame['product'].nunique() < 2


def _supported(request, frame):
    if _is_breakdown(request):
        metric = request['metric']
        needed = {'date', request['breakdown']} | ({'order_id'} if metric == 'orders' else {'sales', 'profit'}
                                                   if metric == 'margin' else {COLUMN[metric]})
        return frame is not None and needed <= set(frame.columns)
    if request['metric'] == 'returns' and _kind(request) == 'ranking':  # iadeye göre sıralama (19 Aralık)
        return (request.get('group_by') in GROUPS and request.get('order', 'desc') == 'desc' and not request.get('only')
                and frame is not None and {'date', 'quantity', 'sales', 'product', request['group_by']}
                <= set(frame.columns))
    if request.get('breakdown') or request['metric'] not in METRICS:
        return False
    if _is_profit_changes(request):
        return frame is not None and {'date', 'profit', 'product', request['group_by']} <= set(frame.columns)
    if _is_rate_changes(request):
        needed = {'date', 'product', 'quantity', 'sales', request['group_by']} | (
            {'profit'} if request['metric'] == 'margin' else {'order_id'} if request['metric'] == 'avg_order_value' else set())
        return frame is not None and needed <= set(frame.columns)
    if _is_rate_series(request, frame):
        return True
    ranked = (_kind(request) == 'ranking' and request.get('group_by') in GROUPS  # süzgeçli sıralama (18 Aralık)
              or _kind(request) == 'trend' and request['metric'] in (*DAY_METRICS, 'profit'))  # tek ürünün aylık seyri
    if request.get('filters') and not ranked and (
            request.get('group_by') or _kind(request) not in ('count', 'total', 'comparison')
            and request['metric'] not in (*RATIO_METRICS, 'return_rate')):
        return False
    if _is_changes(request):
        needed = {'date', request['group_by'], 'quantity', 'sales'} | ({'order_id'} if request['metric'] == 'orders'
                                                                        else set())
        return frame is not None and needed <= set(frame.columns)
    if request.get('only'):  # "yalnızca zarar edenler" (18 Aralık): kâr; ürün, kategori ya da şehir (19 Aralık)
        group = request.get('group_by')
        return (request['metric'] == 'profit' and group in GROUPS and frame is not None
                and {'date', 'profit', 'product', 'quantity', group} <= set(frame.columns))
    if request.get('group_by') and request.get('group_by') != 'month' and request['metric'] == 'orders':
        return frame is not None and {'order_id', 'quantity', request['group_by']} <= set(frame.columns)
    if request['metric'] == 'return_rate':  # tek dönemin oranı ve iki dönem kıyası (19 Aralık); döküm başka yerde
        return (not request.get('group_by') and frame is not None
                and {'date', 'quantity', 'sales', 'product'} <= set(frame.columns))
    if request['metric'] in RATIO_METRICS:  # 17 Aralık: tek dönem ve kıyas; sıralama ve trend eski yolda
        needed = {'date', 'sales', 'profit'} if request['metric'] == 'margin' else {'date', 'sales', 'order_id'}
        return not request.get('group_by') and frame is not None and needed <= set(frame.columns)
    needed = 'order_id' if request['metric'] == 'orders' else COLUMN[request['metric']]
    return frame is not None and 'date' in frame and needed in frame


# --- yuvalar -----------------------------------------------------------------------------------------------------

def _answer(kind, item, frame, period):
    metric, answer = item['metric'], item['answer']
    if kind == 'ratio':
        return _rate_answer(item, frame, period)
    if _is_new_ranking(kind, item, frame):
        return [{'metric': metric, 'value': _number(row[metric]), 'label': row['label']}
                for _, row in _ranked(item, frame, period).iterrows()]
    if kind == 'ranking':
        rows = answer['rankings'][0]['rows']
        return [{'metric': metric, 'value': _number(row['value']), 'label': row['label']} for row in rows]
    if _is_new_trend(kind, item, frame):
        return [{'metric': metric, 'value': None if rows.empty else _number(_value(rows, metric)), 'label': month}
                for month, rows in _month_rows(frame, period).items()]
    if kind == 'trend':
        rows = {row['month']: row for row in answer['series'][0]['rows']}
        return [{'metric': metric, 'value': None if rows[m]['no_records'] else _number(rows[m]['value']), 'label': m}
                for m in _full_months(period['start'], period['end'])]
    rows = _in(frame, period['start'], period['end'])
    if _is_day(kind, item, period):  # "4 sipariş aldınız: 9 ürün, 1.530 TL" — iadeler düşülmeden
        figures = [{'metric': metric, 'value': _number(_before_returns(rows, metric))}]
        second = 'sales' if kind == 'count' else 'orders'
        if second != metric and (second == 'sales' or 'order_id' in frame):
            figures.append({'metric': second, 'value': _number(_before_returns(rows, second))})
        return figures
    if _is_new_total(kind, item):  # "Kasım'da 105 sipariş aldınız: 188 ürün, 84.570 TL" — iadeler düşülmeden
        figures = [{'metric': metric, 'value': _number(_before_returns(rows, metric))}]
        if kind == 'count' and 'sales' in frame:
            figures.append({'metric': 'sales', 'value': _number(_before_returns(rows, 'sales'))})
        return figures
    if _is_new_comparison(kind, item):  # kıyasta da satış iadeler düşülmeden (eksik veride de)
        return [{'metric': metric, 'value': _number(_before_returns(rows, metric))}]
    figures = [{'metric': metric, 'value': _number(_value(rows, metric))}]
    if kind == 'count' and 'sales' in frame:  # "4 sipariş aldınız, toplam 1.410 TL"
        figures.append({'metric': 'sales', 'value': _number(rows.sales.sum())})
    return figures


def _typical_range(metric, frame, day):
    """Önceki BASELINE_DAYS günün kayıtlı günlerindeki günlük değerin çeyrekleri (yuvarlanmış)."""
    stamp = pd.Timestamp(day)
    days = frame.date.dt.normalize()
    window = frame.loc[(days >= stamp - pd.Timedelta(days=BASELINE_DAYS)) & (days < stamp)]
    daily = window.groupby(window.date.dt.normalize()).apply(lambda rows: _before_returns(rows, metric))
    if len(daily) < MIN_BASELINE_DAYS:
        return None
    rounding = _round if metric in ('orders', 'units') else _round_money
    low, high = rounding(daily.quantile(0.25)), rounding(daily.quantile(0.75))
    first = (stamp - pd.Timedelta(days=BASELINE_DAYS)).date().isoformat()
    last = (stamp - pd.Timedelta(days=1)).date().isoformat()
    return {'type': 'typical_range', 'metric': metric, 'low': low, 'high': high, 'basis': _span(first, last)}


def _extremes(figures):
    known = [(f['value'], f['label']) for f in figures if f['value'] is not None]
    if len(known) < 2:
        return None
    last = known[-1][0] - known[-2][0]
    return {'type': 'extremes', 'highest': max(known)[1], 'lowest': min(known)[1],
            'last_direction': 'up' if last > 0 else 'down' if last < 0 else 'flat'}


def _comparison(kind, item, frame, period, figures, file):
    if kind == 'ratio':
        return _rate_change(frame, period, file, figures[0]['value'])
    if kind == 'trend':
        return _extremes(figures)
    if kind == 'comparison':
        return _change(item, frame, period)
    if period['start'] == period['end']:
        return _typical_range(item['metric'], frame, period['start'])
    if _is_new_total(kind, item) or _is_new_profit(kind, item, frame):
        return _period_change(item, frame, period, file)
    return None


def _product_table(frame, period, limit=MAX_TABLE_ROWS):
    """Dönemin ürünleri, iadeler düşülmeden, tutara göre: 6 ürüne kadar hepsi, fazlası ilk 5 + "Diğer"
    (others: Diğer'in içindeki ürünler tek tek)."""
    if 'product' not in frame or 'quantity' not in frame:
        return None
    rows = _in(frame, period['start'], period['end'])
    sold = _sold(rows).groupby('product').agg(units=('quantity', 'sum'), sales=('sales', 'sum'))
    if sold.empty:
        return None
    back = _returned_rows(rows).groupby('product').agg(units=('quantity', 'sum'), sales=('sales', 'sum')).abs()
    sold = sold.assign(returned=back.units.reindex(sold.index, fill_value=0),
                       returned_sales=back.sales.reindex(sold.index, fill_value=0)).reset_index()
    sold = sold.sort_values(['sales', 'product'], ascending=[False, True])
    line = lambda label, part, products=1: {  # noqa: E731
        'label': label, 'units': int(part.units.sum()), 'sales': _number(part.sales.sum()),
        'returned_units': int(part.returned.sum()), 'returned_sales': _number(part.returned_sales.sum()),
        'products': products}
    if len(sold) <= limit:
        table = [line(row['product'], sold.loc[[index]]) for index, row in sold.iterrows()]
    else:
        top, rest = sold.iloc[:limit - 1], sold.iloc[limit - 1:]
        table = [line(row['product'], top.loc[[index]]) for index, row in top.iterrows()]
        table.append(line(OTHER, rest, len(rest)))
        return {'type': 'products', 'rows': table,
                'others': [line(row['product'], rest.loc[[index]]) for index, row in rest.iterrows()]}
    return {'type': 'products', 'rows': table}


def _change_table(frame, change, limit=MAX_TABLE_ROWS):
    """Farkı en çok yapan ürünler (iadeler düşülmeden, tutar farkının büyüklüğüne göre), en fazla 5."""
    if 'product' not in frame or 'quantity' not in frame:
        return None

    def by_product(span):
        rows = _sold(_in(frame, span['start'], span['end']))
        return rows.groupby('product').agg(units=('quantity', 'sum'), sales=('sales', 'sum'))
    both = by_product(change['before_period']).join(by_product(change['after_period']), how='outer',
                                                     lsuffix='_before', rsuffix='_after').fillna(0)
    both = both.assign(diff=both.sales_after - both.sales_before)
    total = {'label': 'Toplam', 'before_units': int(both.units_before.sum()),
             'before_sales': _number(both.sales_before.sum()), 'after_units': int(both.units_after.sum()),
             'after_sales': _number(both.sales_after.sum())}
    both = both.loc[both['diff'] != 0]
    if both.empty:
        return None
    both = both.assign(size=both['diff'].abs()).rename_axis('product').reset_index()
    both = both.sort_values(['size', 'product'], ascending=[False, True])
    return {'type': 'product_changes', 'rows': [
        {'label': row['product'], 'before_units': int(row.units_before), 'before_sales': _number(row.sales_before),
         'after_units': int(row.units_after), 'after_sales': _number(row.sales_after)}
        for _, row in both.head(limit - 1).iterrows()], 'total': total}


def _group_values(frame, span, group):
    """Grup başına iadeler düşülmeden adet, tutar ve (varsa) sipariş sayısı."""
    rows = _sold(_in(frame, span['start'], span['end']))
    by = rows.groupby(group)
    values = by.agg(units=('quantity', 'sum'), sales=('sales', 'sum'))
    return values.assign(orders=by.order_id.nunique()) if 'order_id' in rows else values


def _change_row(label, before, after, orders):
    return {'label': label, 'before_units': int(before['units']), 'before_sales': _number(before['sales']),
            'after_units': int(after['units']), 'after_sales': _number(after['sales']),
            **({'before_orders': int(before['orders']), 'after_orders': int(after['orders'])} if orders else {})}


def _movers(item, frame, change):
    """Gruplu kıyasın tablosu ve sayıları, iadeler düşülmeden. Tek yönde (only): o yönde değişen gruplar farka göre,
    karşı yöndeki en büyük katkı notu yalnızca toplam listenin tersine anlamlı değiştiyse ('Yine de toplam arttı').
    İki yönde: farkın büyüklüğüne göre ilk 5, en çok artan ve en çok düşen mutlaka içinde.
    Döner: (tablo, bu yönde kaç grup, karşı yönde kaç grup, not)."""
    metric, group, only = item['metric'], item['request']['group_by'], item['request'].get('only')
    orders = metric == 'orders'
    before = _group_values(frame, change['before_period'], group)
    after = _group_values(frame, change['after_period'], group)
    both = before.join(after, how='outer', lsuffix='_before', rsuffix='_after').fillna(0)
    both = both.assign(diff=both[f'{metric}_after'] - both[f'{metric}_before']).rename_axis('label').reset_index()
    side = lambda row, when: {k: row[f'{k}_{when}'] for k in ('units', 'sales', 'orders') if f'{k}_{when}' in row}  # noqa: E731

    def total(span):
        rows = _sold(_in(frame, span['start'], span['end']))
        return {'units': rows.quantity.sum(), 'sales': rows.sales.sum(),
                'orders': rows.order_id.nunique() if 'order_id' in rows else 0}
    table_total = _change_row('Toplam', total(change['before_period']), total(change['after_period']), orders)
    rises, drops = both.loc[both['diff'] > 0], both.loc[both['diff'] < 0]
    note, up = None, change['after'] > change['before']
    if only is not None:
        drop = only == 'negative'
        moved = (drops if drop else rises).sort_values(['diff', 'label'], ascending=[drop, True])
        shown = moved.head(min(item['request'].get('limit', MAX_TABLE_ROWS - 1), MAX_TABLE_ROWS - 1))
        if significant(metric, change['before'], change['after']) and up == drop:
            other = rises if up else drops
            if not other.empty:
                top = other.sort_values(['diff', 'label'], ascending=[not up, True]).iloc[0]
                key = {'units': 'units', 'orders': 'orders'}.get(metric, 'sales')
                note = {'type': 'change_cause', 'label': top['label'], 'value': _number(top['diff']),
                        'before': _number(top[f'{key}_before']), 'after': _number(top[f'{key}_after'])}
        count, other_count = len(moved), None
    else:
        moved = both.loc[both['diff'] != 0].assign(size=lambda part: part['diff'].abs())
        moved = moved.sort_values(['size', 'label'], ascending=[False, True])
        shown = moved.head(MAX_TABLE_ROWS - 1)
        for extreme in (rises.sort_values(['diff', 'label'], ascending=[False, True]).head(1),
                        drops.sort_values(['diff', 'label']).head(1)):
            if not extreme.empty and extreme.label.iloc[0] not in set(shown.label):
                shown = pd.concat([shown.iloc[:-1], moved.loc[moved.label == extreme.label.iloc[0]]])
        shown = shown.sort_values(['size', 'label'], ascending=[False, True])
        count, other_count = (len(rises), len(drops)) if up or change['after'] == change['before'] else (
            len(drops), len(rises))
    rows = lambda part: [_change_row(row['label'], side(row, 'before'), side(row, 'after'), orders)  # noqa: E731
                         for _, row in part.iterrows()]
    table = {'type': 'product_changes', 'total': table_total, 'rows': rows(shown),
             'others': rows(moved.loc[~moved.label.isin(shown.label)])} if not shown.empty else None
    return table, count, other_count, note


def _select_changes(item, v2_result, frame, state, file):
    """'Kasım'da ürünlerin satışı Ekim'e göre nasıl değişti', 'düşen ürünler', 'şehirlere göre sipariş, bu ay geçen
    aya göre': toplam kıyas + değişen gruplar; grafik grup başına fark (yatay çubuk)."""
    period = _span(max(item['period']['start'], file['start']), min(item['period']['end'], file['end']))
    if state != 'ok':
        return None  # eksik veri ve dosya dışı: eski yol nedenini söyler
    change = _change(item, frame, period)
    if change is None:
        return None
    table, movers, others, note = _movers(item, frame, change)
    only = item['request'].get('only')
    up = change['after'] >= change['before']
    metric = item['metric']
    chart = {'type': 'hbar', 'figures': [
        {'metric': metric, 'value': _number(row[f'after_{metric}'] - row[f'before_{metric}']), 'label': row['label']}
        for row in table['rows']]} if table else None
    return Selection.model_validate({
        'kind': 'comparison', 'state': 'ok', 'period': period, 'file': _span(file['start'], file['end']),
        'answer': [{'metric': metric, 'value': change['after']}], 'comparison': change, 'note': note,
        'table': table, 'chart': chart, 'group': item['request']['group_by'],
        'direction': ('drop' if only == 'negative' else 'rise') if only else ('rise' if up else 'drop'),
        'movers': movers, 'others': others, 'scope': _scope(item), **_both_returned(frame, change),
        'buttons': [] if item['request']['group_by'] == 'product' else [{'action': 'show_changed_products'}]})


# --- aylık kırılım (17 Aralık kalıbı) ------------------------------------------------------------------------------

def _month_values(frame, period, group, metric, months):
    """{grup: {ay: değer}}: satış, adet, sipariş iadeler düşülmeden; kâr ve kâr marjı düşülmüş. Kaydı olmayan ay sonra
    boşalır; marjda o ay satışı olmayan grup boş (None)."""
    rows = _in(frame, period['start'], period['end'])
    rows = rows if metric in ('profit', 'margin') else _sold(rows)
    rows = rows.assign(_month=rows.date.dt.strftime('%Y-%m'))
    values = {}
    for (label, month), part in rows.groupby([group, '_month']):
        values.setdefault(str(label), {})[month] = (_rate_value(part, metric) if metric == 'margin'
                                                    else _value(part, metric))
    empty = None if metric == 'margin' else 0
    return {label: {m: by_month.get(m, empty) for m in months} for label, by_month in values.items()}


def _select_breakdown(item, v2_result, frame, state, file):
    """'Ürün bazında aylık satışlarım', 'her bölgenin aylık sipariş sayısı': son tam ayın ilki, ilk ve son kayıtlı ay
    arasında en çok artan ve düşen grup; tablo grup başına ay ay, grafik grup başına bir çizgi."""
    if state != 'ok':
        return None
    request, metric = item['request'], item['metric']
    period = _span(max(item['period']['start'], file['start']), min(item['period']['end'], file['end']))
    full = _full_months(period['start'], period['end'])
    if len(full) < 2:
        return None
    period = _span(f'{full[0]}-01', _month_end(full[-1]).isoformat())
    if item.get('filters'):  # süzgeçte kaydı olmayan ay: tabloda boş, ama "dosyada kayıt yok" notu değil
        rows = _in(frame, period['start'], period['end'])
        empty = set(full) - set(rows.date.dt.strftime('%Y-%m'))
    else:
        empty = set(v2_result['coverage']['months_without_records'])
    known = [m for m in full if m not in empty]
    if len(known) < 2:
        return None
    values = _month_values(frame, period, request['breakdown'], metric, full)
    if not values:
        return None
    if metric == 'margin':  # marjlar toplanmaz: grubun dönemdeki marjına göre
        rows = _in(frame, period['start'], period['end'])
        whole = {str(label): _rate_value(part, metric) or 0 for label, part in rows.groupby(request['breakdown'])}
        totals = sorted(values, key=lambda label: (-whole.get(label, 0), label))
    else:
        totals = sorted(values, key=lambda label: (-sum(values[label][m] or 0 for m in known), label))
    limit = request.get('limit')
    picked = limit if limit and limit < min(BREAKDOWN_SHOWN, len(totals)) else None
    pool = totals[:picked] if picked else totals
    first, last = known[0], known[-1]
    diff = {label: values[label][last] - values[label][first] for label in pool
            if values[label][last] is not None and values[label][first] is not None}
    riser = max(diff, key=lambda label: (diff[label], label)) if any(d > 0 for d in diff.values()) else None
    faller = min(diff, key=lambda label: (diff[label], label)) if any(d < 0 for d in diff.values()) else None
    size = min(BREAKDOWN_SHOWN, limit or BREAKDOWN_SHOWN, len(pool))
    must = [label for label in dict.fromkeys((riser, faller)) if label is not None]  # tabloda görünsünler
    shown = sorted(must + [label for label in pool if label not in must][:size - len(must)], key=totals.index)
    leader = max((label for label in pool if values[label][last] is not None),
                 key=lambda label: (values[label][last], label), default=None)
    if leader is None:
        return None
    answer = [{'metric': metric, 'value': _number(values[leader][last]), 'label': leader}]
    if metric == 'sales' and 'quantity' in frame:
        units = _month_values(frame, period, request['breakdown'], 'units', [last])
        answer.append({'metric': 'units', 'value': _number(units.get(leader, {}).get(last, 0)), 'label': leader})
    cell = lambda label, month: (None if month in empty or values[label][month] is None  # noqa: E731
                                 else _number(values[label][month]))
    counts = (_month_values(frame, period, request['breakdown'], 'units', full)
              if metric == 'sales' and 'quantity' in frame else None)
    units_of = lambda label: None if counts is None else [  # noqa: E731
        None if m in empty else int(counts.get(label, {}).get(m, 0)) for m in full]
    back = {}  # {(grup, ay): iade tutarı}, satış kırılımında
    if metric == 'sales':
        gone = _returned_rows(_in(frame, period['start'], period['end']))
        back = gone.groupby([gone[request['breakdown']].astype(str), gone.date.dt.strftime('%Y-%m')]).sales.sum().abs()
    back_of = lambda label: [None if m in empty else _number(back.get((label, m), 0)) for m in full]  # noqa: E731
    leader_rows = frame.loc[frame[request['breakdown']].astype(str) == leader]
    move = lambda label: label and {'label': label, 'before': _number(values[label][first]),  # noqa: E731
                                    'after': _number(values[label][last])}
    outside = sorted(set(v2_result['coverage']['months_outside_file']) - set(_months(period['start'], period['end'])))
    missing = [] if item.get('filters') else sorted(set(full) & empty)
    note = {'type': 'missing_months', 'months': missing, 'outside_file': outside} if missing or outside else None
    return Selection.model_validate({
        'kind': 'breakdown', 'state': 'ok', 'period': period, 'file': _span(file['start'], file['end']),
        'answer': answer, 'note': note,
        'returned': _returned(leader_rows, _span(f'{last}-01', _month_end(last).isoformat())) if metric == 'sales' else None,
        'table': {'type': 'breakdown', 'metric': metric, 'group': request['breakdown'], 'months': full,
                  'rows': [{'label': label, 'values': [cell(label, m) for m in full], 'units': units_of(label),
                            'returned_sales': back_of(label) if metric == 'sales' else None}
                           for label in shown],
                  'rise': move(riser), 'fall': move(faller), 'picked': picked},
        'chart': {'type': 'lines', 'figures': [{'metric': metric, 'value': cell(label, m), 'label': m, 'series': label}
                                               for label in shown for m in full]},
        'unfinished_month': _unfinished_month(item, period, file), 'scope': _scope(item),
        'buttons': [{'action': 'pick_month'}]})


# --- kâr marjı ve ortalama sipariş tutarı (17 Aralık kalıbı) -------------------------------------------------------

def _basis(rows, metric):
    """Oranın dayandığı rakamlar ya da (payda sıfırsa) None. Marj: kâr ve iadelerden sonra kalan satış; ortalama
    sipariş tutarı: iadeler düşülmeden satış ve sipariş."""
    if metric == 'margin':
        sales = rows.sales.sum()
        return {'sales': _number(sales), 'profit': _number(rows.profit.sum())} if sales > 0 else None
    sold = _sold(rows)
    orders = sold.order_id.nunique()
    return {'sales': _number(sold.sales.sum()), 'orders': int(orders)} if orders else None


def _ratio(rows, metric):
    basis = _basis(rows, metric)
    if basis is None:
        return None
    if metric == 'margin':
        return _number(round(basis['profit'] * 100 / basis['sales'], 2))
    return _number(round(basis['sales'] / basis['orders'], 2))


def _margin_table(frame, period, limit=MAX_TABLE_ROWS):
    """Ürün başına satış ve kâr (iadeler düşülmüş): zarar edenler üstte, ilk 5 + "Diğer"."""
    if 'product' not in frame or 'quantity' not in frame:
        return None
    rows = _in(frame, period['start'], period['end'])
    by = rows.groupby('product').agg(units=('quantity', 'sum'), sales=('sales', 'sum'),
                                     profit=('profit', 'sum')).rename_axis('product').reset_index()
    if by.empty:
        return None
    losses = by.loc[by.profit < 0].sort_values(['profit', 'product'])
    gains = by.loc[by.profit >= 0].sort_values(['profit', 'product'], ascending=[False, True])
    ordered = pd.concat([losses, gains])
    line = lambda label, part, products=1: {  # noqa: E731
        'label': label, 'units': int(part.units.sum()), 'sales': _number(part.sales.sum()),
        'profit': _number(part.profit.sum()), 'products': products}
    if len(ordered) <= limit:
        return {'type': 'margins', 'rows': [line(r['product'], ordered.loc[[i]]) for i, r in ordered.iterrows()]}
    top, rest = ordered.iloc[:limit - 1], ordered.iloc[limit - 1:]
    return {'type': 'margins', 'rows': [line(r['product'], top.loc[[i]]) for i, r in top.iterrows()]
            + [line(OTHER, rest, len(rest))]}


def _missing_note(item, v2_result, period):
    """Eksik ay ya da dosya dışı kalan aylar notu (süzgeçte kayıtsız ay dosyanın eksiği değil)."""
    missing = set(v2_result['coverage']['months_without_records'])
    if v2_result.get('compare_coverage'):
        missing |= set(v2_result['compare_coverage']['months_without_records'])
    if item.get('filters'):
        missing = set()
    outside = sorted(set(v2_result['coverage']['months_outside_file']) - set(_months(period['start'], period['end'])))
    return {'type': 'missing_months', 'months': sorted(missing), 'outside_file': outside} if (
        missing or outside) else None


def _file_gaps(frame, file):
    """Dosyanın ilk ve son ayı arasında hiç kaydı olmayan aylar."""
    if frame is None or 'date' not in frame:
        return []
    seen = set(pd.to_datetime(frame['date']).dt.strftime('%Y-%m'))
    return [month for month in _months(file['start'], file['end']) if month not in seen]


RATE_SERIES = ('margin', 'return_rate', 'avg_order_value')
MIN_RATE_UNITS = 10  # iade oranı sıralamasına girmek için satılmış en az adet: 2 satışın 1'i dönünce %50 yanıltır


def _is_rate_series(request, frame):
    """Oran sıralaması ya da ay ay oran (18 Aralık), süzgeçsiz: kâr marjı ve iade oranı ürün, kategori, şehir ya da
    aya göre; ortalama sipariş tutarı da (28 Aralık)."""
    metric, group = request['metric'], request.get('group_by')
    if (metric not in RATE_SERIES or group not in (*GROUPS, 'month')
            or 'compare_to' in request or request.get('breakdown') or request.get('only') or frame is None):
        return False
    if metric == 'avg_order_value':
        return ({'date', 'order_id', 'quantity', 'sales'} | ({group} if group != 'month' else set())) <= set(frame.columns)
    needed = {'date', 'product', 'quantity', 'sales'} | ({'profit'} if metric == 'margin' else set())
    return needed | ({group} if group != 'month' else set()) <= set(frame.columns)


def _rate_value(rows, metric):
    """Satırların oranı (bir ondalık) ya da payda sıfırsa None. Marj: kâr / iadelerden sonra kalan satış; iade oranı:
    iade adedi / iadeler düşülmeden satılan adet. Ortalama sipariş tutarı: _ratio (iki ondalık, tutar)."""
    if metric == 'avg_order_value':
        return _ratio(rows, metric)
    if metric == 'margin':
        sales = rows.sales.sum()
        return _number(round(rows.profit.sum() * 100 / sales, 1)) if sales > 0 else None
    sold = _sold(rows).quantity.sum()
    return _number(round(abs(_returned_rows(rows).quantity.sum()) * 100 / sold, 1)) if sold > 0 else None


def _rate_rows(rows, metric, group='product'):
    """Grup başına oran ve dayanağı: marjda adet, satış, kâr; iade oranında satılan ve iade adedi, iade tutarı;
    ortalama sipariş tutarında iadeler düşülmeden adet, satış, sipariş."""
    if metric == 'margin':
        by = rows.groupby(group).agg(units=('quantity', 'sum'), sales=('sales', 'sum'), profit=('profit', 'sum'))
        by = by.loc[by.sales > 0]
        return by.assign(rate=(by.profit * 100 / by.sales).round(1))
    if metric == 'avg_order_value':
        by = _sold(rows).groupby(group).agg(units=('quantity', 'sum'), sales=('sales', 'sum'),
                                            orders=('order_id', 'nunique'))
        by = by.loc[by.orders > 0]
        back = _returned_rows(rows).groupby(group).agg(units=('quantity', 'sum'), sales=('sales', 'sum')).abs()
        by = by.assign(returned=back.units.reindex(by.index, fill_value=0),
                       returned_sales=back.sales.reindex(by.index, fill_value=0))
        return by.assign(rate=(by.sales / by.orders).round(2))
    sold = _sold(rows).groupby(group).quantity.sum()
    back = _returned_rows(rows).groupby(group).agg(units=('quantity', 'sum'), back=('sales', 'sum')).abs()
    by = pd.DataFrame({'sold': sold}).join(back).fillna(0)
    by = by.loc[by.sold > 0]
    return by.assign(rate=(by.units * 100 / by.sold).round(1))


def _rate_table(by, metric, labels):
    """Sıradaki grupların tablosu, sıra korunur; 6'dan çoksa ilk 5 + "Diğer". İade oranında iadesi olmayan grup
    tabloya girmez (iade tablosu iade gelen grupları listeler). Ortalama sipariş tutarında sıralama tablosu
    (sipariş · adet · tutar)."""
    if metric == 'avg_order_value':
        return {'type': 'ranking', 'rows': [
            {'label': label, 'units': int(by.loc[label, 'units']), 'sales': _number(by.loc[label, 'sales']),
             'returned_units': int(by.loc[label, 'returned']),
             'returned_sales': _number(by.loc[label, 'returned_sales']),
             'orders': int(by.loc[label, 'orders'])} for label in labels[:MAX_TABLE_ROWS]]}
    if metric == 'margin':
        line = lambda label, part, products=1: {  # noqa: E731
            'label': label, 'units': int(part.units.sum()), 'sales': _number(part.sales.sum()),
            'profit': _number(part.profit.sum()), 'products': products}
        kind = 'margins'
    else:
        labels = [label for label in labels if by.loc[label, 'units'] >= 1]
        line = lambda label, part, products=1: {  # noqa: E731
            'label': label, 'sold_units': int(part.sold.sum()), 'returned_units': int(part.units.sum()),
            'returned_sales': _number(part.back.sum()), 'products': products}
        kind = 'returns'
    if not labels:
        return None
    if len(labels) <= MAX_TABLE_ROWS:
        return {'type': kind, 'rows': [line(label, by.loc[[label]]) for label in labels]}
    top, rest = labels[:MAX_TABLE_ROWS - 1], labels[MAX_TABLE_ROWS - 1:]
    return {'type': kind, 'rows': [line(label, by.loc[[label]]) for label in top] + [line(OTHER, by.loc[rest], len(rest))]}


def _enough_sold(by):
    return by.sold >= MIN_RATE_UNITS


def _few_sold_returns(item, v2_result, frame, period, fields, enough):
    """İade oranı karşılaştırılamayacak kadar az satışta (28 Aralık): oran yerine iade adedine göre sıra. Bütün yılda
    oranlar karşılaştırılabiliyorsa düğmesi. Hiç iade yoksa None."""
    group = item['request']['group_by']
    table = _return_table(frame, period, group=group, by='units')
    if table is None:
        return None
    figures = [{'metric': 'returns', 'label': row['label'], 'value': row['returned_units']}
               for row in table['rows'] if row['products'] == 1]
    buttons = [{'action': 'monthly_rate'}]
    file, year = fields['file'], period['end'][:4]
    whole = _span(max(f'{year}-01-01', file['start']), min(f'{year}-12-31', file['end']))
    if group == 'product' and not fields['scope'] and whole != period:
        by = _rate_rows(_in(frame, whole['start'], whole['end']), 'return_rate')
        if _enough_sold(by).sum() >= 2:
            buttons.insert(0, {'action': 'rate_ranking', 'period': whole})
    return Selection.model_validate({
        **fields, 'kind': 'ranking', 'period': period, 'answer': figures, 'table': table, 'enough_sold': enough,
        'returned': _returned(frame, period), 'chart': {'type': 'hbar', 'figures': figures},
        'note': _missing_note(item, v2_result, period), 'buttons': buttons})


def _select_rate_series(item, v2_result, frame, state, file):
    """Oran sıralaması: ürünler orana göre, tablo marj ya da iade kartı. Ay ay oran: tam aylar, kaydı olmayan ay boş."""
    if state != 'ok':
        return None
    metric, request = item['metric'], item['request']
    period = _span(max(item['period']['start'], file['start']), min(item['period']['end'], file['end']))
    fields = {'state': 'ok', 'file': _span(file['start'], file['end']), 'scope': _scope(item)}
    if request['group_by'] == 'month':
        full = _full_months(period['start'], period['end'])
        if len(full) < 2:
            return None
        period = _span(f'{full[0]}-01', _month_end(full[-1]).isoformat())
        gaps = set(v2_result['coverage']['months_without_records'])
        figures = []
        for month in full:
            value = None if month in gaps else _rate_value(_in(frame, f'{month}-01', _month_end(month).isoformat()),
                                                           metric)
            figures.append({'metric': metric, 'label': month, 'value': 0 if value is None and month not in gaps
                            else value})
        if sum(f['value'] is not None for f in figures) < 2:
            return None
        note = _missing_note(item, v2_result, period)
        empty = [f['label'] for f in figures if f['value'] is None]
        if note is None and empty:  # süzgeçli soru: dosyanın hiç kaydı olmayan ayı yine söylenir
            note = {'type': 'missing_months', 'months': empty, 'outside_file': []}
        return Selection.model_validate({
            **fields, 'kind': 'trend', 'period': period, 'answer': figures, 'comparison': _extremes(figures),
            'note': note, 'chart': {'type': 'line', 'figures': figures}, 'buttons': [{'action': 'show_products'}],
            'unfinished_month': _unfinished_month(item, period, file) if metric == 'avg_order_value' else None})
    group = request['group_by']
    by = _rate_rows(_in(frame, period['start'], period['end']), metric, group)
    if by.empty:
        return None
    # Az satılanlar sıraya girmez. Yeterince satılan ikiden azsa karşılaştırılacak oran yoktur: iade adedi sıralanır.
    too_few = 0
    if metric == 'return_rate':
        enough = _enough_sold(by)
        too_few = int((~enough).sum())
        if too_few and enough.sum() < 2:
            few = _few_sold_returns(item, v2_result, frame, period, fields, int(enough.sum()))
            if few is not None:
                return few
            too_few = 0  # hiç iade yok: sıralanacak bir şey de yok
        elif too_few:
            by = by.loc[enough]
    ascending = request.get('order') == 'asc'
    by = by.rename_axis('label').reset_index().sort_values(['rate', 'label'], ascending=[ascending, True])
    by = by.set_index('label')
    labels = list(by.index[:request.get('limit') or len(by)])
    figures = [{'metric': metric, 'label': label, 'value': _number(by.loc[label, 'rate'])} for label in labels]
    losses = metric == 'margin' and (by.profit < 0).any() and not all(
        label in labels for label in by.index[by.profit < 0])
    return Selection.model_validate({
        **fields, 'kind': 'ranking', 'period': period, 'answer': figures, 'table': _rate_table(by, metric, labels),
        'chart': {'type': 'hbar', 'figures': figures},
        'note': _missing_note(item, v2_result, period), 'too_few': too_few or None,
        'ranked_from': len(by) if metric == 'avg_order_value' else None,
        'buttons': [{'action': 'monthly_rate'}] if metric == 'return_rate' else [{'action': 'show_orders'}]
        if metric == 'avg_order_value' else [{'action': 'show_loss_products' if losses else 'pick_month'}]})


def _select_rate_changes(item, v2_result, frame, state, file):
    """'Kategorilerin kâr marjı Kasım ile Ekim arasında nasıl değişti': genel oranın kıyası ve grup başına iki dönemin
    oranı, en çok artandan en çok düşene (6'dan çoksa en çok artan 3 ve en çok düşen 3)."""
    if state != 'ok':
        return None  # eksik veriyle kıyas: eski yol nedenini söyler
    metric, group = item['metric'], item['request']['group_by']
    period = _span(max(item['period']['start'], file['start']), min(item['period']['end'], file['end']))
    change = _change(item, frame, period, value=lambda part: _rate_value(part, metric))
    if change is None or change['before'] is None or change['after'] is None:
        return None
    before = change['before_period']
    after_rows = _rate_rows(_in(frame, period['start'], period['end']), metric, group).rate
    before_rows = _rate_rows(_in(frame, before['start'], before['end']), metric, group).rate
    labels = sorted(set(after_rows.index) | set(before_rows.index), key=str)
    rows = [{'label': str(label), 'before': _number(before_rows[label]) if label in before_rows else None,
             'after': _number(after_rows[label]) if label in after_rows else None} for label in labels]
    both = [row for row in rows if row['before'] is not None and row['after'] is not None]
    if not both:
        return None
    moved = lambda row: row['after'] - row['before']  # noqa: E731
    both.sort(key=lambda row: (-moved(row), row['label']))
    only = {'negative': 'drop', 'positive': 'rise'}.get(item['request'].get('only'))
    side = [row for row in both if (moved(row) < 0 if only == 'drop' else moved(row) > 0)] if only else []
    if side:  # tek yön: yalnız o yöndekiler, en çok değişen önce
        shown = (side[::-1] if only == 'drop' else side)[:MAX_TABLE_ROWS]
    elif len(both) <= MAX_TABLE_ROWS:
        shown = both
    else:
        shown = both[:MAX_TABLE_ROWS // 2] + both[-(MAX_TABLE_ROWS // 2):]
    answer = [{'metric': metric, 'value': change['after']}]
    return Selection.model_validate({
        'kind': 'comparison', 'state': 'ok', 'period': period, 'file': _span(file['start'], file['end']),
        'answer': answer, 'comparison': change, 'note': _missing_note(item, v2_result, period),
        'table': {'type': 'rate_changes', 'metric': metric, 'group': group, 'rows': shown,
                  'rose': sum(moved(row) > 0 for row in both), 'fell': sum(moved(row) < 0 for row in both),
                  'only': only},
        'chart': _chart('comparison', 'ok', item, frame, answer, change),
        'buttons': [{'action': {'margin': 'show_changed_products', 'return_rate': 'monthly_rate'}.get(metric, 'show_orders')}]})


def _select_ratio(item, v2_result, frame, state, file):
    """Kâr marjı ve ortalama sipariş tutarı: tek dönem (önceki eşit dönemle) ya da iki dönem kıyası."""
    if state != 'ok':
        return None  # dosya dışı, kayıt yok, eksik veriyle kıyas: eski yol nedenini söyler
    metric = item['metric']
    period = _span(max(item['period']['start'], file['start']), min(item['period']['end'], file['end']))
    rows = _in(frame, period['start'], period['end'])
    basis, value = _basis(rows, metric), _ratio(rows, metric)
    if basis is None:
        return None
    answer = [{'metric': metric, 'value': value}]
    note = _missing_note(item, v2_result, period)
    fields = {'state': 'ok', 'period': period, 'file': _span(file['start'], file['end']), 'answer': answer,
              'basis': basis, 'scope': _scope(item)}
    if 'compare_to' in item:
        change = _change(item, frame, period, value=lambda part: _ratio(part, metric))
        if change is None or change['before'] is None:
            return None
        before = change['before_period']
        fields.update(before_basis=_basis(_in(frame, before['start'], before['end']), metric))
        return Selection.model_validate({
            **fields, 'kind': 'comparison', 'comparison': change, 'note': note,
            'chart': _chart('comparison', 'ok', item, frame, answer, change),
            **(_both_returned(frame, change) if metric == 'avg_order_value' else {}),
            'buttons': [{'action': 'show_changed_products' if metric == 'margin' else 'show_orders'}]})
    comparison = None
    before = _previous(period, file)
    if before is not None:
        old = _ratio(_in(frame, before['start'], before['end']), metric)
        if old is not None:
            comparison = {'type': 'change', 'metric': metric, 'before': old, 'after': value,
                          'before_period': before, 'after_period': period}
    # Notlar: eksik ay önce, sonra zarar edenler (marjda metin hepsini yazar, ayrıntıya gitmez).
    candidates = ([note] if note else []) + (sorted(_loss_notes(frame, period), key=note_rank)
                                             if metric == 'margin' else [])
    losses = [n for n in candidates if n['type'] == 'loss']
    return Selection.model_validate({
        **fields, 'kind': 'ratio', 'comparison': comparison, 'note': candidates[0] if candidates else None,
        'hidden_notes': candidates[1:],
        'table': _margin_table(frame, period) if metric == 'margin' else None,
        'returned': _returned(frame, period) if metric == 'avg_order_value' else None,
        'buttons': ([{'action': 'show_loss_products' if losses else 'show_products'}]
                    if metric == 'margin' else [{'action': 'show_orders'}])})


def _returned(frame, period):
    """Dönemde iade edilenler: adet, tutar (artı) ve tek ürünse adı."""
    back = _returned_rows(_in(frame, period['start'], period['end']))
    if back.empty:
        return None
    units = int(abs(back.quantity.sum())) if 'quantity' in back else len(back)
    label = back['product'].iloc[0] if 'product' in back and back['product'].nunique() == 1 else None
    return {'units': max(units, 1), 'sales': _number(abs(back.sales.sum())), 'label': label}


def _both_returned(frame, change):
    """Kıyasın iki döneminde iade edilenler: iki satış tutarının da kalanı yazılabilsin (22 Aralık 2026)."""
    return {'returned': _returned(frame, change['after_period']),
            'before_returned': _returned(frame, change['before_period'])}


def _days(span):
    return (date.fromisoformat(span['end']) - date.fromisoformat(span['start'])).days + 1


def _complete_month(span):
    return span['start'][8:] == '01' and _month_end(span['end'][:7]).isoformat() == span['end'] \
        and span['start'][:7] == span['end'][:7]


def _change(item, frame, period, value=None):
    """Eski → yeni. Gün sayısı farklıysa (iki tam ay hariç) kıyas, sorulan dönemin aynı uzunluktaki başıyla yapılır:
    8 günlük Aralık 30 günlük Kasım'la değil, 1–8 Kasım'la. Şimdiki dönem daha uzunsa None (seçim yok).
    value: dönemin satırlarından rakam (oranlarda _ratio); verilmezse ölçünün kendi toplamı."""
    before = _span(item['compare_to']['start'], item['compare_to']['end'])
    new = value is not None or _is_new_comparison('comparison', item)
    row = {'previous': 0, 'current': 0} if new else item['comparison']['rows'][0]  # yeni kalıp kendisi toplar
    change = {'type': 'change', 'metric': item['metric'], 'before': _number(row['previous']),
              'after': _number(row['current']), 'before_period': before, 'after_period': period}
    if value is None:
        value = (lambda rows: _before_returns(rows, item['metric'])) if new else (  # noqa: E731
            lambda rows: _value(rows, item['metric']))
    if new:
        change.update(before=_number(value(_in(frame, before['start'], before['end']))),
                      after=_number(value(_in(frame, period['start'], period['end']))))
    aligned = _aligned(period, before)
    if aligned is None:
        return None
    if aligned == before:
        return change
    return {**change, 'before': _number(value(_in(frame, aligned['start'], aligned['end']))),
            'before_period': aligned, 'asked_period': before}


def _aligned(period, before):
    """Kıyasta kullanılacak önceki dönem. Gün sayısı aynıysa (ya da ikisi de tam ay) before'un kendisi; farklıysa
    before'un period ile aynı uzunluktaki başı (8 günlük Aralık → 1–8 Kasım); period daha uzunsa None."""
    if _days(period) == _days(before) or (_complete_month(period) and _complete_month(before)):
        return before
    if _days(period) > _days(before):
        return None
    end = date.fromisoformat(before['start']).toordinal() + _days(period) - 1
    return _span(before['start'], date.fromordinal(end).isoformat())


def _loss_notes(frame, period):
    if 'profit' not in frame or 'product' not in frame:
        return []
    by_product = _in(frame, period['start'], period['end']).groupby('product').profit.sum()
    return [{'type': 'loss', 'label': name, 'value': _number(value)}
            for name, value in by_product.items() if value <= -LOSS_THRESHOLD]


def _cause_note(item, frame, comparison=None):
    """Kıyasta farkın en büyük kaynağı olan ürün (iki dönem arasındaki değişimi en büyük olan). Kıyas hizalandıysa
    (1–8 Aralık ↔ 1–8 Kasım) kıyasın dönemleriyle."""
    if 'product' not in frame or item['metric'] == 'orders':
        return []
    column = COLUMN[item['metric']]
    after = comparison['after_period'] if comparison else item['period']
    earlier = comparison['before_period'] if comparison else item['compare_to']
    now = _in(frame, after['start'], after['end']).groupby('product')[column].sum()
    before = _in(frame, earlier['start'], earlier['end']).groupby('product')[column].sum()
    change = now.sub(before, fill_value=0)
    if change.empty or change.abs().max() == 0:
        return []
    name = change.abs().idxmax()
    return [{'type': 'change_cause', 'label': name, 'value': _number(change[name])}]


def _notes(kind, state, item, v2_result, frame, period, figures, comparison=None):
    missing = set(v2_result['coverage']['months_without_records'])
    if v2_result.get('compare_coverage'):
        missing |= set(v2_result['compare_coverage']['months_without_records'])
    if item.get('filters') and kind != 'trend':  # süzgeçte kaydı olmayan ay dosyanın eksiği değil; trendde boş ay
        missing = set()
    if kind == 'trend':
        missing &= set(_full_months(period['start'], period['end']))
    outside = sorted(set(v2_result['coverage']['months_outside_file']) - set(_months(period['start'], period['end'])))
    candidates = [{'type': 'missing_months', 'months': sorted(missing), 'outside_file': outside}] if (
        missing or outside) else []
    # Kârı cevapta zaten yazan ürünün zarar notu aynı rakamı tekrar eder: aday olmaz.
    shown = {f['label'] for f in figures if f['metric'] == 'profit' and f.get('label')}
    losses = [note for note in _loss_notes(frame, period) if note['label'] not in shown]
    if _is_new_total(kind, item) or kind == 'ratio' or (state == 'ok' and (_is_new_comparison(kind, item)
                                                         or _is_new_ranking(kind, item, frame)
                                                         or _is_new_trend(kind, item, frame))):
        losses.sort(key=note_rank)  # soru satış: zarar notu ayrıntıya gider, metinde değişimin nedeni yazılır
        if comparison is not None and comparison['type'] == 'change':
            candidates += _period_cause(comparison, frame)
        candidates.sort(key=note_rank)
        return (candidates[0], candidates[1:] + losses) if candidates else (None, losses)
    candidates += losses
    if kind == 'comparison' and state == 'ok' and item['metric'] != 'profit':  # kâr kıyasında tablo söyler
        candidates += _cause_note(item, frame, comparison if comparison and comparison['type'] == 'change' else None)
    candidates.sort(key=note_rank)
    return (candidates[0], candidates[1:]) if candidates else (None, [])


def _monthly_bars(item, frame):
    """Eksik veriyle kıyas: iki dönemin kapsadığı ayların değerleri, kaydı olmayan ay boşluk."""
    start = min(item['period']['start'], item['compare_to']['start'])
    end = max(item['period']['end'], item['compare_to']['end'])
    rows = _in(frame, start, end)
    value = _before_returns if _is_new_comparison('comparison', item) else _value
    by_month = rows.groupby(rows.date.dt.strftime('%Y-%m')).apply(lambda part: value(part, item['metric']))
    return [{'metric': item['metric'], 'value': _number(by_month[m]) if m in by_month else None, 'label': m}
            for m in _months(start, end)]


def _chart(kind, state, item, frame, figures, comparison=None):
    if state == 'insufficient_data':
        return {'type': 'bars', 'figures': _monthly_bars(item, frame)}
    if state != 'ok':
        return None
    if kind in ('ranking', 'distribution'):
        return {'type': 'hbar', 'figures': figures}
    if kind == 'trend':
        return {'type': 'line', 'figures': figures}
    if kind == 'comparison':
        before, after = comparison['before_period'], comparison['after_period']
        return {'type': 'pair', 'figures': [
            {'metric': item['metric'], 'value': comparison[side],
             'label': period_words(span['start'], span['end'])} for side, span in (('before', before), ('after', after))]}
    return None


def _last_full_month(file):
    end = date.fromisoformat(file['end'])
    month = end.strftime('%Y-%m') if end == _month_end(end.strftime('%Y-%m')) else (
        f'{end.year - 1}-12' if end.month == 1 else f'{end.year}-{end.month - 1:02d}')
    return _span(f'{month}-01', _month_end(month).isoformat()) if f'{month}-01' >= file['start'] else None


def _alternative_compare(item, v2_result):
    """Eksik ay iki dönemden atılınca kalan, aynı sıradaki tam aylar: Haziran–Ağustos ile Eylül–Kasım, Ağustos
    kayıtsızsa Haziran–Temmuz ile Eylül–Ekim. Dönemler tam ay ve eşit uzunlukta değilse öneri yok."""
    now, before = item['period'], item['compare_to']
    now_months, before_months = _full_months(now['start'], now['end']), _full_months(before['start'], before['end'])
    if (len(now_months) != len(before_months) or now_months != _months(now['start'], now['end'])
            or before_months != _months(before['start'], before['end'])):
        return None
    missing = set(v2_result['coverage']['months_without_records'])
    missing |= set((v2_result.get('compare_coverage') or {}).get('months_without_records', []))
    kept = [i for i, pair in enumerate(zip(now_months, before_months)) if not set(pair) & missing]
    if not kept or kept != list(range(kept[0], kept[-1] + 1)) or len(kept) == len(now_months):
        return None
    pick = lambda months: _span(f'{months[kept[0]]}-01', _month_end(months[kept[-1]]).isoformat())  # noqa: E731
    return {'action': 'compare', 'period': pick(now_months), 'compare_to': pick(before_months)}


def _buttons(kind, state, item, v2_result, note, hidden, figures, frame=None):
    file = v2_result['coverage']['file']
    if item.get('filters') and frame is not None and _one_product(frame) and kind in ('count', 'total', 'comparison'):
        return [{'action': 'show_orders'}]  # tek ürüne süzülmüş cevapta "ürünlere göre" boş bir liste olur
    if state in ('outside_file', 'no_records'):
        latest = _last_full_month(file)
        return [{'action': 'upload_file'}] + ([{'action': 'show_period', 'period': latest}] if latest else [])
    if state == 'insufficient_data':
        alternative = _alternative_compare(item, v2_result)
        return [{'action': 'upload_file'}] + ([alternative] if alternative else [])
    losses = any(n['type'] == 'loss' for n in [note, *hidden] if n) or any(
        f['metric'] == 'profit' and f['value'] is not None and f['value'] < 0 for f in figures)
    # Ürün listesi cevapta çizildiği için "Ürünlere göre göster" yok (18 Aralık kartları): zarar eden varsa onlar,
    # yoksa siparişler.
    loss_or_orders = [{'action': 'show_loss_products' if losses else 'show_orders'}]
    if kind == 'count':
        return [{'action': 'show_orders'}] if item['metric'] == 'orders' else loss_or_orders
    if kind == 'ratio':
        return [{'action': 'monthly_rate'}] if item['metric'] == 'return_rate' else [{'action': 'show_products'}]
    if kind == 'total':
        return loss_or_orders
    if kind == 'ranking' and item['request'].get('only'):
        return [{'action': 'show_products'}]  # zarar edenler listesi zaten zararları gösteriyor
    if kind == 'ranking':
        return [{'action': 'show_products'}] + ([{'action': 'show_loss_products'}] if losses else [])
    if kind == 'trend':
        return [{'action': 'pick_month'}] + ([{'action': 'upload_file'}] if note and
                                             note['type'] == 'missing_months' else [])
    if kind == 'comparison' and losses:
        return [{'action': 'show_loss_products'}]  # farkı yapan ürünler cevapta listelendi
    return [{'action': 'show_changed_products'}]


def _select_returns(item, v2_result, frame, by_return_day=False):
    """"Geçen ay kaç ürün iade edildi" (18 Aralık): iade adedi ve tutarı, önceki dönemin iade adedi, iade gelen
    ürünler listesi. Dosyadaki eksi satırlar aracın iade kuralıyla aynı sonucu vermiyorsa eski yol."""
    file = v2_result['coverage']['file']
    period = _span(max(item['period']['start'], file['start']), min(item['period']['end'], file['end']))
    back, _ = _rate(frame, period)
    if back != _number(item['answer'].get('total', {}).get('value', back)) and 'total' in item['answer']:
        return None
    returned = _returned(frame, period)
    products = item['answer'].get('products')  # aracın kendi toplamı başka çıktıysa (ör. iade başka işaretli) eski yol
    if products is not None and abs(sum(p['amount'] for p in products) - (returned['sales'] if returned else 0)) > 0.01:
        return None
    comparison = None
    before = _previous(period, file)
    if before is not None:
        comparison = {'type': 'change', 'metric': 'returns', 'before': _rate(frame, before)[0], 'after': back,
                      'before_period': before, 'after_period': period}
    return Selection.model_validate({
        'kind': 'total', 'state': 'ok', 'period': period, 'file': _span(file['start'], file['end']),
        'answer': [{'metric': 'returns', 'value': back}], 'comparison': comparison,
        'table': _return_table(frame, period, sold_known=not by_return_day) if back else None, 'returned': returned,
        'scope': _scope(item), 'buttons': [{'action': 'monthly_rate'}]})


def _select_returns_change(item, v2_result, frame, state, file, by_return_day=False):
    """"Kasım'da iadelerim Ekim'e göre arttı mı" (28 Aralık): iki dönemin iade adedi ve tutarı (eşit günle), şimdiki
    dönemde iade gelen ürünler. Dosyadaki eksi satırlar aracın iade kuralıyla aynı sonucu vermiyorsa eski yol."""
    if state != 'ok' or not {'date', 'quantity', 'sales', 'product'} <= set(frame.columns):
        return None
    period = _span(max(item['period']['start'], file['start']), min(item['period']['end'], file['end']))
    change = _change(item, frame, period, value=lambda part: abs(_returned_rows(part).quantity.sum()))
    group = item['request'].get('group_by')
    counted = (item.get('comparison') or {}).get('rows')  # kategori ve şehirde aracın toplamı olmayabilir
    if change is None or (counted or not group) and change['after'] != _number(counted[0]['current']):
        return None
    if group and group not in frame:
        return None
    answer = [{'metric': 'returns', 'value': change['after']}]
    table = _return_table(frame, period, sold_known=not by_return_day) if change['after'] else None
    if group:
        only = item['request'].get('only') if item['request'].get('sort_by') == 'change' else None
        table = _return_change_table(frame, change, group, only)
    return Selection.model_validate({
        'kind': 'comparison', 'state': 'ok', 'period': period, 'file': _span(file['start'], file['end']),
        'answer': answer, 'comparison': change, 'note': _missing_note(item, v2_result, period),
        'chart': _chart('comparison', 'ok', item, frame, answer, change), 'table': table,
        **_both_returned(frame, change), 'scope': _scope(item), 'buttons': [{'action': 'monthly_rate'}]})


def _return_change_table(frame, change, group, only=None):
    """İade adedi değişen gruplar, değişimin büyüklüğüne göre; en çok artan ve en çok azalan mutlaka içinde. only: yalnız
    artanlar ('positive') ya da azalanlar; o yönde grup yoksa hepsi (yazıcı olmadığını söyler)."""
    def back(span):
        return _returned_rows(_in(frame, span['start'], span['end'])).groupby(group).quantity.sum().abs()
    before, after = back(change['before_period']), back(change['after_period'])
    both = pd.DataFrame({'before': before, 'after': after}).fillna(0).astype(int).rename_axis('label').reset_index()
    both = both.assign(diff=both.after - both.before)
    moved = both.loc[both['diff'] != 0].assign(size=lambda part: part['diff'].abs()).sort_values(
        ['size', 'label'], ascending=[False, True])
    if moved.empty:
        return None
    asked = moved.loc[moved['diff'] > 0 if only == 'positive' else moved['diff'] < 0] if only else moved
    moved = moved if asked.empty else asked
    shown = moved.head(MAX_TABLE_ROWS)
    for side in (moved.loc[moved['diff'] > 0].head(1), moved.loc[moved['diff'] < 0].head(1)):
        if not side.empty and side.label.iloc[0] not in set(shown.label):
            shown = pd.concat([shown.iloc[:-1], side])
    return {'type': 'return_changes', 'group': group, 'rose': int((both['diff'] > 0).sum()),
            'fell': int((both['diff'] < 0).sum()),
            'rows': [{'label': str(row.label), 'before': int(row.before), 'after': int(row.after)}
                     for row in shown.itertuples()]}


def _select_returns_trend(item, v2_result, frame, state, file):
    """"Ay ay kaç iade geldi" (28 Aralık): tam aylarda geri gelen adet ve tutar. Ekstrede kaydı olup iadesi olmayan ay 0,
    hiç kaydı olmayan ay boştur."""
    if state != 'ok' or not {'date', 'quantity', 'sales'} <= set(frame.columns):
        return None
    period = _span(max(item['period']['start'], file['start']), min(item['period']['end'], file['end']))
    full = _full_months(period['start'], period['end'])
    if len(full) < 2:
        return None
    period = _span(f'{full[0]}-01', _month_end(full[-1]).isoformat())
    gaps, rows = set(v2_result['coverage']['months_without_records']), []
    for month in full:
        back = _returned_rows(_in(frame, f'{month}-01', _month_end(month).isoformat()))
        empty = month in gaps
        rows.append({'label': month, 'returned_units': None if empty else int(abs(back.quantity.sum())),
                     'returned_sales': None if empty else _number(abs(back.sales.sum()))})
    figures = [{'metric': 'returns', 'label': row['label'], 'value': row['returned_units']} for row in rows]
    unfinished = _unfinished_month(item, period, file)
    so_far = _returned_rows(_in(frame, f'{unfinished}-01', file['end'])).quantity.sum() if unfinished else None
    if sum(f['value'] is not None for f in figures) < 2:
        return None
    return Selection.model_validate({
        'kind': 'trend', 'state': 'ok', 'period': period, 'file': _span(file['start'], file['end']),
        'answer': figures, 'comparison': _extremes(figures), 'chart': {'type': 'line', 'figures': figures},
        'table': {'type': 'return_months', 'rows': rows}, 'note': _missing_note(item, v2_result, period),
        'unfinished_month': unfinished, 'unfinished_returns': None if so_far is None else int(abs(so_far)),
        'scope': _scope(item), 'buttons': [{'action': 'monthly_rate'}]})


def _select_returns_ranking(item, v2_result, frame, state, file, by_return_day=False):
    """"Geçen ay en çok iade gelen ürün hangisi" (19 Aralık): iade adedine göre ürün, kategori ya da şehir; tabloda
    satılan adet, iade adedi ve tutarı."""
    if state != 'ok':
        return None
    group = item['request']['group_by']
    period = _span(max(item['period']['start'], file['start']), min(item['period']['end'], file['end']))
    table = _return_table(frame, period, group=group, by='units', sold_known=not by_return_day)
    if table is None:
        return None
    named = [row for row in table['rows'] if row['products'] == 1]
    figures = [{'metric': 'returns', 'label': row['label'], 'value': row['returned_units']}
               for row in named[:item['request'].get('limit') or len(named)]]
    return Selection.model_validate({
        'kind': 'ranking', 'state': 'ok', 'period': period, 'file': _span(file['start'], file['end']),
        'answer': figures, 'note': _missing_note(item, v2_result, period), 'table': table,
        'returned': _returned(frame, period), 'chart': {'type': 'hbar', 'figures': figures}, 'scope': _scope(item),
        'buttons': [{'action': 'monthly_rate'}]})


def _select_profit_changes(item, v2_result, frame, state, file):
    """Gruplu kâr kıyası: kâr kıyası cevabının aynısı, tablo sorulan gruba göre (ürün, kategori, şehir)."""
    if state != 'ok':
        return None
    period = _span(max(item['period']['start'], file['start']), min(item['period']['end'], file['end']))
    change = _change(item, frame, period, value=lambda part: part.profit.sum())
    if change is None:
        return None
    figures = [{'metric': 'profit', 'value': change['after']}]
    note, hidden = _notes('comparison', state, item, v2_result, frame, period, figures, change)
    return Selection.model_validate({
        'kind': 'comparison', 'state': 'ok', 'period': period, 'file': _span(file['start'], file['end']),
        'answer': figures, 'comparison': change, 'note': note, 'hidden_notes': hidden,
        'chart': _chart('comparison', 'ok', item, frame, figures, change),
        'table': _profit_change_table(frame, change, item['request']['group_by']), 'scope': _scope(item),
        'buttons': _buttons('comparison', state, item, v2_result, note, hidden, figures, frame)})


def _select_return_rate_change(item, v2_result, frame, state, file):
    """"Geçen ay iade oranım Ekim'e göre arttı mı" (19 Aralık): iki dönemin oranı (eşit günle), şimdiki dönemde
    satılan ve geri gelen adet, iade gelen ürünler."""
    if state != 'ok':
        return None  # eksik veriyle kıyas: eski yol nedenini söyler
    period = _span(max(item['period']['start'], file['start']), min(item['period']['end'], file['end']))
    change = _change(item, frame, period, value=lambda part: _rate_value(part, 'return_rate'))
    if change is None or change['before'] is None or change['after'] is None:
        return None
    back, sold = _rate(frame, period)
    answer = [{'metric': 'return_rate', 'value': change['after']}, {'metric': 'units', 'value': sold}]
    return Selection.model_validate({
        'kind': 'comparison', 'state': 'ok', 'period': period, 'file': _span(file['start'], file['end']),
        'answer': answer, 'comparison': change, 'note': _missing_note(item, v2_result, period),
        'chart': _chart('comparison', 'ok', item, frame, answer[:1], change),
        'table': _return_table(frame, period) if back else None, 'returned': _returned(frame, period),
        'scope': _scope(item), 'buttons': [{'action': 'monthly_rate'}]})


def select(item, v2_result, frame, *, by_return_day=False):
    """Bir sonucun yuvaları (Selection) ya da kapsam dışıysa None. frame: load_frame'in döndürdüğü tablo.
    by_return_day: iade sorusunda frame'in iade satırları iadenin geldiği güne yazıldı (returns.frame_by_return_day)."""
    if v2_result is None or v2_result['coverage'] is None or v2_result['state'] == 'unsupported':
        return None
    request, state = item['request'], v2_result['state']
    kind = _kind(request)
    if (item['metric'] == 'returns' and kind == 'total' and state == 'ok'
            and frame is not None and {'date', 'quantity', 'sales', 'product'} <= set(frame.columns)):
        return _select_returns(item, v2_result, frame, by_return_day)
    if item['metric'] == 'returns' and kind == 'comparison' and frame is not None:
        return _select_returns_change(item, v2_result, frame, state, v2_result['coverage']['file'], by_return_day)
    if item['metric'] == 'returns' and kind == 'trend' and not request.get('breakdown') and frame is not None:
        return _select_returns_trend(item, v2_result, frame, state, v2_result['coverage']['file'])
    if kind is None or not _supported(request, frame):
        return None
    if request.get('filters') and not _filtered_ok(kind, item, frame, state):
        return None
    file = v2_result['coverage']['file']
    empty_side = False
    if _is_rate_changes(request):
        return _select_rate_changes(item, v2_result, frame, state, file)
    if _is_changes(request):
        return _select_changes(item, v2_result, frame, state, file)
    if item['metric'] == 'return_rate' and kind == 'comparison':
        return _select_return_rate_change(item, v2_result, frame, state, file)
    if _is_profit_changes(request):
        return _select_profit_changes(item, v2_result, frame, state, file)
    if item['metric'] == 'returns' and kind == 'ranking':
        return _select_returns_ranking(item, v2_result, frame, state, file, by_return_day)
    if kind == 'breakdown':
        return _select_breakdown(item, v2_result, frame, state, file)
    if _is_rate_series(request, frame):
        return _select_rate_series(item, v2_result, frame, state, file)
    if item['metric'] in RATIO_METRICS:
        return _select_ratio(item, v2_result, frame, state, file)
    if state in ('outside_file', 'no_records'):
        period = v2_result['coverage']['requested']
        figures, comparison = [], None
        hidden = []
        gaps = _file_gaps(frame, file)  # kartın ay şeridi dosyanın boş aylarını da gösterir (18 Aralık)
        note = {'type': 'missing_months', 'months': gaps, 'outside_file': []} if gaps else None
    else:
        period = _span(max(item['period']['start'], file['start']), min(item['period']['end'], file['end']))
        if kind == 'trend':
            full = _full_months(period['start'], period['end'])
            if not full:
                return None
            period = _span(f'{full[0]}-01', _month_end(full[-1]).isoformat())
        figures = _answer(kind, item, frame, period)
        empty_side = not figures and state == 'ok' and kind == 'ranking'
        if empty_side:
            figures = _no_side(item, frame, period) or []  # "zarar eden kategori yok"
        if not figures:  # boş sıralama: eski yol nedenini söyler
            return None
        if kind == 'trend' and item.get('filters'):  # süzgeçte satışı olmayan ay 0'dır; yalnız dosyada kaydı yoksa boş
            gaps = set(v2_result['coverage']['months_without_records'])
            figures = [{**f, 'value': 0} if f['value'] is None and f['label'] not in gaps else f for f in figures]
        comparison = None if state == 'insufficient_data' else _comparison(kind, item, frame, period, figures, file)
        if kind == 'comparison' and state == 'ok' and comparison is None:
            return None  # şimdiki dönem kıyas döneminden uzun: adil bir kıyas kurulamıyor, eski yol uyarır
        note, hidden = _notes(kind, state, item, v2_result, frame, period, figures, comparison)
    return Selection.model_validate({
        'kind': kind, 'state': state, 'period': period, 'file': _span(file['start'], file['end']),
        'answer': figures, 'comparison': comparison, 'note': note, 'hidden_notes': hidden,
        'chart': None if state in ('outside_file', 'no_records') else _chart(kind, state, item, frame, figures,
                                                                            comparison),
        **({'table': _product_table(frame, period), 'returned': _returned(frame, period),
            'standing': _standing(item, frame, period, file)}
           if state == 'ok' and _is_new_total(kind, item) else {}),
        **({'table': _rank_table(_ranked(item, frame, period), item['metric']),
            'other_leader': _other_leader(item, frame, period, figures[0]['label'])}
           if state == 'ok' and _is_new_ranking(kind, item, frame) else {}),
        **({'table': _profit_table(frame, period)}
           if state == 'ok' and _is_new_profit(kind, item, frame) else {}),
        **({'table': _profit_rank_table(frame, period, figures, item['request']['group_by'],
                                        keep=empty_side)}
           if state == 'ok' and _is_profit_ranking(kind, item, frame) else {}),
        **({'table': _return_table(frame, period), 'returned': _returned(frame, period)}
           if state == 'ok' and kind == 'ratio' else {}),
        **({'table': _filled(_month_table(frame, period, item['metric']), item, v2_result),
            'unfinished_month': _unfinished_month(item, period, file)}
           if state == 'ok' and _is_new_trend(kind, item, frame) else {}),
        **({'returned': _returned(frame, period)} if state == 'insufficient_data' and item['metric'] == 'sales' else {}),
        **({'table': _change_table(frame, comparison), **_both_returned(frame, comparison)}
           if state == 'ok' and _is_new_comparison(kind, item) else {}),
        **({'table': _profit_change_table(frame, comparison)}
           if state == 'ok' and kind == 'comparison' and item['metric'] == 'profit' else {}),
        **({'unfinished_month': _unfinished_month(item, period, file)}
           if state == 'ok' and kind == 'trend' and item['metric'] == 'profit' else {}),
        'scope': _scope(item),
        'buttons': _buttons(kind, state, item, v2_result, note, hidden, figures, frame),
    })
