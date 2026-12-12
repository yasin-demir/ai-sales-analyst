"""Cevap paketi: her soru türü için rakamın etrafındaki bağlam ("akıllı cevap" ilkeleri, eval/judge.py).

Kullanıcıyla 11 Aralık 2026'da kabul edilen 5 ilke:
  soru      asıl soruyu cevapla (ne satıldı, kim önde)
  anlam     rakama ölçüt ver (önceki eşdeğer dönem, tam aylar içindeki sırası, ortalama)
  one_cikan sorulmamış ama önemli olan (toplamı taşıyan, değişimi yaratan, zarar eden)
  guncel    o dönemden bu yana ne oldu
  sonraki   bu araçla cevaplanabilen somut bir sonraki soru

Türler: dönem toplamı, iki dönem karşılaştırması, sıralama, gruplu karşılaştırma, aylık trend, kırılımlı trend.
Tek gün soruları day_package.py'de.

İlke (P3a ile aynı): bütün rakamları Python hesaplar ve metne yazar; özet modeli seçer, sayı bekçisi metne bakar.
Değişim yüzdeleri tam sayı (%25), oranlar tek ondalık (%14,8), oran farkı puan. "Kat" yazılmaz.
Paket yalnızca güvenilir hesaplanabildiğinde üretilir: tek para birimi, özel sipariş biçimi yok, iade satırları
eksi değerli (toplamlar net) veya iade kuralı yok. Bir satır hesaplanamazsa yazılmaz.
"""
from calendar import monthrange
from datetime import date, timedelta

import pandas as pd

from .day_package import day_package
from .importing import order_options, prepare, read_input
from .package_line import line
from .query_trend import MONTH_NAMES
from .returns import _validate_rule
from .sales_assistant import _amount

HEADING = 'Analiz:'
ADDITIVE = ('sales', 'units', 'profit')           # gruplara bölünüp toplanabilen ölçüler
RATIOS = ('margin', 'avg_order_value', 'return_rate')
PERCENT = ('margin', 'return_rate')
MONEY = ('sales', 'profit', 'avg_order_value')
LABEL = {'sales': 'satış', 'units': 'satılan adet', 'profit': 'kâr', 'orders': 'sipariş sayısı',
         'margin': 'kâr marjı', 'avg_order_value': 'ortalama sipariş tutarı', 'return_rate': 'iade oranı'}
# Öneri cümlelerinde belirtme hali: "Kasım ve Ekim satışını ürün bazında karşılaştır".
ACCUSATIVE = {'sales': 'satışını', 'units': 'satılan adedi', 'profit': 'kârı', 'orders': 'sipariş sayısını'}
LOSS_METRICS = ('sales', 'profit', 'margin')  # zarar satırı bu sorularda anlamlı; diğerlerinde kalabalık
GROUP_FIELDS = {'product': ('product', 'product_id'), 'category': ('category',), 'region': ('region',)}
GROUP_WORD = {'product': 'ürün', 'category': 'kategori', 'region': 'bölge'}
DRIVER_SHARE = 30.0     # tek grubun toplamdaki payı en az bu kadarsa öne çıkar
OPPOSITE_SHARE = 20.0   # ters yönde giden grup, toplam değişimin en az bu büyüklüğünde olmalı
NEAR = 10.0             # bundan küçük fark "yakın" sayılır
SUGGEST_CHANGE = 15.0   # önceki döneme göre bu kadar değiştiyse öneri "ürün bazında karşılaştır" olur
MIN_MONTHS = 4          # tam aylar içinde sıra için en az bu kadar tam ay
SHOWN_LOSSES = 3        # zarar satırında adıyla sayılan en fazla ürün


# --- Biçim -------------------------------------------------------------------------------------------------------

def _count(value):
    return f'{value:,.0f}'.replace(',', '.')


def _one_decimal(value):
    return f'{value:.1f}'.replace('.', ',')


def fmt(metric, value, unit, *, average=False):
    """Değeri cevapta yazıldığı biçimde: 80.070 TL, 105 sipariş, %14,8, 762,57 TL. average: günlük ortalama."""
    if metric in PERCENT:
        return f'{"-" if value < 0 else ""}%{_one_decimal(abs(value))}'
    if metric in ('orders', 'units'):
        word = 'sipariş' if metric == 'orders' else 'adet'
        return f'{_one_decimal(value).removesuffix(",0") if average else _count(value)} {word}'
    if metric == 'avg_order_value':
        return _amount(round(value, 2), unit)
    return _amount(round(value), unit)


