"""query aracının oran ölçüleri: kâr marjı, ortalama sipariş tutarı ve iade oranı.

Her oran aynı satırlardan hesaplanan iki toplamın bölümüdür (pay ÷ payda):
- margin           = kâr ÷ satış tutarı × 100
- avg_order_value  = satış tutarı ÷ benzersiz sipariş sayısı
- return_rate      = iade adedi ÷ satılan adet × 100 (adet yoksa tutar üzerinden)

Toplam, sıralama (ürün/kategori/bölge), aylık trend ve iki dönem karşılaştırması aynı `_aggregate` hesabını
kullanır; böylece bir oran nerede sorulursa sorulsun aynı tanımla hesaplanır. Pay ve payda cevapta her zaman
gösterilir: küçük bir paydadan çıkan uç oran kullanıcıdan gizlenmez.
"""
from dataclasses import replace
from pathlib import Path

import pandas as pd

from .importing import prepare, read_input
from .query_rank import GROUPS, _count, _period_label, _table, keep_sign, sign_word
from .query_trend import MONTH_NAMES, _month_table, calendar_months, joined, month_runs
from .questions import apply_filters
from .returns import _returned_rows, _validate_rule, returns_note
from .sales_assistant import _amount, _number

RATIOS = {
    'margin': 'Kâr marjı',
    'avg_order_value': 'Ortalama sipariş tutarı',
    'return_rate': 'İade oranı',
}
PERCENT_RATIOS = ('margin', 'return_rate')
_RETURN_MARKERS = {
    'negative_sales': 'eksi satış tutarı olan satırlar iade sayıldı',
    'negative_quantity': 'eksi adet yazan satırlar iade sayıldı',
}


def _lower(text):
    """Türkçe küçük harf: 'İade' → 'iade' (str.lower 'i̇ade' üretir)."""
    return text.replace('İ', 'i').replace('I', 'ı').lower()


def _percent(value):
    return ('-' if value < 0 else '') + f'%{_number(abs(value))}'


def _points(value):
    return ('+' if value > 0 else '-' if value < 0 else '') + f'{_number(abs(value))} puan'


def _signed_percent(value):
    return ('+' if value > 0 else '-' if value < 0 else '') + f'%{_number(abs(value))}'


class _Setup:
    """Bir oran için dosyadan okunan satırlar ve pay/payda tanımı."""

    def __init__(self, frame, metric, basis, unit_split, notes, columns):
        self.frame, self.metric, self.basis, self.unit_split = frame, metric, basis, unit_split
        self.notes, self.columns = notes, columns


