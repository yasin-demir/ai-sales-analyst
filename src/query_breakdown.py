"""query aracının iki birleşik dökümü (P1-4):

- Kırılımlı trend   : group_by='month' + breakdown='product' → her ürünün ay ay değeri ("ürün bazında aylık satış").
- Gruplu karşılaştırma: group_by='product' + compare_to → her ürünün iki dönemdeki değeri ve farkı
                        ("Kasım'da ürün bazında satışlar Ekim'e göre nasıl değişti").

İkisi de aynı ölçüm fonksiyonunu (_measure) kullanır; toplam ölçüler (satış, adet, kâr, sipariş) query_rank'in,
oranlar query_ratios'un tanımıyla hesaplanır. Kurallar sıralama ve trendle aynıdır:
- Farklı para birimleri karıştırılmaz; her birim ayrı tablo.
- Etiketi boş satırlar uydurma etikete atanmaz; dışarıda kalır ve sayısı yazılır.
- Kayıtsız veya kısmi ayla kıyas yapılmaz.
"""
from calendar import monthrange
from datetime import date
from pathlib import Path

import pandas as pd

from .query_rank import GROUPS, RANK_METRICS, _period_label, _table, keep_sign, load_period_frame, sign_word
from .query_ratios import PERCENT_RATIOS, RATIOS, _aggregate, _load, _lower, _parts, _points, _source
from .query_trend import _month_label, _month_table, _signed_percent, calendar_months, joined, month_runs
from .period_comparison import _days
from .returns import returns_note
from .sales_assistant import _amount, _number

BREAKDOWN_LIMIT = 5      # kırılımlı trendde varsayılan sütun (grup) sayısı
MAX_BREAKDOWN = 10       # daha geniş tablo sohbet ekranında okunmuyor


def _label(metric):
    return RATIOS[metric] if metric in RATIOS else RANK_METRICS[metric][1]


def _plain(value):
    return _number(value).removesuffix(',00')


def _cell(metric, value):
    """Tablo hücresi: birim başlıkta yazılır, hücrede yalnızca sayı."""
    if value is None:
        return '—'
    return f'%{_number(value)}' if value >= 0 and metric in PERCENT_RATIOS else \
        f'-%{_number(-value)}' if metric in PERCENT_RATIOS else _plain(value)


def _full(metric, value, unit):
    """Cümle içindeki değer: birimiyle."""
    if metric in PERCENT_RATIOS:
        return _cell(metric, value)
    if metric == 'units':
        return f'{_plain(value)} adet'
    if metric == 'orders':
        return f'{_plain(value)} sipariş'
    return _amount(value, unit)


def _unit_note(metric, unit):
    if metric in PERCENT_RATIOS:
        return 'Değerler yüzde.'
    if metric == 'units':
        return 'Değerler adet.'
    if metric == 'orders':
        return 'Değerler sipariş sayısı.'
    return f'Tutarlar {unit}.'


def _short_period(period):
    """Tam takvim ayı ise 'Kasım 2026', değilse tarih aralığı (tablo başlığı için)."""
    start, end = date.fromisoformat(period['start']), date.fromisoformat(period['end'])
    if start.day == 1 and (start.year, start.month) == (end.year, end.month) \
            and end.day == monthrange(end.year, end.month)[1]:
        return _month_label(start.year, start.month, 1, end.day, False)
    return _period_label(period)


def _group_word(group_label, count):
    return f'{count} {_lower(group_label)}'


class _Measured:
    """Bir dönemin grup (ve isteğe bağlı ay) bazında değerleri, para birimine göre ayrılmış."""

    def __init__(self, parts, notes, source, group_label, unit_split):
        self.parts, self.notes, self.source = parts, notes, source
        self.group_label, self.unit_split = group_label, unit_split


