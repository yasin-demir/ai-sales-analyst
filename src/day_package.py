"""Tek gün cevap paketi: "7 gün önce ne sattım?" gibi tek günlük bir sorunun etrafındaki bağlam.

Kullanıcıyla 11 Aralık 2026'da kabul edilen "akıllı cevap" ilkelerine göre (eval/judge.py):
  soru      → o gün satılan ürünler ve sipariş sayısı ("ne sattım" yalnızca tutarla cevaplanmaz)
  anlam     → günün değeri, önceki 4 haftanın kayıtlı gün ortalamasıyla ve dosyadaki sırasıyla
  one_cikan → günün satışını taşıyan ürün; o gün zarar ettiren ürün
  guncel    → o günden bugüne günlük ortalama
  sonraki   → bu araçla cevaplanabilen, soruya özgü bir sonraki soru

Bütün rakamları Python hesaplar ve metne yazar; özet modeli bunlardan seçer, sayı bekçisi metne bakar. Yüzdeler
tam sayıdır (%106): model yuvarlarsa bekçi reddetmesin. "Kat" yazılmaz (bekçi yazıyla oranı reddeder).

Paket yalnızca güvenilir hesaplanabildiğinde üretilir: tek para birimi, özel sipariş biçimi yok, iade satırları
eksi değerli (toplam net) veya kural yok. Bir parça hesaplanamazsa o satır yazılmaz; hiçbiri yoksa paket boş.
"""
from datetime import date, timedelta

import pandas as pd

from .importing import order_options, prepare, read_input
from .package_line import line
from .query_trend import MONTH_NAMES
from .returns import _validate_rule
from .sales_assistant import _amount

WEEKDAYS = ('Pazartesi', 'Salı', 'Çarşamba', 'Perşembe', 'Cuma', 'Cumartesi', 'Pazar')
METRICS = {'sales', 'units', 'orders', 'profit'}
BASELINE_DAYS = 28          # "normal gün": önceki 4 hafta
MIN_BASELINE_DAYS = 7       # bundan az kayıtlı gün varsa ortalama söylenmez
DRIVER_SHARE = 40.0         # tek ürün günün satışının en az bu payıysa öne çıkar
SINCE_CHANGE = 20.0         # o günden beri ortalama, normal günden en az bu kadar farklıysa söylenir
SHOWN_PRODUCTS = 5


def _day_text(day):
    return f'{day.day} {MONTH_NAMES[day.month - 1]} {day.year} {WEEKDAYS[day.weekday()]}'


def _short(day):
    return f'{day.day} {MONTH_NAMES[day.month - 1]}'


def _count(value):
    return f'{value:,.0f}'.replace(',', '.')


def _daily(frame, metric):
    """Gün → değer (yalnızca kaydı olan günler)."""
    days = frame.date.dt.normalize()
    if metric == 'orders':
        return frame.groupby(days).order_id.nunique()
    column = {'sales': 'sales', 'units': 'quantity', 'profit': 'profit'}[metric]
    return frame.groupby(days)[column].sum()


def _value_text(metric, value, unit, *, average=False):
    """Ortalama sipariş/adet tek ondalıklı (3,3 sipariş): tam sayıya yuvarlamak yüzdeyle çelişir."""
    if metric in ('orders', 'units'):
        word = 'sipariş' if metric == 'orders' else 'adet'
        shown = f'{value:.1f}'.replace('.', ',').removesuffix(',0') if average else _count(value)
        return f'{shown} {word}'
    return _amount(round(value), unit)


def _usable(config, returns_rule):
    if any(order_options(config).values()):
        return False
    if returns_rule is None:
        return True
    rule = _validate_rule(returns_rule)
    return rule['method'] in ('negative_quantity', 'negative_sales')