def _load(path, config, period, metric, extra_fields=(), returns_rule=None):
    """(_Setup, None) veya (None, kullanıcıya gösterilecek neden)."""
    mapping = config.mapping
    if not config.mapping_reviewed or 'date' not in mapping:
        return None, 'Bu hesap için tarih sütununu eşleyip onayla.'
    label = RATIOS[metric]
    if metric == 'margin':
        needed, basis = {'sales', 'profit'}, None
    elif metric == 'avg_order_value':
        needed, basis = {'sales', 'order_id'}, None
    else:
        if returns_rule is None:
            return None, ('İade oranı için dosyadaki iade satırlarını tanıyan bir kural gerekli (örneğin eksi '
                          'tutarlı satırlar iadedir). Bu rapor biçimi için kaydettiğin kuralı --returns-rule ile '
                          'verebilirsin.')
        rule = _validate_rule(returns_rule)
        if rule.get('event', 'return') != 'return':
            return None, 'Bu dosyanın kuralı iptalleri tanımlıyor; iade oranı için iade kuralı gerekli.'
        if rule['method'] == 'all_rows':
            return None, ('Bu dosya yalnızca iade kayıtlarından oluşuyor; iade oranı için aynı dönemin satışları '
                          'da gerekli. Satış ve iadeleri içeren dosyayı yükle.')
        basis = 'quantity' if 'quantity' in mapping else 'sales'
        if rule['method'] == 'negative_quantity' and basis != 'quantity':
            return None, 'Kural eksi adetleri iade sayıyor ama adet sütunu eşlenmemiş.'
        # Kuralın baktığı sütun da okunmalı: eksi tutar kuralı adet bazlı oranda da satış sütununa bakar.
        needed = {basis} | ({'sales'} if rule['method'] == 'negative_sales' else set())
    missing = sorted(needed - set(mapping))
    if missing:
        names = {'sales': 'satış tutarı', 'profit': 'kâr', 'order_id': 'sipariş numarası', 'quantity': 'adet'}
        return None, (f'{label} için gereken {", ".join(names[m] for m in missing)} sütunu dosya ayarlarında '
                      f'eşlenmemiş.')

    fields = {'date', *needed, *extra_fields} | ({'currency'} if 'currency' in mapping else set())
    scoped = replace(config, mapping={key: value for key, value in mapping.items() if key in fields})
    raw = read_input(path, scoped)
    absent = set(scoped.mapping.values()) - set(raw.columns)
    if absent:
        return None, 'Eşlenen sütunlar dosyada bulunamadı: ' + ', '.join(sorted(absent))
    if raw.empty:
        return None, f'{_period_label(period)} aralığı için dosyada kayıt yok.'
    quality = prepare(raw, scoped, require_sales=False)
    if quality['status'] != 'ready':
        return None, 'Dosyadaki tarih veya rakamlar doğrulanamadı. Eşlemeyi ve dosyayı kontrol et.'
    frame = quality['frame']
    notes = []
    if metric == 'return_rate':
        try:
            returned = _returned_rows(raw, frame, quality, rule)
        except ValueError as exc:
            return None, str(exc)
        frame = frame.assign(_returned=frame.index.isin(returned.index))
        marker = _RETURN_MARKERS.get(rule['method']) or \
            f"{rule['column']} sütunundaki {', '.join(rule['values'])} değerleri iade sayıldı"
        notes.append(f'İade işareti: {marker}. Bu dönemde kaydedilen iadeler aynı dönemin satışlarına bölündü; '
                     f'bir satışın iadesi sonraki ayda gelmiş olabilir.')
        if basis == 'sales':
            notes.append('Dosyada adet sütunu olmadığı için oran tutar üzerinden hesaplandı.')
    frame = apply_filters(frame, {'start': period['start'], 'end': period['end']})
    if frame.empty:
        return None, f'{_period_label(period)} aralığı için dosyada kayıt yok.'
    if metric == 'avg_order_value':
        empty_ids = int(frame.order_id.isna().sum())
        if empty_ids:
            notes.append(f'{empty_ids} kaydın sipariş numarası boş; bu kayıtların tutarı ortalamaya katılmadı.')
            frame = frame.loc[frame.order_id.notna()]
    if metric != 'return_rate':
        returns_text = returns_note(path, config, period, returns_rule, sorted(needed))
        if returns_text:
            notes.append(returns_text)
    unit_split = 'currency' in frame and (metric != 'return_rate' or basis == 'sales')
    columns = {name: mapping[name] for name in needed}
    return _Setup(frame, metric, basis, unit_split, notes, columns), None


def _aggregate(frame, metric, basis, keys):
    """keys (Series veya sütun adı) bazında pay, payda ve oran. Paydası 0 veya eksi olan grupta oran NaN."""
    if isinstance(keys, str):
        keys = frame[keys]  # Series.groupby sütun adını tanımaz; iade oranı Series üzerinden gruplar
    if metric == 'margin':
        grouped = frame.groupby(keys, sort=False)
        table = pd.DataFrame({'numerator': grouped.profit.sum(), 'denominator': grouped.sales.sum()})
    elif metric == 'avg_order_value':
        grouped = frame.groupby(keys, sort=False)
        table = pd.DataFrame({'numerator': grouped.sales.sum(), 'denominator': grouped.order_id.nunique()})
    else:
        amounts = frame[basis]
        returned = amounts.where(frame._returned, 0).abs()
        sold = amounts.where(~frame._returned, 0)
        table = pd.DataFrame({'numerator': returned.groupby(keys, sort=False).sum(),
                              'denominator': sold.groupby(keys, sort=False).sum()})
    scale = 100 if metric in PERCENT_RATIOS else 1
    table['value'] = (table.numerator / table.denominator * scale).where(table.denominator > 0)
    return table


def _parts(setup, config):
    default = config.currency or 'dosya birimi'
    if setup.unit_split:
        return [('TL' if code == 'TRY' else str(code), part) for code, part in setup.frame.groupby('currency', sort=True)]
    return [('TL' if default == 'TRY' else default, setup.frame)]


