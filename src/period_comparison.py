"""İki dönemin aynı ölçüsünü karşılaştırır: fark ve yüzde değişim Python'da hesaplanır.

Her araç kendi dönemi için normal cevabını üretir; bu modül yalnızca cevaplardaki rakamları okur.
Rakam yoksa, birimler uyuşmuyorsa veya dönem uzunlukları farklıysa bunu açıkça söyler; tahmin yapmaz.
"""
from datetime import date

from .date_text import period_words
from .sales_assistant import _amount, _number


def _per_currency(rows, key):
    return {row['currency']: row[key] for row in rows or () if row.get(key) is not None}


def _returned_units(answer):
    """İade adedi; dönemde iade yoksa 0, dosyada adet sütunu yoksa boş (fark hesaplanmaz)."""
    counts = [row.get('quantity') for row in answer.get('products') or ()]
    return {} if None in counts else {'adet': sum(counts)}


# Araç adı → (ölçünün Türkçe adı, cevap sözlüğünden {birim: değer} okuyan fonksiyon).
METRICS = {
    'get_total_sales': ('Satış tutarı', lambda answer: _per_currency(answer.get('sales_totals'), 'amount')),
    'get_net_profit': ('Kâr', lambda answer: _per_currency(answer.get('profit_totals'), 'profit')),
    'get_units_sold': ('Satılan ürün adedi', lambda answer: {'adet': answer.get('sales_quantity')}
                       if answer.get('sales_quantity') is not None else {}),
    'get_order_count': ('Sipariş sayısı', lambda answer: {'sipariş': answer.get('order_count')}
                        if answer.get('order_count') is not None else {}),
    'get_returns': ('İade adedi', _returned_units),
}
COUNT_UNITS = {'adet', 'sipariş'}


def _label(period):
    return period_words(period['start'], period['end'])


def _days(period):
    return (date.fromisoformat(period['end']) - date.fromisoformat(period['start'])).days + 1


def _value(value, unit):
    if unit in COUNT_UNITS:
        return f'{_number(value).removesuffix(",00")} {unit}'
    return _amount(value, 'TL' if unit == 'TRY' else unit)


def compare_answers(tool, current, previous, current_period, previous_period):
    """İki dönemin cevabından karşılaştırma sözlüğü üret: {'status', 'rows', 'notes', 'text'}.

    rows: her ortak birim için {'unit', 'current', 'previous', 'difference', 'percent'}; percent önceki dönem
    sıfırsa None olur. Rakamların hepsi araçların Python hesabından gelir.
    """
    if tool not in METRICS:
        return {'status': 'unavailable', 'rows': [], 'notes': [],
                'text': 'Bu ölçü için iki dönemin farkı hesaplanmıyor; iki dönemin sonuçları ayrı ayrı gösterildi.'}
    name, read = METRICS[tool]
    now, before = read(current) if current.get('status') in ('ok', 'partial') else {}, \
        read(previous) if previous.get('status') in ('ok', 'partial') else {}
    now_label, before_label = _label(current_period), _label(previous_period)
    if not now or not before:
        missing = before_label if now else now_label
        return {'status': 'unavailable', 'rows': [], 'notes': [],
                'text': f'{missing} için {name.lower()} hesaplanamadığından fark hesaplanmadı.'}
    rows = []
    for unit in sorted(now.keys() & before.keys()):
        difference = now[unit] - before[unit]
        percent = difference / before[unit] * 100 if before[unit] else None
        rows.append({'unit': unit, 'current': now[unit], 'previous': before[unit],
                     'difference': difference, 'percent': percent})
    if not rows:
        return {'status': 'unavailable', 'rows': [], 'notes': [],
                'text': 'İki dönemin para birimleri farklı olduğu için fark hesaplanmadı.'}

    lines = [f'Karşılaştırma ({name}): {now_label} ile {before_label}.']
    for row in rows:
        unit = row['unit']
        line = f'{now_label}: {_value(row["current"], unit)}; {before_label}: {_value(row["previous"], unit)}. '
        if row['difference'] == 0:
            line += 'Değişim yok.'
        else:
            direction = 'arttı' if row['difference'] > 0 else 'azaldı'
            line += f'Fark: {_value(abs(row["difference"]), unit)} {direction}'
            if row['percent'] is not None:
                line += f' (%{_number(abs(row["percent"]))})'
            line += '.' if row['percent'] is not None else '; önceki dönem sıfır olduğu için yüzde hesaplanmadı.'
        lines.append(line)
    notes = []
    if (now.keys() ^ before.keys()):
        notes.append('Yalnızca iki dönemde de bulunan para birimleri karşılaştırıldı.')
    now_days, before_days = _days(current_period), _days(previous_period)
    both_full_months = current_period.get('rule') == previous_period.get('rule') == 'complete_month'
    if now_days != before_days and not both_full_months:  # 31 günlük Ekim ile 30 günlük Eylül adil bir karşılaştırma
        notes.append(f'Dönemlerin gün sayısı farklı ({now_days} gün / {before_days} gün); '
                     'fark bu yüzden yanıltıcı olabilir. İstersen eşit uzunlukta dönemleri karşılaştırayım '
                     '(örneğin bu ayın bugüne kadarki günlerini geçen ayın aynı günleriyle).')
    return {'status': 'ok', 'rows': rows, 'notes': notes, 'text': '\n'.join(lines + ['Not: ' + n for n in notes])}