def signed(metric, value, unit):
    sign = '+' if value > 0 else '-' if value < 0 else ''
    if metric in PERCENT:  # oran farkı yüzde değil puan
        return f'{sign}{_one_decimal(abs(value))} puan'
    return sign + fmt(metric, abs(value), unit)


def change(metric, now, before):
    """'%25 artış', '%8 düşüş', '+1,4 puan'. Önceki değer sıfırsa None."""
    if now is None or before is None:
        return None
    if metric in PERCENT:
        diff = now - before
        return f'{"+" if diff >= 0 else "-"}{_one_decimal(abs(diff))} puan'
    if before == 0:
        return None
    percent = round(100 * (now - before) / abs(before))
    return 'değişim yok' if percent == 0 else f'%{abs(percent)} {"artış" if percent > 0 else "düşüş"}'


def percent_change(now, before):
    return None if not before else 100 * (now - before) / abs(before)


def month_name(day):
    return f'{MONTH_NAMES[day.month - 1]} {day.year}'


def span(start, end):
    """'Kasım 2026', '1–8 Aralık', '3 Ekim – 2 Kasım'."""
    if start.day == 1 and end == _month_end(end) and (start.year, start.month) == (end.year, end.month):
        return month_name(start)
    if start == end:
        return f'{start.day} {MONTH_NAMES[start.month - 1]}'
    if (start.year, start.month) == (end.year, end.month):
        return f'{start.day}–{end.day} {MONTH_NAMES[end.month - 1]}'
    return f'{start.day} {MONTH_NAMES[start.month - 1]} – {end.day} {MONTH_NAMES[end.month - 1]}'


def suggest(text):
    return f'Şunu da sorabilirsin: “{text}”'


# --- Dönemler -----------------------------------------------------------------------------------------------------

def _month_end(day):
    return day.replace(day=monthrange(day.year, day.month)[1])