def _value_text(metric, value, unit):
    return _percent(value) if metric in PERCENT_RATIOS else _amount(value, unit)


def _base_texts(setup, unit):
    """(pay metni, payda metni, payda sütun adı) için biçimlendiriciler."""
    metric = setup.metric
    if metric == 'margin':
        return (lambda v: f'{_amount(v, unit)} kâr'), (lambda v: f'{_amount(v, unit)} satış'), 'Satış'
    if metric == 'avg_order_value':
        return (lambda v: f'{_amount(v, unit)} satış'), (lambda v: _count(v, 'sipariş')), 'Sipariş'
    if setup.basis == 'quantity':
        return (lambda v: _count(v, 'adet iade')), (lambda v: _count(v, 'adet satış')), 'Satılan adet'
    return (lambda v: f'{_amount(v, unit)} iade'), (lambda v: f'{_amount(v, unit)} satış'), 'Satış'


def _base_cell(setup, unit, value):
    if setup.metric == 'avg_order_value':
        return _count(value, 'sipariş')
    if setup.metric == 'return_rate' and setup.basis == 'quantity':
        return _count(value, 'adet')
    return _amount(value, unit)


def _source(path, setup, extra=''):
    columns = ' ve '.join(f'“{name}”' for name in setup.columns.values())
    noun = 'sütunları' if len(setup.columns) > 1 else 'sütunu'
    return f'Dayanak: {Path(path).name} dosyasındaki {columns} {noun}{extra}; {len(setup.frame)} kayıt.'


def _unavailable(period, text, **extra):
    return {'status': 'unavailable', 'period': period, 'text': text, **extra}


def ratio_answer(path, config, period, metric, *, returns_rule=None):
    """Dönemin tek oranı: {'status', 'period', 'ratios': [{'unit', 'value', 'numerator', 'denominator'}], 'text'}."""
    setup, error = _load(path, config, period, metric, returns_rule=returns_rule)
    if error:
        return _unavailable(period, error, ratios=[])
    ratios, lines = [], []
    for unit, part in _parts(setup, config):
        row = _aggregate(part, metric, setup.basis, pd.Series(0, index=part.index)).iloc[0]
        num_text, den_text, _ = _base_texts(setup, unit)
        ratios.append({'unit': unit, 'value': None if pd.isna(row.value) else float(row.value),
                       'numerator': float(row.numerator), 'denominator': float(row.denominator)})
        if pd.isna(row.value):
            lines.append(f'{_period_label(period)} · {RATIOS[metric]} hesaplanamadı: payda '
                         f'({den_text(row.denominator)}) sıfır.')
        else:
            lines.append(f'{_period_label(period)} · {RATIOS[metric]}: {_value_text(metric, row.value, unit)} '
                         f'({num_text(row.numerator)} ÷ {den_text(row.denominator)}).')
    status = 'ok' if any(item['value'] is not None for item in ratios) else 'unavailable'
    text = '\n\n'.join(['\n'.join(lines), _source(path, setup), *setup.notes])
    return {'status': status, 'period': period, 'ratios': ratios, 'text': text}