def _measure(path, config, period, metric, group_by, *, returns_rule=None, by_month=False):
    """(_Measured, None) veya (None, kullanıcıya gösterilecek neden).

    parts: [(birim, {'groups': DataFrame(label → value), 'cells': DataFrame((label, ayanahtarı) → value) | None})].
    Oranlarda DataFrame'lerde numerator/denominator da vardır ve paydası sıfır olan değer NaN'dır.
    """
    candidates, group_label = GROUPS[group_by]
    group_field = next((name for name in candidates if name in config.mapping), None)
    if group_field is None:
        return None, (f'Dosya ayarlarında {_lower(group_label)} sütunu eşlenmemiş; '
                      f'{_lower(group_label)} bazında hesap yapamıyorum.')
    purpose = f'{_lower(group_label)} bazında {_lower(_label(metric))} dökümü'
    notes = []
    if metric in RATIOS:
        setup, error = _load(path, config, period, metric, {group_field}, returns_rule)
        if error:
            return None, error
        notes += setup.notes
        frame = setup.frame
    else:
        if metric not in RANK_METRICS:
            return None, 'Bu ölçü için ürün/kategori/bölge bazında döküm henüz yok.'
        frame, error = load_period_frame(path, config, period, metric, {group_field}, purpose=purpose)
        if error:
            return None, error
        returns_text = returns_note(path, config, period, returns_rule, [RANK_METRICS[metric][0]])
        if returns_text:
            notes.append(returns_text)
    unlabeled = int(frame[group_field].isna().sum())
    if unlabeled:
        notes.insert(0, f'{unlabeled} kaydın {_lower(group_label)} bilgisi boş; bu kayıtlar dökümün dışında kaldı.')
        frame = frame.loc[frame[group_field].notna()]
    if metric == 'orders':
        empty_ids = int(frame.order_id.isna().sum())
        if empty_ids:
            notes.append(f'{empty_ids} kaydın sipariş numarası boş; bu kayıtlar sayılmadı.')
    if frame.empty:
        return None, f'{_period_label(period)} aralığında {_lower(group_label)} bilgisi olan kayıt yok.'

    def values(part, keys):
        if metric in RATIOS:
            return _aggregate(part, metric, setup.basis, keys)
        grouped = part[RANK_METRICS[metric][0]].groupby(keys, sort=False)
        return pd.DataFrame({'value': grouped.nunique() if metric == 'orders' else grouped.sum()})

    if metric in RATIOS:
        setup.frame = frame
        units = _parts(setup, config)
        unit_split = setup.unit_split
    else:
        monetary = RANK_METRICS[metric][2]
        unit_split = monetary and 'currency' in frame
        default = config.currency or 'dosya birimi'
        units = [('TL' if code == 'TRY' else str(code), part) for code, part in frame.groupby('currency', sort=True)] \
            if unit_split else [('TL' if default == 'TRY' else default, frame)]
    parts = []
    for unit, part in units:
        labels = part[group_field].astype(str)
        cells = None
        if by_month:
            month_key = part.date.dt.year * 100 + part.date.dt.month
            cells = values(part, [labels, month_key])
        parts.append((unit, {'groups': values(part, labels), 'cells': cells, 'records': len(part)}))

    by = f' “{config.mapping[group_field]}” sütununa' + (' ve aylara' if by_month else '') + ' göre gruplandı'
    if metric in RATIOS:
        source = _source(path, setup, by)
    else:
        verb = 'benzersiz sipariş numaraları sayıldı' if metric == 'orders' else 'toplandı'
        source = (f'Dayanak: {Path(path).name} dosyasındaki “{config.mapping[RANK_METRICS[metric][0]]}” sütunu'
                  f'{by}, {verb}; {len(frame)} kayıt.')
    return _Measured(parts, notes, source, group_label, unit_split), None


def _number_or_none(value):
    return None if value is None or pd.isna(value) else float(value)


def _ordered(groups, order):
    """Değeri olan gruplar: değere göre sıralı (eşitlikte etiket alfabetik). Değersizler (oran NaN) sonda ayrı."""
    table = groups.loc[groups.value.notna()].sort_index(kind='stable')
    table = table.sort_values('value', ascending=order == 'asc', kind='stable')
    return table, int(groups.value.isna().sum())


# --- Kırılımlı trend -------------------------------------------------------------------------------------------

