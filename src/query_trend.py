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

from .date_text import MONTH_NAMES, joined, month_runs  # noqa: F401 (yeniden dışa aktarım)
from .query_rank import RANK_METRICS, _formatter, _period_label, load_period_frame
import pandas as pd

from .importing import prepare, read_input
from .questions import apply_filters
from .returns import _on_return_day, _validate_rule, return_day_note, returns_note
from .sales_assistant import _amount, _number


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
    if metric == 'returns':
        return returns_trend_answer(path, config, period, returns_rule, whole_file=whole_file)
    if metric not in RANK_METRICS:
        return {**result, 'text': 'Bu ölçünün aylık trendi henüz yok.'}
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


def returns_trend_answer(path, config, period, rule, *, whole_file=False):
    """İadelerin aylık seyri: her ay kaç adet (adet yoksa kaç kayıt) ve kaç TL iade.

    Kuralda iade günü sütunu (date_column) varsa iade geldiği aya yazılır; yoksa satırın kendi tarihine.
    """
    result = {'status': 'unavailable', 'period': period, 'series': []}
    if rule is None:
        return {**result, 'text': 'Bu dosyada iade kayıtlarını tanımak için bir dosya kuralı gerekli; aylık iade '
                                  'seyrini çıkaramıyorum.'}
    try:
        rule = _validate_rule(rule)
        if rule.get('event', 'return') != 'return':
            return {**result, 'text': 'Bu dosyanın kuralı iptal kayıtlarını tanımlıyor; iadelerin aylık seyrini '
                                      'çıkaramıyorum.'}
        raw = read_input(path, config)
        quality = prepare(raw, config)
        if quality['status'] != 'ready':
            return {**result, 'text': 'Dosyada okunamayan satırlar var. Bunlar düzeltilince aylık iade seyrini '
                                      'çıkarabilirim.'}
        frame = quality['frame']
        if 'date' not in frame:
            return {**result, 'text': 'Aylık iade seyri için dosyada tarih gerekli.'}
        returned = apply_filters(_on_return_day(raw, frame, quality, rule),
                                 {'start': period['start'], 'end': period['end']})
    except ValueError as exc:
        return {**result, 'text': str(exc)}
    if 'currency' in returned and returned['currency'].nunique() > 1:
        return {**result, 'text': 'İadeler birden çok para biriminde; aylık iade seyrini tek tabloda toplayamıyorum. '
                                  'İadeleri dönem dönem sorabilirsin.'}

    unit = 'TL' if (config.currency or 'TRY') == 'TRY' else config.currency
    counts_units = 'quantity' in returned
    amount = returned['sales'].abs() if 'sales' in returned else None
    count = returned['quantity'].abs() if counts_units else pd.Series(1, index=returned.index)
    key = returned['date'].dt.year * 100 + returned['date'].dt.month
    by_count = count.groupby(key).sum().to_dict()
    by_amount = amount.groupby(key).sum().to_dict() if amount is not None else {}

    noun = 'adet' if counts_units else 'kayıt'
    rows, body = [], []
    for year, month, first_day, last_day, partial in calendar_months(period):
        code = year * 100 + month
        value, money = int(by_count.get(code, 0)), float(by_amount.get(code, 0.0))
        label = _month_label(year, month, first_day, last_day, partial)
        rows.append({'month': f'{year}-{month:02d}', 'label': label, 'value': value, 'amount': money,
                     'partial': partial, 'no_records': code not in by_count})
        body.append([label, f'{value} {noun}'] + ([_amount(money, unit)] if amount is not None else []))
    total, total_amount = int(count.sum()), float(amount.sum()) if amount is not None else None

    span = (f'Dosyadaki tüm dönem ({_period_label(period)}; soruda dönem belirtilmediği için)'
            if whole_file else _period_label(period))
    header = ['Ay', f'İade {noun}'] + (['İade tutarı'] if amount is not None else [])
    lines = [f'{span} · Aylık iade seyri ({len(rows)} ay).', '', *_month_table(header, body)]
    candidates = [row for row in rows if not row['partial']] or rows
    if total and len(candidates) > 1:
        high = max(candidates, key=lambda row: row['value'])
        # Tam ayların hepsi sıfırsa ya da bitmemiş ay şimdiden geçtiyse "en çok" demek yanlış olur.
        if high['value'] == max(row['value'] for row in rows):
            lines.append(f'En çok iade gelen ay: {high["label"]} ({high["value"]} {noun}).')
    summary = f'Dönem toplamı: {total} {noun} iade'
    lines.append(summary + (f', {_amount(total_amount, unit)}.' if total_amount is not None else '.'))

    notes = [note for note in [return_day_note(rule)] if note]
    partial = [row['label'].replace(', kısmi', '') for row in rows if row['partial']]
    if partial:
        notes.append(f'{joined(partial)} tam bir ay değil (kısmi); diğer aylarla doğrudan kıyaslama.')
    series = [{'metric': 'returns', 'unit': noun, 'total': total, 'records': len(returned), 'rows': rows}]
    return {**result, 'status': 'ok', 'series': series, 'text': '\n\n'.join(['\n'.join(lines), *notes])}


def _month_table(header, rows):
    """Ay adı sola, rakamlar sağa hizalı düz metin tablo."""
    table = [header, *rows]
    widths = [max(len(row[i]) for row in table) for i in range(len(header))]
    lines = ['  '.join(cell.ljust(width) if i == 0 else cell.rjust(width)
                       for i, (cell, width) in enumerate(zip(row, widths))) for row in table]
    return [lines[0], '─' * len(lines[0]), *lines[1:]]