def ratio_ranked_answer(path, config, period, metric, group_by, *, order='desc', limit=10, returns_rule=None,
                        whole_file=False, only=None):
    """Oranın ürün/kategori/bölge sıralaması. Paydası sıfır olan gruplar sıralamaya girmez, sayısı yazılır."""
    candidates, group_label = GROUPS[group_by]
    group_field = next((name for name in candidates if name in config.mapping), None)
    if group_field is None:
        return _unavailable(period, f'Dosya ayarlarında {_lower(group_label)} sütunu eşlenmemiş; '
                                    f'{_lower(group_label)} bazında sıralama yapamıyorum.', rankings=[])
    setup, error = _load(path, config, period, metric, {group_field}, returns_rule)
    if error:
        return _unavailable(period, error, rankings=[])
    notes = list(setup.notes)
    unlabeled = int(setup.frame[group_field].isna().sum())
    if unlabeled:
        notes.insert(0, f'{unlabeled} kaydın {_lower(group_label)} bilgisi boş; bu kayıtlar sıralamaya katılmadı.')
        setup.frame = setup.frame.loc[setup.frame[group_field].notna()]

    rankings, blocks = [], []
    for unit, part in _parts(setup, config):
        table = _aggregate(part, metric, setup.basis, group_field)
        table.index = table.index.astype(str)
        skipped = int(table.value.isna().sum())
        table = table.loc[table.value.notna()].sort_index(kind='stable')
        table = table.sort_values('value', ascending=order == 'asc', kind='stable')
        all_groups = len(table)
        if only:
            table = table.loc[keep_sign(table.value, only)]
        shown = table.head(limit)
        total = _aggregate(part, metric, setup.basis, pd.Series(0, index=part.index)).iloc[0]
        rows = [{'rank': rank, 'label': label, 'value': float(row.value), 'numerator': float(row.numerator),
                 'denominator': float(row.denominator)}
                for rank, (label, row) in enumerate(shown.iterrows(), 1)]
        rankings.append({'metric': metric, 'group_by': group_by, 'order': order, 'limit': limit, 'unit': unit,
                         'overall': None if pd.isna(total.value) else float(total.value),
                         'total_groups': all_groups, 'records': len(part), 'rows': rows,
                         **({'only': only, 'matching_groups': len(table)} if only else {})})

        _, _, base_label = _base_texts(setup, unit)
        direction = 'en yüksekten' if order == 'desc' else 'en düşükten'
        span = (f'Dosyadaki tüm dönem ({_period_label(period)}; soruda dönem belirtilmediği için)'
                if whole_file else _period_label(period))
        count = f'{len(table)} {_lower(group_label)} içinden ilk {len(rows)}' if len(rows) < len(table) \
            else f'{len(table)} {_lower(group_label)}'
        if only:
            count = f'{all_groups} {_lower(group_label)} içinden {sign_word(metric, only)} {len(table)}' + (
                f'; ilk {len(rows)} gösteriliyor' if len(rows) < len(table) else '')
        heading = f'{span} · {group_label} sıralaması ({RATIOS[metric]}, {direction}): {count}.'
        if len(_parts(setup, config)) > 1:
            heading += f' Para birimi: {unit}.'
        body = [[str(row['rank']), row['label'], _value_text(metric, row['value'], unit),
                 _base_cell(setup, unit, row['denominator'])] for row in rows]
        if rows:
            lines = [heading, '', *_table(['Sıra', group_label, RATIOS[metric], base_label], body)]
        else:
            lines = [heading, f'Bu dönemde {sign_word(metric, only)} {_lower(group_label)} yok.']
        if not pd.isna(total.value):
            lines.append(f'Genel {_lower(RATIOS[metric])}: {_value_text(metric, total.value, unit)}.')
        if metric == 'margin' and not only:
            losing = int((table.value < 0).sum())
            if losing:
                lines.append(f'{losing} {_lower(group_label)} eksi marjda (zararda).')
        if skipped:
            lines.append(f'{skipped} {_lower(group_label)} için {_lower(base_label)} sıfır olduğundan oran '
                         f'hesaplanmadı.')
        blocks.append('\n'.join(lines))
    notes.append('Az satışı olan gruplarda oran uç değer alabilir; yanındaki '
                 f'{_lower(_base_texts(setup, "")[2])} sütununa da bak.')
    source = _source(path, setup, f' “{config.mapping[group_field]}” sütununa göre gruplandı')
    return {'status': 'ok', 'period': period, 'rankings': rankings, 'text': '\n\n'.join(blocks + [source] + notes)}