def breakdown_trend_answer(path, config, period, metric, breakdown, *, order='desc', limit=BREAKDOWN_LIMIT,
                           returns_rule=None, whole_file=False):
    """Her grubun aylık değeri. {'status', 'period', 'tables': [...], 'text'}; hesaplanamazsa 'unavailable'.

    Tabloda satırlar ay, sütunlar dönem toplamına göre seçilen ilk `limit` gruptur.
    """
    result = {'status': 'unavailable', 'period': period, 'tables': []}
    if metric == 'returns':
        return {**result, 'text': 'İadeler için ürün bazında aylık döküm henüz yok. İade oranını sorabilirsin; '
                                  'örneğin "ürün bazında aylık iade oranı".'}
    measured, error = _measure(path, config, period, metric, breakdown, returns_rule=returns_rule, by_month=True)
    if error:
        return {**result, 'text': error}
    months = calendar_months(period)
    group_label = measured.group_label
    tables, blocks = [], []
    for unit, part in measured.parts:
        ranked, skipped = _ordered(part['groups'], order)
        shown = list(ranked.index[:limit])
        cells = part['cells']
        rows = []
        for year, month, first_day, last_day, partial in months:
            key = year * 100 + month
            values = {}
            for label in shown:
                value = cells.value.get((label, key))
                if value is None and metric not in RATIOS:
                    value = 0.0  # o ay o grupta kayıt yok: toplam ölçüde sıfır
                values[label] = _number_or_none(value)
            rows.append({'month': f'{year}-{month:02d}', 'partial': partial, 'values': values,
                         'label': _month_label(year, month, first_day, last_day, partial),
                         'no_records': not any(k == key for _, k in cells.index)})
        totals = {label: float(ranked.value[label]) for label in shown}
        tables.append({'metric': metric, 'group_by': breakdown, 'order': order, 'limit': limit, 'unit': unit,
                       'total_groups': len(ranked), 'groups': shown, 'rows': rows, 'totals': totals})

        span = (f'Dosyadaki tüm dönem ({_period_label(period)}; soruda dönem belirtilmediği için)'
                if whole_file else _period_label(period))
        direction = 'en yüksek' if order == 'desc' else 'en düşük'
        count = (f'{_group_word(group_label, len(ranked))}ün tamamı' if breakdown == 'product'
                 else f'{_group_word(group_label, len(ranked))}nin tamamı') if len(shown) == len(ranked) \
            else f'dönem geneline göre {direction} {len(shown)} {_lower(group_label)} ({len(ranked)} içinden)'
        heading = f'{span} · {group_label} bazında aylık {_lower(_label(metric))}: {count}. {_unit_note(metric, unit)}'
        if measured.unit_split and len(measured.parts) > 1:
            heading += f' Para birimi: {unit}.'
        body = [[row['label'], *[_cell(metric, row['values'][label]) for label in shown]] for row in rows]
        body.append(['Dönem geneli' if metric in RATIOS else 'Toplam',
                     *[_cell(metric, totals[label]) for label in shown]])
        lines = [heading, '', *_month_table(['Ay', *shown], body)]
        hidden = ranked.iloc[len(shown):]
        if len(hidden) and metric in ('sales', 'units', 'profit'):
            lines.append(f'Tabloda olmayan {len(hidden)} {_lower(group_label)}: toplam '
                         f'{_full(metric, float(hidden.value.sum()), unit)}.')
        if skipped:
            lines.append(f'{skipped} {_lower(group_label)} için payda sıfır olduğundan oran hesaplanmadı.')
        if metric == 'orders' and breakdown != 'region':
            lines.append('Bir sipariş birden fazla gruptaki ürünü içerebilir; aynı sipariş her grupta sayıldı.')
        blocks.append('\n'.join(lines))

    notes = list(measured.notes)
    empty = [row['month'] for i, row in enumerate(tables[0]['rows']) if all(t['rows'][i]['no_records'] for t in tables)]
    if empty:
        filler = 'oran gösterilmedi' if metric in RATIOS else 'tabloda 0 gösterildi'
        notes.insert(0, f'⚠ {joined(month_runs(empty))} için dosyada hiç kayıt yok; {filler}. '
                        f'O ayın verisi başka bir dosyadaysa onu da yükle.')
    partial = [row['label'].replace(', kısmi', '') for row in tables[0]['rows'] if row['partial']]
    if partial:
        notes.append(f'{joined(partial)} tam bir ay değil (kısmi); diğer aylarla doğrudan kıyaslama.')
    return {**result, 'status': 'ok', 'tables': tables, 'text': '\n\n'.join(blocks + [measured.source] + notes)}


# --- Gruplu karşılaştırma ----------------------------------------------------------------------------------------

def _change(metric, current, previous):
    """(fark, yüzde değişim). Oranı yüzde olan ölçülerde fark puandır ve yüzde değişim verilmez."""
    if current is None or previous is None:
        return None, None
    difference = current - previous
    if metric in PERCENT_RATIOS or previous <= 0:
        return difference, None
    return difference, difference / previous * 100


