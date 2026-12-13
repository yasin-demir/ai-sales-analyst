"""query aracının group_by='month' kolu: bir ölçünün dönem içindeki aylık seyri.

Kurallar:
- Dönemin her takvim ayı tabloda yer alır; kaydı olmayan ay 0 gösterilir ve bu açıkça yazılır.
- Dönemin kısmen kapsadığı ay (ör. bu ayın ilk 8 günü) 'kısmi' işaretlenir, değişim yüzdesi hesaplanmaz ve
  en yüksek/en düşük ay seçiminde tam aylar tercih edilir.
- Farklı para birimleri tek seride toplanmaz.
"""
from calendar import monthrange
from datetime import date
from pathlib import Path

from .query_rank import RANK_METRICS, _formatter, _period_label, load_period_frame
from .returns import returns_note
from .sales_assistant import _number

MONTH_NAMES = ('Ocak', 'Şubat', 'Mart', 'Nisan', 'Mayıs', 'Haziran',
               'Temmuz', 'Ağustos', 'Eylül', 'Ekim', 'Kasım', 'Aralık')


def month_runs(months):
    """['2026-01', '2026-02', '2026-03', '2026-06'] → ['Ocak – Mart 2026', 'Haziran 2026']."""
    runs = []
    for text in months:
        year, month = int(text[:4]), int(text[5:])
        index = year * 12 + month - 1
        if runs and runs[-1][1] == index - 1:
            runs[-1][1] = index
        else:
            runs.append([index, index])

    def name(index, with_year=True):
        return MONTH_NAMES[index % 12] + (f' {index // 12}' if with_year else '')

    return [name(first) if first == last else
            f'{name(first, first // 12 != last // 12)} – {name(last)}' for first, last in runs]


def joined(names):
    return ', '.join(names[:-1]) + ' ve ' + names[-1] if len(names) > 1 else names[0]


def calendar_months(period):
    """Dönemin dokunduğu aylar: [(2026, 9, ilk gün, son gün, kısmi mi), ...]."""
    start, end = date.fromisoformat(period['start']), date.fromisoformat(period['end'])
    months, year, month = [], start.year, start.month
    while (year, month) <= (end.year, end.month):
        last = monthrange(year, month)[1]
        first_day = start.day if (year, month) == (start.year, start.month) else 1
        last_day = end.day if (year, month) == (end.year, end.month) else last
        months.append((year, month, first_day, last_day, first_day != 1 or last_day != last))
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return months


def _month_label(year, month, first_day, last_day, partial):
    name = f'{MONTH_NAMES[month - 1]} {year}'
    return f'{name} ({first_day}–{last_day}, kısmi)' if partial else name


def _signed_percent(value):
    return ('+' if value > 0 else '-' if value < 0 else '') + f'%{_number(abs(value))}'