def ratio_trend_answer(path, config, period, metric, *, returns_rule=None, whole_file=False):
    """Oranın aylık seyri. Yüzde oranlarda değişim 'puan' olarak, tutarda yüzde olarak yazılır."""
    setup, error = _load(path, config, period, metric, returns_rule=returns_rule)
    if error:
        return _unavailable(period, error, series=[])
    months = calendar_months(period)
    keys = setup.frame.date.dt.year * 100 + setup.frame.date.dt.month
    series, blocks = [], []
    for unit, part in _parts(setup, config):
        table = _aggregate(part, metric, setup.basis, keys.loc[part.index])
        rows, previous = [], None
        for year, month, first_day, last_day, partial in months:
            key = year * 100 + month
            value = table.value.get(key)
            value = None if value is None or pd.isna(value) else float(value)
            change = None
            if value is not None and previous is not None and previous['value'] is not None \
                    and not partial and not previous['partial']:
                if metric in PERCENT_RATIOS:
                    change = value - previous['value']
                elif previous['value'] > 0:
                    change = (value - previous['value']) / previous['value'] * 100
            name = f'{MONTH_NAMES[month - 1]} {year}'
            rows.append({'month': f'{year}-{month:02d}', 'value': value, 'partial': partial,
                         'no_records': key not in table.index,
                         'denominator': float(table.denominator.get(key, 0)), 'change': change,
                         'label': f'{name} ({first_day}–{last_day}, kısmi)' if partial else name})
            previous = rows[-1]
        overall = _aggregate(part, metric, setup.basis, pd.Series(0, index=part.index)).iloc[0]
        series.append({'metric': metric, 'unit': unit, 'rows': rows,
                       'overall': None if pd.isna(overall.value) else float(overall.value)})

        _, _, base_label = _base_texts(setup, unit)
        change_label = 'Önceki aya göre (puan)' if metric in PERCENT_RATIOS else 'Önceki aya göre'
        span = (f'Dosyadaki tüm dönem ({_period_label(period)}; soruda dönem belirtilmediği için)'
                if whole_file else _period_label(period))
        heading = f'{span} · Aylık {_lower(RATIOS[metric])} ({len(rows)} ay).'
        body = [[row['label'], '—' if row['value'] is None else _value_text(metric, row['value'], unit),
                 _base_cell(setup, unit, row['denominator']),
                 '—' if row['change'] is None else
                 (_points(row['change']) if metric in PERCENT_RATIOS else _signed_percent(row['change']))]
                for row in rows]
        lines = [heading, '', *_month_table(['Ay', RATIOS[metric], base_label, change_label], body)]
        if not pd.isna(overall.value):
            lines.append(f'Dönemin geneli: {_value_text(metric, overall.value, unit)}.')
        blocks.append('\n'.join(lines))
    notes = list(setup.notes)
    empty = [row['month'] for i, row in enumerate(series[0]['rows']) if all(s['rows'][i]['no_records'] for s in series)]
    if empty:
        notes.insert(0, f'⚠ {joined(month_runs(empty))} için dosyada hiç kayıt yok; oran gösterilmedi.')
    partial = [row['label'].replace(', kısmi', '') for row in series[0]['rows'] if row['partial']]
    if partial:
        notes.append(f'{joined(partial)} tam bir ay değil (kısmi); diğer aylarla doğrudan kıyaslama.')
    return {'status': 'ok', 'period': period, 'series': series,
            'text': '\n\n'.join(blocks + [_source(path, setup, ' aylara göre')] + notes)}


def compare_ratios(metric, current, previous, current_period, previous_period):
    """İki dönemin oranı. Yüzde oranlarda fark puan, tutarda yüzde olarak yazılır."""
    now = {item['unit']: item['value'] for item in current.get('ratios', []) if item['value'] is not None}
    before = {item['unit']: item['value'] for item in previous.get('ratios', []) if item['value'] is not None}
    now_label, before_label = _period_label(current_period), _period_label(previous_period)
    rows = []
    for unit in sorted(now.keys() & before.keys()):
        difference = now[unit] - before[unit]
        percent = difference / before[unit] * 100 if metric not in PERCENT_RATIOS and before[unit] else None
        rows.append({'unit': unit, 'current': now[unit], 'previous': before[unit], 'difference': difference,
                     'percent': percent})
    if not rows:
        return {'status': 'unavailable', 'rows': [], 'notes': [],
                'text': f'İki dönemden biri için {_lower(RATIOS[metric])} hesaplanamadığından fark hesaplanmadı.'}
    lines = [f'Karşılaştırma ({RATIOS[metric]}): {now_label} ile {before_label}.']
    for row in rows:
        unit = row['unit']
        if metric in PERCENT_RATIOS:
            change = _points(row['difference'])
        else:
            change = ('+' if row['difference'] > 0 else '') + _amount(row['difference'], unit)
            if row['percent'] is not None:
                change += f' ({_signed_percent(row["percent"])})'
        lines.append(f'{now_label}: {_value_text(metric, row["current"], unit)}; '
                     f'{before_label}: {_value_text(metric, row["previous"], unit)}. Fark: {change}.')
    return {'status': 'ok', 'rows': rows, 'notes': [], 'text': '\n'.join(lines)}