def _add_months(day, months):
    index = day.year * 12 + day.month - 1 + months
    return date(index // 12, index % 12 + 1, 1)


def previous_span(start, end):
    """Önceki eşdeğer dönem: tam ay(lar) → önceki ay(lar); ayın 1'inden başlayan kısmi dönem → önceki ayın aynı
    günleri; diğerleri → hemen önceki aynı uzunlukta dönem."""
    if start.day == 1 and end == _month_end(end):
        months = (end.year - start.year) * 12 + end.month - start.month + 1
        return _add_months(start, -months), start - timedelta(days=1)
    if start.day == 1 and (start.year, start.month) == (end.year, end.month):
        first = _add_months(start, -1)
        return first, min(first + timedelta(days=end.day - 1), _month_end(first))
    length = (end - start).days + 1
    return start - timedelta(days=length), start - timedelta(days=1)


def same_days(start, end, previous_start):
    """'1-8 Aralık ile 1-30 Kasım' karşılaştırmasında önceki dönemin aynı günleri (1-8 Kasım)."""
    return previous_start, min(previous_start + (end - start), _month_end(previous_start))


# --- Veri ----------------------------------------------------------------------------------------------------------

class Data:
    """Dosyanın hazırlanmış satırları ve paket hesapları için kısa yollar."""

    def __init__(self, frame, unit, first, last):
        # first/last dosyanın tamamından gelir: filtreli soruda (yalnızca Çaydanlık) "bu ay" yine dosyanın son
        # gününe kadardır, ürünün son satıldığı güne kadar değil.
        self.frame, self.unit, self.first, self.last = frame, unit, first, last
        self.days = frame.date.dt.normalize()

    def between(self, start, end):
        return self.frame.loc[(self.days >= pd.Timestamp(start)) & (self.days <= pd.Timestamp(end))]

    def has(self, metric):
        needed = {'sales': {'sales'}, 'units': {'quantity'}, 'profit': {'profit'}, 'orders': {'order_id'},
                  'margin': {'sales', 'profit'}, 'avg_order_value': {'sales', 'order_id'},
                  'return_rate': {'quantity'} if 'quantity' in self.frame else {'sales'}}[metric]
        return needed <= set(self.frame.columns)


def load(path, config, reference_date, returns_rule=None, file_period=None):
    """Data veya None (paket güvenilir hesaplanamaz). file_period: dosyanın tamamının ilk/son günü."""
    if any(order_options(config).values()):
        return None
    if returns_rule is not None and _validate_rule(returns_rule)['method'] not in ('negative_quantity',
                                                                                  'negative_sales'):
        return None
    raw = read_input(path, config)
    quality = prepare(raw, config, require_sales=False)
    if quality['status'] != 'ready':
        return None
    frame = quality['frame']
    if 'date' not in frame or frame.empty or ('currency' in frame and frame.currency.nunique() > 1):
        return None
    unit = 'TL' if (config.currency or 'TRY') == 'TRY' else config.currency
    first = date.fromisoformat(file_period['start']) if file_period else frame.date.min().date()
    last = date.fromisoformat(file_period['end']) if file_period else frame.date.max().date()
    return Data(frame, unit, first, min(reference_date, last))


def covered(data, start, end):
    """Dönem dosyanın içinde mi ve dokunduğu her ayda kayıt var mı? Kaydı olmayan ay (ör. Ağustos) varsa
    kıyas sahte bir artış/düşüş gösterir: 'son 3 ay' ile Haziran-Ağustos kıyası 11 Aralık'ta %49 artış dedi."""
    if start < data.first or end > data.last:
        return False
    cursor = date(start.year, start.month, 1)
    while cursor <= end:
        if data.between(max(start, cursor), min(end, _month_end(cursor))).empty:
            return False
        cursor = _add_months(cursor, 1)
    return True


def measure(frame, metric):
    """Bir satır kümesinin değeri; hesaplanamazsa None."""
    if frame.empty:
        return None
    if metric == 'sales':
        return float(frame.sales.sum())
    if metric == 'units':
        return float(frame.quantity.sum())
    if metric == 'profit':
        return float(frame.profit.sum())
    if metric == 'orders':
        return float(frame.order_id.nunique())
    if metric == 'margin':
        sales = frame.sales.sum()
        return None if sales == 0 else float(100 * frame.profit.sum() / sales)
    if metric == 'avg_order_value':
        orders = frame.order_id.nunique()
        return None if orders == 0 else float(frame.sales.sum() / orders)
    basis = frame.quantity if 'quantity' in frame else frame.sales  # return_rate: eksi satırlar iade
    sold = basis[basis > 0].sum()
    return None if sold == 0 else float(100 * -basis[basis < 0].sum() / sold)


def daily_average(frame, metric):
    """Kayıtlı gün başına ortalama (toplanabilir ölçüler ve sipariş); oranlarda dönemin oranı."""
    if metric in RATIOS:
        return measure(frame, metric)
    days = frame.date.dt.normalize().nunique()
    value = measure(frame, metric)
    return None if not days or value is None else value / days


def group_key(frame, group_by):
    return next((name for name in GROUP_FIELDS[group_by] if name in frame), None)


def by_group(frame, metric, key):
    """Grup → değer (None olanlar atılır)."""
    values = {name: measure(part, metric) for name, part in frame.groupby(key)}
    return {name: value for name, value in values.items() if value is not None}


# --- Ortak satırlar -----------------------------------------------------------------------------------------------

def compare_line(data, metric, start, end):
    """'Ekim 2026 ile kıyasla %31 artış (o dönem 61.030 TL).' Önceki dönemde kayıt yoksa None."""
    previous = previous_span(start, end)
    if not covered(data, *previous):
        return None, None
    before = measure(data.between(*previous), metric)
    now = measure(data.between(start, end), metric)
    text = change(metric, now, before)
    if text is None:
        return None, None
    return (f'{span(*previous)} ile kıyasla {text} (o dönem {fmt(metric, before, data.unit)}).',
            percent_change(now, before) if metric not in PERCENT else now - before)


def full_months(data, start=None, end=None):
    """Dosyada tamamen kapsanan ve kaydı olan aylar (ilk ay, ayın 1'inden başlamıyorsa dahil değil)."""
    first, last = data.first, data.last
    months, cursor = [], date(first.year, first.month, 1)
    while cursor <= last:
        month_end = _month_end(cursor)
        inside = (start is None or cursor >= start) and (end is None or month_end <= end)
        if cursor >= first.replace(day=1) and (cursor >= first or first.day == 1) and month_end <= last and inside:
            if not data.between(cursor, month_end).empty:
                months.append(cursor)
        cursor = _add_months(cursor, 1)
    return months


def month_rank_line(data, metric, start, end):
    """Tek tam ay sorulduysa: 'Dosyadaki 6 tam ay içinde en yüksek 2. ay.'"""
    if not (start.day == 1 and end == _month_end(start)):
        return None
    months = full_months(data)
    if len(months) < MIN_MONTHS or start not in months:
        return None
    values = {month: measure(data.between(month, _month_end(month)), metric) for month in months}
    values = {month: value for month, value in values.items() if value is not None}
    if start not in values:
        return None
    higher = sum(value > values[start] for value in values.values())
    place = lambda n: 'ay' if n == 1 else f'{n}. ay'  # noqa: E731
    if higher < 2:
        return f'Dosyadaki {len(values)} tam ay içinde en yüksek {place(higher + 1)}.'
    lower = sum(value < values[start] for value in values.values())
    if lower < 2:
        return f'Dosyadaki {len(values)} tam ay içinde en düşük {place(lower + 1)}.'
    return None


def driver_line(frame, metric, key, group_by, unit):
    """Toplamı tek grup taşıyorsa: 'En büyük pay Nevresim Takımı: toplamın %24 kadarı (19.500 TL).'"""
    if metric not in ADDITIVE or key is None:
        return None
    values = by_group(frame, metric, key)
    total = sum(values.values())
    if len(values) < 2 or total <= 0:
        return None
    name = max(values, key=values.get)
    share = round(100 * values[name] / total)
    if share < DRIVER_SHARE:
        return None
    return f'En büyük pay {name} {GROUP_WORD[group_by]}: toplamın %{share} kadarı ({fmt(metric, values[name], unit)}).'


def loss_line(frame, key, unit, *, only=None):
    """Zarar eden ürünler, her biri tutarıyla. only: yalnızca bu adlara bak (sıralamada listedekiler).

    "2 ürün zararda" deyip yalnızca birini saymak okuyana "ikincisi hangisi?" sorusunu bırakır: en fazla
    SHOWN_LOSSES ürün adıyla yazılır, kalanı sayıyla."""
    if 'profit' not in frame or key is None:
        return None, None
    profits = by_group(frame, 'profit', key)
    losses = {name: value for name, value in profits.items() if value < 0 and (only is None or name in only)}
    if not losses:
        return None, None
    ordered = sorted(losses, key=losses.get)
    worst = ordered[0]
    if len(losses) == 1:
        return f'⚠ {worst} bu dönemde {_amount(round(-losses[worst]), unit)} zarar ettirdi.', worst
    listed = ', '.join(f'{name} ({_amount(round(-losses[name]), unit)})' for name in ordered[:SHOWN_LOSSES])
    rest = len(ordered) - SHOWN_LOSSES
    return f'⚠ {len(losses)} ürün zararda: {listed}' + (f' ve {rest} ürün daha.' if rest > 0 else '.'), worst


def change_driver_line(data, metric, now_span, before_span, key, group_by):
    """'Değişimin en büyük kaynağı Nevresim Takımı (+15.600 TL); ters yönde en çok Avize (-6.600 TL).'"""
    if metric not in ADDITIVE or key is None:
        return None
    now = by_group(data.between(*now_span), metric, key)
    before = by_group(data.between(*before_span), metric, key)
    diffs = {name: now.get(name, 0.0) - before.get(name, 0.0) for name in set(now) | set(before)}
    total = sum(diffs.values())
    if len(diffs) < 2 or total == 0:  # tek ürüne süzülmüş soruda "kaynağı o ürün" bilgi değil
        return None
    main = max(diffs, key=lambda name: diffs[name] * (1 if total > 0 else -1))
    if diffs[main] * total <= 0:
        return None
    text = f'Değişimin en büyük kaynağı {main} ({signed(metric, diffs[main], data.unit)})'
    opposite = min(diffs, key=lambda name: diffs[name] * (1 if total > 0 else -1))
    if diffs[opposite] * total < 0 and abs(diffs[opposite]) >= OPPOSITE_SHARE / 100 * abs(total):
        text += f'; ters yönde en çok {opposite} ({signed(metric, diffs[opposite], data.unit)})'
    return text + '.'


def since_line(data, metric, start, end, word='dönemden'):
    """O dönemden bugüne: kayıtlı gün ortalaması (oranlarda oranın kendisi) dönemle kıyaslanır.

    Dönemin değeri de yazılır: "dönem ortalamasına yakın" tek başına okuyana "yakın, ama kaç?" sorusunu bırakır;
    özet modeli rakamı hesaplayamaz (sayı bekçisi), o yüzden pakette olmalı."""
    if end >= data.last:
        return None, None
    after = data.between(end + timedelta(days=1), data.last)
    if after.date.dt.normalize().nunique() < 2:
        return None, None
    now, then = daily_average(after, metric), daily_average(data.between(start, end), metric)
    if now is None or then is None:
        return None, None
    what = LABEL[metric] if metric in RATIOS else 'kayıtlı gün ortalaması'
    head = f'O {word} bu yana ({span(end + timedelta(days=1), data.last)}) {what} {fmt(metric, now, data.unit, average=True)}'
    if metric in PERCENT:
        diff = now - then
        tail = 'buna yakın' if abs(diff) < 1 else f'bundan {_one_decimal(abs(diff))} puan ' \
                                                   f'{"yüksek" if diff > 0 else "düşük"}'
        return f'{head}; dönemde {fmt(metric, then, data.unit)}, {tail}.', diff
    percent = percent_change(now, then)
    if percent is None:
        return None, None
    tail = ('buna yakın' if abs(percent) < NEAR else
            f'bundan %{abs(round(percent))} {"yüksek" if percent > 0 else "düşük"}')
    return f'{head}; dönem ortalaması {fmt(metric, then, data.unit, average=True)}, {tail}.', percent


def leaders_line(frame, metric, key, unit, count=3):
    """'En çok satanlar: Nevresim Takımı (19.500 TL), Masa Lambası (12.600 TL), Çaydanlık (10.800 TL).'"""
    if key is None:
        return None, None
    basis = 'sales' if metric in ('orders', 'avg_order_value') else metric
    if basis in RATIOS:
        values = by_group(frame, basis, key)
        weight = by_group(frame, 'sales', key) if 'sales' in frame else {}
        total = sum(weight.values()) or 1
        values = {k: v for k, v in values.items() if weight.get(k, 0) >= 0.05 * total}  # az satışlı uç değerler
        if len(values) < 2:
            return None, None
        worst_first = basis == 'margin'
        ordered = sorted(values, key=values.get, reverse=not worst_first)[:count]
        title = 'En düşük marj' if worst_first else 'En yüksek iade oranı'
        return title + ': ' + ', '.join(f'{name} ({fmt(basis, values[name], unit)})' for name in ordered) + '.', \
            ordered[0]
    values = {name: value for name, value in by_group(frame, basis, key).items() if value > 0}
    if len(values) < 2:
        return None, None
    ordered = sorted(values, key=values.get, reverse=True)[:count]
    title = {'sales': 'En çok satanlar', 'units': 'En çok satılanlar (adet)', 'profit': 'En çok kâr getirenler'}[basis]
    return title + ': ' + ', '.join(f'{name} ({fmt(basis, values[name], unit)})' for name in ordered) + '.', \
        ordered[0]


# --- Türler -------------------------------------------------------------------------------------------------------

def _dates(period):
    return date.fromisoformat(period['start']), date.fromisoformat(period['end'])


def total_package(data, item):
    metric = item['metric']
    start, end = _dates(item['period'])
    frame = data.between(start, end)
    key = group_key(frame, 'product')
    lines = []
    leaders, top = leaders_line(frame, metric, key, data.unit) if metric != 'avg_order_value' else (None, None)
    if leaders:
        lines.append(line(leaders, 'list'))
    compared, moved = compare_line(data, metric, start, end)
    if compared:
        lines.append(line(compared, 'context'))
    rank = month_rank_line(data, metric, start, end)
    if rank:
        lines.append(line(rank, 'context'))
    driver = driver_line(frame, metric, key, 'product', data.unit)
    if driver and not (leaders and metric in ADDITIVE):  # lider listesi payı zaten gösteriyor
        lines.append(line(driver, 'highlight'))
    loss, loser = loss_line(frame, key, data.unit) if metric in LOSS_METRICS else (None, None)
    if loss:
        lines.append(line(loss, 'warning'))
    since, moved_since = since_line(data, metric, start, end)
    if since:
        flat = abs(moved_since) < (1 if metric in PERCENT else NEAR)
        lines.append(line(since, 'since_flat' if flat else 'since'))
    previous = previous_span(start, end)
    if loser:
        lines.append(line(suggest(f'{loser} ürününün aylık kârı nasıl gidiyor?'), 'suggest'))
    elif moved is not None and metric in ADDITIVE and abs(moved) >= SUGGEST_CHANGE:
        lines.append(line(suggest(f'{span(start, end)} ve {span(*previous)} {ACCUSATIVE[metric]} ürün bazında '
                                  f'karşılaştır'), 'suggest'))
    elif top:
        lines.append(line(suggest(f'{top} için aylık {LABEL[metric if metric in ADDITIVE else "sales"]} trendi'),
                          'suggest'))
    return lines


def compare_package(data, item):
    metric = item['metric']
    start, end = _dates(item['period'])
    before_start, before_end = _dates(item['compare_to'])
    lines = []
    if (end - start) != (before_end - before_start) and start.day == 1 and before_start.day == 1 \
            and end != _month_end(end):
        equal = same_days(start, end, before_start)
        now, before = measure(data.between(start, end), metric), measure(data.between(*equal), metric)
        text = change(metric, now, before)
        if text:
            lines.append(f'Eşit gün kıyası: {span(start, end)} {fmt(metric, now, data.unit)}, {span(*equal)} '
                         f'{fmt(metric, before, data.unit)} ({text}).')
            before_start, before_end = equal
    key = group_key(data.frame, 'product')
    driver = change_driver_line(data, metric, (start, end), (before_start, before_end), key, 'product')
    if driver:
        lines.append(driver)
    rank = month_rank_line(data, metric, start, end)
    if rank:
        lines.append(rank)
    since, _ = since_line(data, metric, start, end)
    if since:
        lines.append(since)
    if lines:
        lines.append(suggest(f'{span(start, end)} ve {span(before_start, before_end)} '
                             f'{ACCUSATIVE.get(metric, "satışını")} ürün bazında karşılaştır'))
    return lines


def ranking_package(data, item):
    metric, group_by = item['metric'], item['group_by']
    start, end = _dates(item['period'])
    rankings = (item['answer'].get('rankings') or [{}])
    rows = rankings[0].get('rows') or []
    if not rows:
        return []
    frame = data.between(start, end)
    key = group_key(frame, group_by)
    if key is None:
        return []
    shown = [row['label'] for row in rows]
    lines = []
    if item['period'].get('rule') != 'whole_file':
        previous = previous_span(start, end)
        before = by_group(data.between(*previous), metric, key)
        if before and covered(data, *previous):
            reverse = rankings[0].get('order', 'desc') == 'desc'
            order = sorted(before, key=before.get, reverse=reverse)
            moves = []
            for place, name in enumerate(shown[:3], 1):
                old = order.index(name) + 1 if name in order else None
                if old is None:
                    moves.append(f'{name} yeni')
                elif old == place:
                    moves.append(f'{name} yerini korudu ({place}.)')
                else:
                    moves.append(f'{name} {old}. sıradan {place}. sıraya {"yükseldi" if old > place else "indi"}')
            lines.append(f'{span(*previous)} sıralamasına göre: ' + '; '.join(moves) + '.')
    loser = None
    if metric != 'profit' and group_by == 'product':
        loss, loser = loss_line(frame, key, data.unit, only=set(shown))
        if loss:
            lines.append(loss)
    if item['period'].get('rule') != 'whole_file' and end < data.last:
        after = data.between(end + timedelta(days=1), data.last)
        later = by_group(after, metric, key) if after.date.dt.normalize().nunique() >= 2 else {}
        if later:
            leader = max(later, key=later.get) if rankings[0].get('order', 'desc') == 'desc' else \
                min(later, key=later.get)
            first = shown[0]
            lines.append(f'O dönemden bu yana ({span(end + timedelta(days=1), data.last)}) ilk sırada '
                         + (f'yine {first} var.' if leader == first else f'{leader} var ({first} değil).'))
    if not lines:
        return []
    subject = LABEL[metric] if metric in ADDITIVE else 'satış'
    if loser:
        lines.append(suggest(f'{loser} ürününün aylık kârı nasıl gidiyor?'))
    elif group_by == 'product':
        lines.append(suggest(f'{shown[0]} için aylık {subject} trendi'))
    else:
        lines.append(suggest(f'{shown[0]} bölgesinde en çok satan ürünler' if group_by == 'region'
                             else f'{shown[0]} kategorisinin aylık {subject} trendi'))
    return lines


def grouped_compare_package(data, item):
    metric, group_by = item['metric'], item['group_by']
    start, end = _dates(item['period'])
    before_start, before_end = _dates(item['compare_to'])
    key = group_key(data.frame, group_by)
    if key is None:
        return []
    lines = []
    unequal = (end - start) != (before_end - before_start) and start.day == 1 and before_start.day == 1 \
        and end != _month_end(end)
    if unequal:
        equal = same_days(start, end, before_start)
        now, before = measure(data.between(start, end), metric), measure(data.between(*equal), metric)
        text = change(metric, now, before)
        if text:
            lines.append(f'Eşit gün kıyası (toplam): {span(start, end)} {fmt(metric, now, data.unit)}, '
                         f'{span(*equal)} {fmt(metric, before, data.unit)} ({text}).')
            before_start, before_end = equal
    now = by_group(data.between(start, end), metric, key)
    before = by_group(data.between(before_start, before_end), metric, key)
    names = set(now) | set(before)
    zero = None if metric in RATIOS else 0.0
    diffs = {name: (now.get(name, zero), before.get(name, zero)) for name in names}
    diffs = {name: a - b for name, (a, b) in diffs.items() if a is not None and b is not None}
    if diffs:
        up = sum(value > 0 for value in diffs.values())
        down = sum(value < 0 for value in diffs.values())
        same = len(diffs) - up - down
        basis = f' ({span(*(start, end))} ile {span(before_start, before_end)} aynı günler)' if unequal else ''
        lines.append(f'Artan {GROUP_WORD[group_by]}: {up}, düşen: {down}' + (f', değişmeyen: {same}' if same else '')
                     + basis + '.')
        faller = min(diffs, key=diffs.get)
        riser = max(diffs, key=diffs.get)
        if unequal:
            lines.append(f'Aynı günlerde en çok artan {riser} ({signed(metric, diffs[riser], data.unit)}), '
                         f'en çok düşen {faller} ({signed(metric, diffs[faller], data.unit)}).')
    since, _ = since_line(data, metric, start, end)
    if since:
        lines.append(since)
    if diffs:
        lines.append(suggest(group_suggestion(min(diffs, key=diffs.get), group_by, metric)))
    return lines if len(lines) > 1 else []


def _month_values(data, metric, months, frame=None):
    values = {}
    for month in months:
        part = data.between(month, _month_end(month)) if frame is None else \
            frame.loc[(frame.date.dt.normalize() >= pd.Timestamp(month))
                      & (frame.date.dt.normalize() <= pd.Timestamp(_month_end(month)))]
        value = measure(part, metric)
        if value is not None:
            values[month] = value
    return values


def trend_package(data, item):
    metric = item['metric']
    start, end = _dates(item['period'])
    months = [month for month in full_months(data, start, end)]
    values = _month_values(data, metric, months)
    if len(values) < 3:
        return []
    ordered = sorted(values)
    lines = []
    last3 = ordered[-3:]
    steps = [values[b] - values[a] for a, b in zip(last3, last3[1:])]
    direction = ('her ay arttı' if all(s > 0 for s in steps) else 'her ay düştü' if all(s < 0 for s in steps)
                 else 'iniş çıkışlı')
    lines.append(f'Son 3 tam ayda ({", ".join(MONTH_NAMES[m.month - 1] for m in last3)}) {LABEL[metric]} {direction}.')
    average = sum(values.values()) / len(values)
    last = ordered[-1]
    lines.append(f'Tam ayların ortalaması {fmt(metric, average, data.unit, average=True)}; son tam ay '
                 f'{month_name(last)} ({fmt(metric, values[last], data.unit)}) ortalamaya göre '
                 f'{change(metric, values[last], average) or "aynı"}.')
    pairs = [(a, b) for a, b in zip(ordered, ordered[1:]) if _add_months(a, 1) == b]
    key = group_key(data.frame, 'product')
    if pairs and metric in ADDITIVE:
        a, b = max(pairs, key=lambda pair: abs(values[pair[1]] - values[pair[0]]))
        moved = change(metric, values[b], values[a])
        driver = change_driver_line(data, metric, (b, _month_end(b)), (a, _month_end(a)), key, 'product')
        if moved:
            lines.append(f'En büyük aylık değişim {month_name(b)}: {moved}.'
                         + (f' {driver}' if driver else ''))
    current = date(data.last.year, data.last.month, 1)
    if data.last != _month_end(data.last) and current <= end + timedelta(days=31) and last == _add_months(current, -1):
        now = daily_average(data.between(current, data.last), metric)
        then = daily_average(data.between(last, _month_end(last)), metric)
        if now is not None and then is not None:
            what = LABEL[metric] if metric in RATIOS else 'kayıtlı gün ortalaması'
            if metric in PERCENT:
                tail = f'{month_name(last)} ayına göre {change(metric, now, then)}'
            else:
                percent = percent_change(now, then)
                tail = (f'{month_name(last)} ortalamasına yakın' if percent is None or abs(percent) < NEAR else
                        f'{month_name(last)} ortalamasından %{abs(round(percent))} '
                        f'{"yüksek" if percent > 0 else "düşük"}')
            lines.append(f'Bu ay ({span(current, data.last)}) {what} {fmt(metric, now, data.unit, average=True)}; '
                         f'{tail}.')
    products = data.frame['product'].nunique() if 'product' in data.frame else 0
    if products == 1:  # tek ürüne süzülmüş trend: ürün bazında karşılaştırma anlamsız
        name = data.frame['product'].iloc[0]
        lines.append(suggest(f'{name} için aylık {"satış" if metric == "profit" else "kâr"} trendi'))
    elif len(ordered) >= 2:
        lines.append(suggest(f'{month_name(last)} ve {month_name(_add_months(last, -1))} '
                             f'{ACCUSATIVE.get(metric, "satışını")} ürün bazında karşılaştır'))
    return lines


def breakdown_package(data, item):
    metric, group_by = item['metric'], item['breakdown']
    start, end = _dates(item['period'])
    months = sorted(_month_values(data, metric, full_months(data, start, end)))
    key = group_key(data.frame, group_by)
    if len(months) < 2 or key is None:
        return []
    first, last = months[0], months[-1]
    now = by_group(data.between(last, _month_end(last)), metric, key)
    then = by_group(data.between(first, _month_end(first)), metric, key)
    zero = None if metric in RATIOS else 0.0
    diffs = {name: (now.get(name, zero), then.get(name, zero)) for name in set(now) | set(then)}
    diffs = {name: a - b for name, (a, b) in diffs.items() if a is not None and b is not None}
    if not diffs:
        return []
    riser, faller = max(diffs, key=diffs.get), min(diffs, key=diffs.get)
    moves = ([f'en çok artan {riser} ({signed(metric, diffs[riser], data.unit)})'] if diffs[riser] > 0 else []) \
        + ([f'en çok düşen {faller} ({signed(metric, diffs[faller], data.unit)})'] if diffs[faller] < 0 else [])
    lines = [f'{month_name(first)} ile {month_name(last)} arasında ' + ', '.join(moves) + '.'] if moves else []
    leader_last = max(now, key=now.get) if now else None
    if leader_last:
        lines.append(f'Son tam ayda ({month_name(last)}) ilk sırada {leader_last} '
                     f'({fmt(metric, now[leader_last], data.unit)}).')
    current = date(data.last.year, data.last.month, 1)
    if data.last != _month_end(data.last) and current > last:
        later = by_group(data.between(current, data.last), metric, key)
        if later:
            leader = max(later, key=later.get)
            lines.append(f'Bu ay ({span(current, data.last)}) ilk sırada '
                         + (f'yine {leader} var.' if leader == leader_last else f'{leader} var.'))
    if diffs[faller] < 0:
        lines.append(suggest(group_suggestion(faller, group_by, metric)))
    return lines


def group_suggestion(name, group_by, metric):
    """Düşen ürün/kategori için aylık trend; düşen bölge için o bölgenin ürünleri."""
    subject = LABEL[metric] if metric in ADDITIVE else 'satış'
    if group_by == 'region':
        return f'{name} bölgesinde en çok satan ürünler'
    if group_by == 'category':
        return f'{name} kategorisinin aylık {subject} trendi'
    return f'{name} için aylık {subject} trendi'


def build_package(item, path, config, reference_date, *, returns_rule=None, file_period=None):
    """Soru türüne göre paket satırları ([] = paket yok)."""
    answer, period, metric = item.get('answer') or {}, item.get('period') or {}, item.get('metric')
    if answer.get('status') != 'ok' or metric not in LABEL:
        return []
    single_day = period.get('start') == period.get('end')
    if single_day and 'compare_to' not in item and not item.get('group_by'):
        return day_package(item, path, config, reference_date, returns_rule=returns_rule)
    data = load(path, config, reference_date, returns_rule, file_period)
    if data is None or not data.has(metric):
        return []
    if item.get('breakdown'):
        return breakdown_package(data, item)
    if item.get('group_by') == 'month':
        return [] if 'compare_to' in item else trend_package(data, item)
    if item.get('group_by'):
        return grouped_compare_package(data, item) if 'compare_to' in item else ranking_package(data, item)
    if 'compare_to' in item:
        return compare_package(data, item)
    return total_package(data, item)


def package_text(lines):
    """Şablon cevabın altına eklenecek bölüm."""
    return '\n'.join([HEADING] + [f'• {line}' for line in lines]) if lines else ''