def trend_answer(path, config, period, metric, *, returns_rule=None, whole_file=False):
    """{'status', 'period', 'series': [...], 'text'} döndür. Hesaplanamazsa status 'unavailable' ve nedeni."""
    result = {'status': 'unavailable', 'period': period, 'series': []}
    if metric not in RANK_METRICS:
        return {**result, 'text': 'İadeler için aylık trend henüz yok. İadeleri dönem dönem sorabilirsin; '
                                  'örneğin "Kasım\'da hangi ürünler iade edildi?".'}
    field, metric_label, monetary = RANK_METRICS[metric]
    frame, error = load_period_frame(path, config, period, metric, purpose=f'aylık {metric_label.lower()} trendi')
    if error:
        return {**result, 'text': error}

    months = calendar_months(period)
    notes = []
    if metric == 'orders':
        empty_ids = int(frame.order_id.isna().sum())
        if empty_ids:
            notes.append(f'{empty_ids} kaydın sipariş numarası boş; bu kayıtlar sayılmadı.')
    returns_text = returns_note(path, config, period, returns_rule, [field])
    if returns_text:
        notes.append(returns_text)

    default_unit = config.currency or 'dosya birimi'
    parts = list(frame.groupby('currency', sort=True)) if monetary and 'currency' in frame else [(default_unit, frame)]
    work_key = frame.date.dt.year * 100 + frame.date.dt.month

    series, blocks = [], []
    for unit_code, part in parts:
        unit = 'TL' if unit_code == 'TRY' else str(unit_code)
        keys = work_key.loc[part.index]
        grouped = part.groupby(keys)[field]
        values = (grouped.nunique() if metric == 'orders' else grouped.sum()).to_dict()
        rows, previous = [], None
        for year, month, first_day, last_day, partial in months:
            value = float(values.get(year * 100 + month, 0))
            empty = (year * 100 + month) not in values
            change = None
            # Kayıtsız veya kısmi ayla kıyas yapılmaz: 'veri yok' ile '%100 düştü' aynı şey değil.
            if (previous is not None and not partial and not empty and not previous['partial']
                    and not previous['no_records'] and previous['value'] > 0):
                change = (value - previous['value']) / previous['value'] * 100
            row = {'month': f'{year}-{month:02d}', 'label': _month_label(year, month, first_day, last_day, partial),
                   'value': value, 'partial': partial, 'no_records': empty, 'change_percent': change}
            rows.append(row)
            previous = row
        total = float(part[field].nunique() if metric == 'orders' else part[field].sum())
        series.append({'metric': metric, 'unit': unit, 'total': total, 'records': len(part), 'rows': rows})

        fmt = _formatter(metric, unit)
        span = (f'Dosyadaki tüm dönem ({_period_label(period)}; soruda dönem belirtilmediği için)'
                if whole_file else _period_label(period))
        heading = f'{span} · Aylık {metric_label.lower()} trendi ({len(rows)} ay).'
        if len(parts) > 1:
            heading += f' Para birimi: {unit}.'
        body = [[row['label'], fmt(row['value']),
                 '—' if row['change_percent'] is None else _signed_percent(row['change_percent'])] for row in rows]
        lines = [heading, '', *_month_table(['Ay', metric_label, 'Önceki aya göre'], body)]

        candidates = [row for row in rows if not row['partial'] and not row['no_records']] or \
                     [row for row in rows if not row['no_records']]
        if len(candidates) > 1:
            high = max(candidates, key=lambda row: row['value'])
            low = min(candidates, key=lambda row: row['value'])
            lines.append(f'En yüksek ay: {high["label"]} ({fmt(high["value"])}). '
                         f'En düşük ay: {low["label"]} ({fmt(low["value"])}).')
        if metric != 'orders':
            lines.append(f'Dönem toplamı: {fmt(total)}.')
        else:
            lines.append(f'Dönem boyunca {fmt(total)} (aylara yayılan aynı sipariş bir kez sayıldı).')
        blocks.append('\n'.join(lines))

    empty_months = [row['month'] for i, row in enumerate(series[0]['rows'])
                    if all(item['rows'][i]['no_records'] for item in series)]
    if empty_months:
        notes.insert(0, f'⚠ {joined(month_runs(empty_months))} için dosyada hiç kayıt yok; tabloda 0 gösterildi. '
                        f'O ayın verisi başka bir dosyadaysa onu da yükle.')
    partial = [row['label'].replace(', kısmi', '') for row in series[0]['rows'] if row['partial']]
    if partial:
        notes.append(f'{joined(partial)} tam bir ay değil (kısmi); diğer aylarla doğrudan kıyaslama.')
    verb = 'benzersiz sipariş numaralarını saydım' if metric == 'orders' else 'topladım'
    source = (f'Dayanak: {Path(path).name} dosyasındaki “{config.mapping[field]}” sütununu aylara göre {verb}; '
              f'{sum(s["records"] for s in series)} kayıt.')
    return {**result, 'status': 'ok', 'series': series, 'text': '\n\n'.join(blocks + [source] + notes)}


def _month_table(header, rows):
    """Ay adı sola, rakamlar sağa hizalı düz metin tablo."""
    table = [header, *rows]
    widths = [max(len(row[i]) for row in table) for i in range(len(header))]
    lines = ['  '.join(cell.ljust(width) if i == 0 else cell.rjust(width)
                       for i, (cell, width) in enumerate(zip(row, widths))) for row in table]
    return [lines[0], '─' * len(lines[0]), *lines[1:]]
