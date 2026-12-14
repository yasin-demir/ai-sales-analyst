"""Siparişleri dosyanın doğrulanmış satır biçimine göre say."""
from dataclasses import replace
from math import isfinite
from pathlib import Path

import pandas as pd

from .answer_details import offer_details
from .date_text import period_words
from .importing import parse_number, parse_source_date, prepare, read_input
from .sales_assistant import _amount


def order_count_answer(path, config, period, *, one_row_per_order=False, count_column=None,
                       sales_total_per_order=False, allow_average=True):
    result = {'status': 'unavailable', 'period': period, 'order_count': None}
    if not config.mapping_reviewed or 'date' not in config.mapping:
        return {**result, 'text': 'Siparişleri saymak için dosya ayarlarında tarih sütununu eşleyip onayla.'}

    date_column = config.mapping['date']
    id_column = config.mapping.get('order_id')
    if count_column is not None:
        method, column = 'daily_totals', count_column
    elif one_row_per_order:
        method, column = 'order_rows', None
    elif id_column is not None:
        method, column = 'unique_order_ids', id_column
    else:
        return {**result, 'text': (
            'Bu dosyadan sipariş sayısını belirleyemiyorum. Varsa sipariş kimliği sütununu eşle veya '
            'sipariş listesini ya da günlük sipariş özetini yükle. '
            'Terminalde sipariş başına tek satır için --one-row-per-order, günlük özet için --order-count-column kullan.'
        )}

    raw = read_input(path, config)
    if date_column not in raw or (column is not None and column not in raw):
        return {**result, 'text': 'Sipariş sayımı için belirtilen tarih veya sipariş sütunu dosyada bulunamadı.'}

    days = []
    for record, value in enumerate(raw[date_column], start=1):
        try:
            days.append(parse_source_date(value, config.date_format).date().isoformat())
        except (ValueError, TypeError):
            return {**result, 'text': f'Dosyadaki {record}. kaydın tarihi okunamadı. Tarihi düzeltip yeniden dene.'}

    start, end = period['start'], period['end']
    dates = pd.Series(days, index=raw.index)
    in_period = dates.between(start, end)
    selected = raw.loc[in_period]
    if selected.empty:
        return {**result, 'text': f'{period_words(start, end)} dönemi için dosyada kayıt yok. Bu döneme ait dosyayı yükle.'}
    if method == 'daily_totals':
        if dates.loc[in_period].duplicated().any():
            return {**result, 'text': 'Günlük özette aynı tarihe ait birden fazla satır var. Her gün için tek toplam içeren raporu yükle.'}
        counts = {}
        for index, value in selected[column].items():
            try:
                number = parse_number(value, config)
                if number < 0 or not number.is_integer():
                    raise ValueError('Expected a nonnegative whole number.')
            except ValueError:
                return {**result, 'text': f'Dosyadaki {index + 1}. kaydın sipariş sayısı sıfır veya pozitif bir tam sayı olmalı.'}
            counts[dates.at[index]] = int(number)
        count = sum(counts.values())
        explanation = 'Günlük sipariş sayıları toplandı.'
    elif method == 'order_rows':
        count = len(selected)
        counts = dates.loc[in_period].value_counts().to_dict()
        explanation = 'Her dosya satırı bir sipariş olarak sayıldı.'
    else:
        ids = selected[column].astype('string').str.strip()
        if (ids.isna() | ids.eq('')).any():
            return {**result, 'text': 'Bu dönemde sipariş kimliği boş olan satırlar var. Kesin sayı için kimlikleri tamamla.'}
        count = int(ids.nunique())
        first_rows = ids.drop_duplicates().index
        counts = dates.loc[first_rows].value_counts().to_dict() if not (
            dates.loc[in_period].groupby(ids).nunique().gt(1).any()) else {}
        explanation = 'Tekrarlanan sipariş kimlikleri bir kez sayıldı.'

    lines = [f'{period_words(start, end)} döneminde dosyada {count} sipariş görünüyor.',
             f'Dayanak: {Path(path).name} dosyasında “{date_column}” sütununa göre {len(selected)} kayıt seçildi.',
             f'“{column}” sütunu kullanıldı. {explanation}' if column else explanation]
    if counts and count:
        busiest = max(counts.values())
        leaders = [day for day, volume in counts.items() if volume == busiest]
        if len(leaders) == 1 and len(counts) > 1:
            lines.append(f'Yorum: En çok sipariş {leaders[0]} tarihinde alındı ({busiest} sipariş).')
        elif len(counts) > 1:
            # Eskiden "Dosyada 7 farklı günde sipariş görünüyor" yazıyordu: 7 günlük dönem için bilgi değil.
            lines.append(f'Yorum: En çok sipariş {len(leaders)} günde eşit ({busiest} sipariş).')
    answer = {**result, 'status': 'ok', 'order_count': count, 'method': method, 'text': '\n'.join(lines)}
    average = (_order_average(selected, config, period, count, method, counts, dates, sales_total_per_order)
               if allow_average and count else None)
    if average:
        answer['order_average'] = average
        return offer_details(answer, 'Sipariş başına ortalama satış tutarına bakalım mı?', average['text'],
                             'Sipariş başına ortalamayı göster', 'Sipariş başına ortalama ne kadar',
                             kind='order_average')
    return answer


def _order_average(selected, config, period, count, method, counts, dates, sales_total_per_order):
    sales_mapping = {key: value for key, value in config.mapping.items() if key in ('sales', 'currency')}
    if 'sales' not in sales_mapping or set(sales_mapping.values()) - set(selected):
        return None
    quality = prepare(selected, replace(config, mapping=sales_mapping, invalid_rows='stop'))
    if quality['status'] != 'ready':
        return None
    frame = quality['frame']
    if 'currency' in frame and frame.currency.nunique() != 1:
        return None
    if method == 'daily_totals':
        row_counts = dates.loc[selected.index].map(counts).reset_index(drop=True)
        if sales_total_per_order or frame.sales.loc[row_counts.eq(0)].ne(0).any():
            return None
    elif sales_total_per_order and method != 'order_rows':
        ids = selected[config.mapping['order_id']].astype('string').str.strip().reset_index(drop=True)
        if not counts or frame.sales.groupby(ids).nunique().gt(1).any():
            return None
        frame = frame.loc[~ids.duplicated()]
    currency = frame.currency.iloc[0] if 'currency' in frame else config.currency
    unit = 'TL' if currency == 'TRY' else currency or 'dosya birimi'
    sales = float(frame.sales.sum())
    if not isfinite(sales):
        return None
    value = sales / count
    text = (f'{period_words(period["start"], period["end"])} döneminde sipariş başına ortalama satışın {_amount(value, unit)}.\n'
            f'Dayanak: Aynı dosya ve dönemde {_amount(sales, unit)} satış tutarını {count} siparişe böldüm.')
    return {'currency': currency, 'sales': sales, 'orders': count, 'amount': value, 'text': text}


def average_order_value_answer(counts):
    average = counts.get('order_average')
    if average:
        return {'status': 'ok', 'period': counts['period'], 'order_average': average, 'text': average['text']}
    return {'status': 'unavailable', 'period': counts['period'], 'text': (
        'Sipariş başına ortalama için aynı döneme ait, aynı kapsamda geçerli satış tutarı ve sipariş sayısı gerekli. '
        'Dosyanın satış eşlemesini ve para birimini kontrol et.' if counts['status'] == 'ok' else counts['text']
    )}