def day_package(item, path, config, reference_date, *, returns_rule=None):
    """Tek günlük bir toplam sorusu için paket satırları ([] = paket yok)."""
    answer, period = item.get('answer') or {}, item.get('period') or {}
    if (answer.get('status') != 'ok' or period.get('start') != period.get('end') or 'compare_to' in item
            or item.get('group_by') or item.get('metric') not in METRICS or not _usable(config, returns_rule)):
        return []
    metric, day = item['metric'], date.fromisoformat(period['start'])
    raw = read_input(path, config)
    quality = prepare(raw, config, require_sales=False)
    if quality['status'] != 'ready':
        return []
    frame = quality['frame']
    if 'currency' in frame and frame.currency.nunique() > 1:
        return []
    needed = {'sales': 'sales', 'units': 'quantity', 'orders': 'order_id', 'profit': 'profit'}[metric]
    if needed not in frame or 'date' not in frame:
        return []
    unit = 'TL' if (config.currency or 'TRY') == 'TRY' else config.currency
    stamp = pd.Timestamp(day)
    today_rows = frame.loc[frame.date.dt.normalize() == stamp]
    if today_rows.empty:
        return []
    lines = []

    # soru: o gün ne satıldı
    product_key = 'product' if 'product' in frame else None
    parts = [_day_text(day) + ':']
    if 'order_id' in frame:
        parts.append(f'{_count(today_rows.order_id.nunique())} sipariş')
    if 'sales' in frame:
        parts.append(f'toplam {_amount(today_rows.sales.sum(), unit)} satış')
    lines.append(line(' '.join(parts[:1]) + ' ' + ', '.join(parts[1:]) + '.', 'day'))
    by_product = None
    if product_key and 'sales' in frame:
        by_product = today_rows.groupby(product_key).agg(
            sales=('sales', 'sum'), **({'units': ('quantity', 'sum')} if 'quantity' in frame else {}),
            **({'profit': ('profit', 'sum')} if 'profit' in frame else {})).sort_values('sales', ascending=False)
        listed = []
        for name, row in by_product.head(SHOWN_PRODUCTS).iterrows():
            amount = _amount(row.sales, unit)
            listed.append(f'{name} ({_count(row.units)} adet, {amount})' if 'units' in row else f'{name} ({amount})')
        rest = len(by_product) - len(listed)
        lines.append(line('Satılan ürünler: ' + ', '.join(listed) + (f' ve {rest} ürün daha.' if rest > 0 else '.'),
                          'list'))

    # anlam: önceki 4 haftanın kayıtlı gün ortalaması ve dosyadaki sırası
    daily = _daily(frame, metric)
    value = float(daily.get(stamp, 0))
    window = daily.loc[(daily.index >= stamp - pd.Timedelta(days=BASELINE_DAYS)) & (daily.index < stamp)]
    baseline = None
    if len(window) >= MIN_BASELINE_DAYS and window.mean() > 0:
        baseline = float(window.mean())
        change = round(100 * (value - baseline) / baseline)
        verdict = ('bu gün ortalamayla aynı' if change == 0 else
                   f'bu gün ({_value_text(metric, value, unit)}) ortalamadan %{abs(change)} '
                   f'{"fazla" if change > 0 else "az"}')
        lines.append(line(f'Önceki 4 haftanın kayıtlı gün ortalaması '
                          f'{_value_text(metric, baseline, unit, average=True)}; {verdict}.', 'context'))
        rank = int((daily > value).sum()) + 1
        place = lambda n: 'günü' if n == 1 else f'{n}. günü'  # noqa: E731 — "en yüksek 1. günü" denmez
        if rank <= max(3, len(daily) // 10):
            lines.append(line(f'Dosyadaki {len(daily)} kayıtlı günün en yüksek {place(rank)}.', 'context'))
        elif rank > len(daily) - max(3, len(daily) // 10):
            lines.append(line(f'Dosyadaki {len(daily)} kayıtlı günün en düşük {place(len(daily) - rank + 1)}.',
                              'context'))

    # one_cikan: günü taşıyan ürün ve zarar
    top_name = None
    if by_product is not None and today_rows.sales.sum() > 0:
        top_name, top = by_product.index[0], by_product.iloc[0]
        share = round(100 * top.sales / today_rows.sales.sum())
        if share >= DRIVER_SHARE and len(by_product) > 1:
            lines.append(line(f'Günün satışının %{share} kadarı tek üründen geldi: {top_name} '
                              f'({_amount(top.sales, unit)}).', 'highlight'))
    loss_name = None
    if by_product is not None and 'profit' in by_product:
        losses = by_product.loc[by_product.profit < 0].sort_values('profit')
        for name, row in losses.head(2).iterrows():
            loss_name = loss_name or name
            sold = f' ({_count(row.units)} adet satıldı)' if 'units' in row else ''
            lines.append(line(f'⚠ {name} o gün {_amount(-row.profit, unit)} zarar ettirdi{sold}.', 'warning'))

    # guncel: o günden bugüne
    last = min(reference_date, frame.date.max().date())
    since = daily.loc[(daily.index > stamp) & (daily.index <= pd.Timestamp(last))]
    since_lower = False
    if day < last and len(since) >= 2 and baseline:
        average = float(since.mean())
        change = round(100 * (average - baseline) / baseline)
        span = f'{_short(day + timedelta(days=1))} – {_short(last)}'
        # Kıyas tabanı rakamıyla yazılır: "%37 düşük" tek başına "neye göre?" sorusunu bırakır.
        base = _value_text(metric, baseline, unit, average=True)
        trend = (f'önceki 4 haftanın ortalamasına ({base}) yakın' if abs(change) < SINCE_CHANGE else
                 f'önceki 4 haftanın ortalamasından ({base}) %{abs(change)} {"yüksek" if change > 0 else "düşük"}')
        lines.append(line(f'O günden bu yana ({span}) kayıtlı gün ortalaması '
                          f'{_value_text(metric, average, unit, average=True)}; {trend}.',
                          'since_flat' if abs(change) < SINCE_CHANGE else 'since'))
        since_lower = change <= -SINCE_CHANGE

    # sonraki: bu araçla cevaplanabilen bir soru
    if loss_name:
        suggestion = f'{loss_name} ürününün aylık kârı nasıl gidiyor?'
    elif since_lower:
        suggestion = 'Bu haftanın satışını geçen haftayla karşılaştır.'
    elif top_name:
        suggestion = f'{top_name} için aylık satış trendi'
    else:
        suggestion = None
    if suggestion:
        lines.append(line(f'Şunu da sorabilirsin: “{suggestion}”', 'suggest'))
    return lines if len(lines) > 1 else []


def package_text(lines):
    """Şablon cevabın altına eklenecek bölüm."""
    return '\n'.join(['Analiz:'] + [f'• {line}' for line in lines]) if lines else ''