def _difference_text(metric, difference, unit):
    if difference is None:
        return '—'
    if metric in PERCENT_RATIOS:
        return _points(difference)
    sign = '+' if difference > 0 else '-' if difference < 0 else ''
    return sign + _cell(metric, abs(difference))


def grouped_compare_answer(path, config, period, previous_period, metric, group_by, *, order='desc', limit=10,
                           returns_rule=None, sort_by='value', only=None):
    """Her grubun iki dönemdeki değeri ve farkı. {'status', 'period', 'compare_to', 'comparisons', 'text'}.

    Satırlar yeni dönemin değerine (sort_by='value') veya iki dönem arasındaki farka (sort_by='change') göre
    sıralanır; yalnızca önceki dönemde görünen gruplar da tabloya girer (yeni dönemde değeri 0). only, listeyi
    sıralamanın dayandığı değerin işaretine göre süzer ('change' ile: yalnızca düşen/artan gruplar). En çok artan
    ve en çok düşen grup bütün gruplar içinden seçilir.
    """
    result = {'status': 'unavailable', 'period': period, 'compare_to': previous_period, 'comparisons': []}
    if metric == 'returns':
        return {**result, 'text': 'İadeler için ürün bazında iki dönem karşılaştırması henüz yok. İade oranını '
                                  'sorabilirsin; örneğin "ürün bazında iade oranı geçen aya göre".'}
    measured = {}
    for name, span in (('current', period), ('previous', previous_period)):
        measured[name], error = _measure(path, config, span, metric, group_by, returns_rule=returns_rule)
        if error:
            return {**result, 'text': f'{_period_label(span)}: {error}'}
    current, previous = measured['current'], measured['previous']
    group_label = current.group_label
    now_label, before_label = _short_period(period), _short_period(previous_period)
    # İade notu iki dönemde farklı sayı taşıyabilir; "Bu dönemdeki" hangisi olduğunu söylemez.
    for item, name in ((current, now_label), (previous, before_label)):
        item.notes[:] = [note.replace('Bu dönemdeki ', f'{name} dönemindeki ', 1)
                             .replace('Bu dönemde ', f'{name} döneminde ', 1) for note in item.notes]
    now_days, before_days = _days(period), _days(previous_period)
    unequal_days = (metric not in RATIOS and now_days != before_days
                    and not period.get('rule') == previous_period.get('rule') == 'complete_month')
    if unequal_days:
        result['unequal_days'] = [now_days, before_days]
    before_parts = dict(previous.parts)
    comparisons, blocks = [], []
    for unit, part in current.parts:
        if unit not in before_parts:
            blocks.append(f'{unit} tutarları yalnızca {now_label} döneminde var; karşılaştırılmadı.')
            continue
        now, before = part['groups'], before_parts[unit]['groups']
        labels = sorted(set(now.index) | set(before.index))
        filler = None if metric in RATIOS else 0.0
        table = []
        for label in labels:
            value_now = _number_or_none(now.value.get(label)) if label in now.index else filler
            value_before = _number_or_none(before.value.get(label)) if label in before.index else filler
            difference, percent = _change(metric, value_now, value_before)
            table.append({'label': label, 'current': value_now, 'previous': value_before,
                          'difference': difference, 'change_percent': percent,
                          'only_now': label not in before.index, 'only_before': label not in now.index})
        basis = 'difference' if sort_by == 'change' else 'current'
        ranked = sorted(table, key=lambda row: row['label'])
        ranked.sort(key=lambda row: (row[basis] is None,
                                     0 if row[basis] is None else
                                     (-row[basis] if order == 'desc' else row[basis])))
        if only:
            ranked = [row for row in ranked if row[basis] is not None and keep_sign(row[basis], only)]
        shown = ranked[:limit]
        for rank, row in enumerate(shown, 1):
            row['rank'] = rank
        comparisons.append({'metric': metric, 'group_by': group_by, 'order': order, 'limit': limit, 'unit': unit,
                            'sort_by': sort_by, 'total_groups': len(table), 'rows': shown,
                            **({'only': only, 'matching_groups': len(ranked)} if only else {})})

        if sort_by == 'change':
            sort_text = 'farka göre, ' + ('en çok artandan' if order == 'desc' else 'en çok düşenden')
        else:
            sort_text = f'{now_label} değerine göre'
        word = sign_word(metric, only, change=sort_by == 'change') if only else None
        group_word = _lower(group_label)
        if only:
            count = f'{len(table)} {group_word} içinden {word} {len(ranked)}' + (
                f'; {sort_text} ilk {len(shown)}' if len(shown) < len(ranked) else f'; {sort_text} sıralı')
        elif len(shown) < len(table):
            count = f'{len(table)} {group_word} içinden {sort_text} ilk {len(shown)}'
        else:
            count = f'{len(table)} {group_word}' + ('; farka göre sıralı' if sort_by == 'change' else '')
        heading = (f'Karşılaştırma ({_label(metric)}, {_lower(group_label)} bazında): {now_label} ile {before_label}; '
                   f'{count}. {_unit_note(metric, unit)}')
        if current.unit_split and len(current.parts) > 1:
            heading += f' Para birimi: {unit}.'
        change_header = 'Fark (puan)' if metric in PERCENT_RATIOS else 'Fark'
        body = []
        for row in shown:
            percent = '—' if row['change_percent'] is None else _signed_percent(row['change_percent'])
            if row['only_now'] and metric not in RATIOS:
                percent = 'yeni'
            body.append([str(row['rank']), row['label'], _cell(metric, row['current']), _cell(metric, row['previous']),
                         _difference_text(metric, row['difference'], unit)]
                        + ([] if metric in PERCENT_RATIOS else [percent]))
        header = ['Sıra', group_label, now_label, before_label, change_header] \
            + ([] if metric in PERCENT_RATIOS else ['Değişim'])
        if unequal_days:
            # Tablodan önce: 8 günü 30 günle kıyaslayınca bütün gruplar "düşmüş" görünür.
            heading += (f'\n⚠ Dikkat: Dönemlerin gün sayısı farklı ({now_days} gün / {before_days} gün); '
                        'gruplardaki düşüş ve artışlar bu yüzden yanıltıcı olabilir. İstersen eşit uzunlukta '
                        'dönemleri karşılaştırayım (örneğin bu ayın bugüne kadarki günlerini geçen ayın aynı '
                        'günleriyle).')
        if shown:
            lines = [heading, '', *_table(header, body)]
        elif sort_by == 'change':
            lines = [heading, f'{now_label} ile {before_label} arasında {word} {group_word} yok.']
        else:
            lines = [heading, f'{now_label} döneminde {word} {group_word} yok.']

        if metric in ('sales', 'units', 'profit'):
            total_now, total_before = float(now.value.sum()), float(before.value.sum())
            difference, percent = _change(metric, total_now, total_before)
            lines.append(f'Toplam: {_full(metric, total_now, unit)} ({before_label}: '
                         f'{_full(metric, total_before, unit)}); fark {_difference_text(metric, difference, unit)}'
                         + (f' ({_signed_percent(percent)})' if percent is not None else '') + '.')
        movers = [row for row in table if row['difference'] is not None]
        rising = max(movers, key=lambda row: (row['difference'], row['label']), default=None)
        falling = min(movers, key=lambda row: (row['difference'], row['label']), default=None)
        if rising and rising['difference'] > 0:
            lines.append(f'En çok artan: {rising["label"]} ({_difference_text(metric, rising["difference"], unit)}).')
        if falling and falling['difference'] < 0:
            lines.append(f'En çok düşen: {falling["label"]} ({_difference_text(metric, falling["difference"], unit)}).')
        only_now = [row['label'] for row in table if row['only_now']]
        only_before = [row['label'] for row in table if row['only_before']]
        if only_now:
            lines.append(f'Yalnızca {now_label} döneminde kaydı olan {_lower(group_label)}: {", ".join(only_now)}.')
        if only_before:
            lines.append(f'{now_label} döneminde kaydı olmayan {_lower(group_label)}: {", ".join(only_before)}.')
        if metric in RATIOS:
            lines.append('Az satışı olan gruplarda oran uç değer alabilir; tek başına karar verme.')
        blocks.append('\n'.join(lines))

    if not comparisons:
        return {**result, 'text': '\n\n'.join(blocks) or 'İki dönemde ortak para birimi yok; karşılaştırılmadı.'}
    notes = list(dict.fromkeys(current.notes + previous.notes))
    source = f'{current.source} Önceki dönem için aynı hesap: {previous.source.removeprefix("Dayanak: ")}'
    return {**result, 'status': 'ok', 'comparisons': comparisons, 'text': '\n\n'.join(blocks + [source] + notes)}

