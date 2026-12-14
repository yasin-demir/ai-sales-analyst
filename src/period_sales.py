"""Seçilen takvim aralığının dosyadaki satış tutarını özetle."""
from dataclasses import replace
from datetime import date
from math import isfinite
from pathlib import Path

from .date_text import day_words, period_words, table_date
from .importing import prepare, read_input
from .questions import apply_filters, summarize_sales
from .returns import _returned_rows, _validate_rule
from .sales_assistant import _aligned_table, _amount


def _sales_amount(total):
    unit = total['currency']
    return _amount(total['amount'], 'TL' if unit == 'TRY' else unit or 'dosya birimi')


def period_sales_answer(path, config, period, *, sales_total_per_order=False, returns_rule=None):
    start, end = period['start'], period['end']
    result = {'status': 'unavailable', 'period': period, 'sales_totals': []}
    if not config.mapping_reviewed or not {'date', 'sales'}.issubset(config.mapping):
        return {**result, 'text': 'Satış toplamı için tarih ve satış tutarı sütunlarını eşleyip onayla.'}
    if sales_total_per_order and 'order_id' not in config.mapping:
        return {**result, 'text': 'Sipariş toplamını bir kez saymak için sipariş kimliği sütununu eşle.'}

    fields = {'date', 'sales', 'currency'}
    if sales_total_per_order:
        fields.add('order_id')
    sales_config = replace(config, mapping={key: value for key, value in config.mapping.items() if key in fields})
    raw = read_input(path, sales_config)
    missing = set(sales_config.mapping.values()) - set(raw.columns)
    if missing:
        return {**result, 'text': 'Eşlenen sütunlar dosyada bulunamadı: ' + ', '.join(sorted(missing))}
    quality = prepare(raw, sales_config)
    result['quality'] = {'issues': quality['issues'], 'excluded_records': quality['excluded_records']}
    if quality['status'] != 'ready':
        return {**result, 'text': 'Dosyadaki satış, tarih veya para birimi bilgileri doğrulanamadı. Eşlemeyi ve dosyayı kontrol et.'}

    frame = quality['frame']
    period_rows = apply_filters(frame, period)
    selected = period_rows
    if selected.empty:
        return {**result, 'text': f'{period_words(start, end)} dönemi için dosyada satış kaydı yok.'}

    cancelled_records = 0
    if returns_rule is not None:
        rule = _validate_rule(returns_rule)
        if rule.get('event') == 'cancellation':
            if rule['method'] != 'status' or rule['column'] not in raw:
                return {**result, 'text': 'Satıştan iptalleri ayırmak için dosyada bulunan durum sütununu iptal kuralında belirt.'}
            cancelled = selected.index.isin(_returned_rows(raw, frame, quality, rule).index)
            cancelled_records = int(cancelled.sum())
            if sales_total_per_order:
                cancelled_ids = set(selected.loc[cancelled, 'order_id'].dropna())
                if selected.loc[~cancelled, 'order_id'].isin(cancelled_ids).any():
                    return {**result, 'text': 'Bazı siparişlerde iptal edilen ve kalan kalemler birlikte. Güncel sipariş toplamı veya kalem tutarları gerekli.'}
            selected = selected.loc[~cancelled]

    if sales_total_per_order:
        if selected.order_id.isna().any():
            return {**result, 'text': 'Bu dönemde sipariş kimliği boş olan kayıtlar var.'}
        order_fields = ['date', 'sales'] + (['currency'] if 'currency' in frame else [])
        matching_orders = frame.loc[frame.order_id.isin(selected.order_id)]
        if matching_orders.groupby('order_id')[order_fields].nunique().gt(1).any().any():
            return {**result, 'text': 'Aynı siparişin tarih, tutar veya para birimi değerleri farklı. Kalem tutarlarını eşle veya sipariş başına tek toplam yükle.'}
        selected = selected.drop_duplicates('order_id')

    if selected.empty:
        units = period_rows.currency.unique() if 'currency' in period_rows else [config.currency]
        totals = [{'currency': unit, 'amount': 0} for unit in units]
    else:
        summary = summarize_sales(selected, unit=config.currency)
        totals = [{'currency': entry['units']['amount'] if 'currency' in selected or config.currency else None,
                   'amount': entry['metrics']['sales']} for entry in summary['results'] if entry['status'] == 'ok']
    if not totals or any(total['amount'] is None for total in totals):
        return {**result, 'text': 'Bu dönemin satış toplamı hesaplanamadı.'}

    amounts = ', '.join(map(_sales_amount, totals))
    lines = [f'{period_words(start, end)} döneminde dosyadaki toplam satışın {amounts}.', '',
             f'Dayanak: {Path(path).name} dosyasındaki “{config.mapping["sales"]}” sütununu '
             f'“{config.mapping["date"]}” tarihine göre filtreleyip topladım. Hesapta {len(selected)} kayıt var.']
    if sales_total_per_order:
        lines.append('Her siparişin toplam tutarı bir kez sayıldı.')
    if cancelled_records:
        lines.append(f'{cancelled_records} iptal kaydı hesaptan çıkarıldı.')
    if selected.sales.lt(0).any():
        lines.append('Eksi satış tutarları toplamı azalttı.')
    if quality['excluded_records']:
        lines.append(f'Dosya ayarına göre okunamayan {len(quality["excluded_records"])} kayıt dışarıda bırakıldı.')
    if quality['duplicate_records_retained'] and not sales_total_per_order:
        lines.append('Dosyada birebir tekrar eden kayıtlar var. Satır tutarları dosyada yer aldığı gibi toplandı.')
    groups = ['day'] + (['currency'] if 'currency' in selected else [])
    by_day = selected.assign(day=selected.date.dt.strftime('%Y-%m-%d')).groupby(groups, as_index=False).sales.sum()
    if not by_day.empty and all(map(isfinite, by_day.sales)):
        daily_sales = [{'date': row['day'], 'currency': row.get('currency', config.currency), 'amount': row['sales']}
                       for row in by_day.to_dict('records')]
        result.update(daily_sales=daily_sales, next_analysis='sales_by_day')
        day_count = by_day.day.nunique()
        if len(daily_sales) <= 3:
            lines.extend(['', *_daily_sales_table(daily_sales)])
        else:
            summary_table = [('Para birimi', 'Kayıt olan gün', 'Kayıtlı gün ortalaması', 'En yüksek günlük tutar')]
            for total in totals:
                unit = total['currency']
                rows = [row for row in daily_sales if row['currency'] == unit]
                if not rows:
                    continue
                highest = max(row['amount'] for row in rows)
                leaders = [row['date'] for row in rows if row['amount'] == highest]
                peak = table_date(leaders[0]) if len(leaders) == 1 else f'{len(leaders)} gün eşit'
                summary_table.append((('TL' if unit == 'TRY' else unit) or 'Dosya birimi', str(len(rows)),
                                      _sales_amount({**total, 'amount': total['amount'] / len(rows)}),
                                      f'{_sales_amount({**total, "amount": highest})} ({peak})'))
            lines.extend(['', *_aligned_table(summary_table)])
        if day_count == 1:
            # Tek günlük dönemde "hepsi o gün" bilgi değil. Eskiden "dosyadaki satışın tamamı" yazıyordu: yanlıştı.
            if period['start'] != period['end']:
                lines.extend(['', f'Yorum: Bu dönemdeki satışın tamamı {day_words(by_day.day.iloc[0])} tarihinde yapıldı.'])
        else:
            observation = f'Bu toplam, dosyada satış kaydı olan {day_count} farklı güne dayanıyor.'
            if len(totals) == 1:
                leaders = by_day.loc[by_day.sales.eq(by_day.sales.max()), 'day']
                if len(leaders) == 1:
                    leading = next(row for row in daily_sales if row['date'] == leaders.iloc[0])
                    observation += f' En yüksek günlük tutar {day_words(leading["date"])} tarihinde {_sales_amount(leading)}.'
                    average = totals[0]['amount'] / day_count
                    if average > 0 and leading['amount'] / average >= 1.2:
                        ratio = f'{leading["amount"] / average:.1f}'.replace('.', ',')
                        observation += f' Bu, kayıtlı gün ortalamasının {ratio} katı.'
            calendar_days = (date.fromisoformat(end) - date.fromisoformat(start)).days + 1
            if day_count < calendar_days and len(daily_sales) > 3:
                observation += ' Ortalama, dosyada satış kaydı bulunan günlerden hesaplandı.'
            lines.extend(['', 'Yorum: ' + observation])
        if len(daily_sales) > 3:
            lines.extend(['', 'Sonraki adım: Günlük tablonun tamamını göstereyim mi?'])
    return {**result, 'status': 'ok', 'sales_totals': totals, 'cancelled_records': cancelled_records,
            'text': '\n'.join(lines)}


def daily_sales_answer(previous):
    """Aynı dönemin onaylı satış kayıtlarından hesaplanan gün toplamlarını göster."""
    period, rows = previous['period'], previous['daily_sales']
    lines = [f'{period_words(period["start"], period["end"])} için gün gün satış tutarları.', '',
             'Dayanak: Önceki satış hesabındaki kayıtları satış tarihine göre grupladım.',
             *_daily_sales_table(rows)]
    return {'status': 'ok', 'period': period, 'daily_sales': rows, 'text': '\n'.join(lines)}


def _daily_sales_table(rows):
    return _aligned_table([('Tarih', 'Satış tutarı')] + [(table_date(row['date']), _sales_amount(row)) for row in rows])
