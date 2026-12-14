"""Aylık satış adetlerini ve aynı kayıtlardan takip tablolarını hesapla."""
from collections import defaultdict
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

from .date_text import period_words, table_date
from .importing import prepare, read_input
from .questions import apply_filters
from .returns import _returned_rows, _validate_rule
from .sales_assistant import _MONTHS, _aligned_table


def _display_count(count):
    return f'{count:,}'.replace(',', '.')


def _display_percent(value):
    return f'%{value:.1f}'.removesuffix('.0').replace('.', ',')


def _display_period(period, *, show_year=False):
    start, end = (date.fromisoformat(period[key]) for key in ('start', 'end'))
    if (start.year, start.month) != (end.year, end.month):
        return f'{start.day} {_MONTHS[start.month - 1]} {start.year} – {end.day} {_MONTHS[end.month - 1]} {end.year}'
    days = str(start.day) if start == end else f'{start.day}–{end.day}'
    year = f' {start.year}' if show_year else ''
    return f'{days} {_MONTHS[end.month - 1]}{year}'


def _count_rows(rows, *group_by, net_known):
    totals = defaultdict(lambda: {'gross_quantity': 0, 'returned_quantity': 0})
    columns = [*group_by, 'quantity', 'returned_quantity']
    for *group, quantity, returned in rows[columns].itertuples(index=False, name=None):
        key = tuple(group)
        totals[key]['gross_quantity'] += int(quantity)
        totals[key]['returned_quantity'] += returned
    return [{**dict(zip(group_by, key)), 'gross_quantity': counts['gross_quantity'],
             'returned_quantity': counts['returned_quantity'] if net_known else None,
             'net_quantity': counts['gross_quantity'] - counts['returned_quantity'] if net_known else None}
            for key, counts in totals.items()]


def _link_returns(sales, returns, product_key):
    """İadeyi yalnızca dosyada doğrulanabilen özgün satış gününe bağla."""
    if returns.empty:
        return {}
    if product_key is None or 'order_id' not in sales or returns[['order_id', product_key]].isna().any().any():
        return None
    keys = ['order_id', product_key]
    sales_groups = sales.groupby(keys, sort=False)
    linked = {}
    for key, movements in returns.groupby(keys):
        try:
            original = sales_groups.get_group(key)
        except KeyError:
            return None
        returned_count = sum(map(int, movements.quantity.abs()))
        if (original.date.dt.normalize().nunique() != 1 or original.date.min() > movements.date.min()
                or returned_count > sum(map(int, original.quantity))):
            return None
        # Aynı gün ve üründeki satış kalemleri günlük ve ürün toplamında aynı gruba düşer.
        linked[original.index[0]] = returned_count
    return linked


def _period_totals(sales, returns, period, *, returns_defined, period_complete):
    selected = apply_filters(sales, period)
    current_returns = apply_filters(returns, period)
    product_key = next((key for key in ('product_id', 'product') if key in selected
                        and selected[key].notna().all()), None)
    linked = _link_returns(apply_filters(sales, {'end': period['end']}), current_returns, product_key) if (
        period_complete and not current_returns.empty
    ) else {}
    net_known = period_complete and linked is not None and (returns_defined or not current_returns.empty)
    selected['returned_quantity'] = [linked.get(index, 0) if net_known else 0 for index in selected.index]
    gross = sum(map(int, selected.quantity))
    returned = sum(map(int, selected.returned_quantity)) if net_known else None
    return selected, product_key, gross, returned, not current_returns.empty


def _previous_month_comparison(frame, sales, returns, period, *, returns_defined, unknown_status, net_known,
                               completed_month):
    month_start, end = (date.fromisoformat(period[key]) for key in ('start', 'end'))
    if month_start.day != 1 or end.replace(day=1) != month_start or month_start == date.min:
        return None, None
    previous_last = month_start - timedelta(days=1)
    days = min(end.day, previous_last.day)
    current = period if completed_month else {'start': period['start'], 'end': end.replace(day=days).isoformat()}
    previous_end = previous_last if completed_month else previous_last.replace(day=days)
    previous = {'start': previous_last.replace(day=1).isoformat(), 'end': previous_end.isoformat()}

    scopes = [(bounds, apply_filters(frame, bounds)) for bounds in (previous, current)]
    if scopes[0][1].empty:
        previous_name = _MONTHS[previous_last.month - 1]
        return None, f'Dosyada {previous_name} {previous_last.year} için satış kaydı görünmüyor.'
    if (frame.date.min().date().isoformat() > previous['start']
            or frame.date.max().date().isoformat() < current['end']):
        return None, 'Dosyanın tarih aralığı iki ayın tamamını karşılaştırmaya yetmiyor.'
    totals = []
    for bounds, period_rows in scopes:
        if period_rows.empty or not period_rows.index.intersection(unknown_status).empty:
            return None, 'Kayıtlar iki ayı güvenilir biçimde karşılaştırmaya yetmiyor.'
        _, _, gross, returned, _ = _period_totals(sales, returns, bounds, returns_defined=returns_defined,
                                                 period_complete=True)
        if (returned is not None) != net_known:
            return None, 'İade hesabı iki ayda aynı biçimde doğrulanamadığı için adet farkı hesaplanmadı.'
        totals.append(gross - returned if net_known else gross)
    before, after = totals
    change = after - before
    return {'previous_period': previous, 'current_period': current, 'basis': 'net' if net_known else 'gross',
            'previous_quantity': before, 'current_quantity': after, 'change_quantity': change,
            'change_percent': 100 * change / before if before else None}, None


def _comparison_text(comparison, period, *, completed_month):
    previous, current = comparison['previous_period'], comparison['current_period']
    show_year = previous['start'][:4] != current['start'][:4]
    previous_label = _display_period(previous, show_year=show_year)
    current_label = _display_period(current, show_year=show_year)
    basis = 'iadeler sonrası' if comparison['basis'] == 'net' else 'brüt'
    before = _display_count(comparison['previous_quantity'])
    after = _display_count(comparison['current_quantity'])
    change = comparison['change_quantity']
    if change == 0:
        return f'{current_label} ve {previous_label} dönemlerinde {basis} satış adedin aynıydı ({after} adet).'
    direction = 'fazla' if change > 0 else 'az'
    verb = 'artış' if change > 0 else 'düşüş'
    percent = comparison['change_percent']
    percent_text = f' ({_display_percent(abs(percent))} {verb})' if percent is not None else ''
    difference = _display_count(abs(change))
    if completed_month:
        return (f'{previous_label} döneminde {basis} {before} adet sattın. '
                f'{current_label} döneminde {difference} adet daha {direction} sattın{percent_text}.')
    baseline = f'Geçen ayın karşılık gelen döneminde ({previous_label}) {basis} {before} adet sattın. '
    if current == period:
        return f'{baseline}Bu ay {difference} adet daha {direction} sattın{percent_text}.'
    return (f'{baseline}{current_label} döneminde {basis} {after} adet sattın. '
            f'Eşit uzunluktaki dönemlerde {difference} adet daha {direction} sattın{percent_text}.')


def period_quantity_answer(path, config, period, *, returns_rule=None, completed_month=False):
    start, end = period['start'], period['end']
    result = {'status': 'unavailable', 'period': period, 'sales_quantity': None}
    if completed_month:
        result['period_rule'] = 'last_complete_month'
    if not config.mapping_reviewed or not {'date', 'quantity'}.issubset(config.mapping):
        return {**result, 'text': 'Satış adedini hesaplamak için satış tarihi ve ürün adedi sütunlarını eşleyip onayla.'}

    rule = _validate_rule(returns_rule) if returns_rule is not None else None
    fields = {'date', 'quantity', 'product_id', 'product', 'order_id'}
    if rule and rule['method'] == 'all_rows':
        return {**result, 'text': 'Bütün satırları işlem olarak işaretleyen kural yerine satış kalemlerini içeren dosyayı kullan.'}
    if rule and rule['method'] == 'negative_sales':
        fields.add('sales')
        if 'sales' not in config.mapping:
            return {**result, 'text': 'Eksi tutarla işaretlenen işlemleri ayırmak için satış tutarı sütununu eşle.'}

    raw = read_input(path, config)
    required = {'date', 'quantity', 'sales'} & fields
    missing = {config.mapping[key] for key in required if config.mapping[key] not in raw}
    status_column = rule['column'] if rule and rule['method'] == 'status' else None
    if status_column is not None and status_column not in raw:
        missing.add(status_column)
    if missing:
        return {**result, 'text': 'Dosyada bulunamayan sütunlar ' + ', '.join(sorted(missing)) + '.'}

    mapping = {key: value for key, value in config.mapping.items() if key in fields and value in raw}
    quantity_config = replace(config, mapping=mapping, allow_returns=config.allow_returns or rule is not None)
    quality = prepare(raw, quantity_config, require_sales=False)
    excluded = quality['excluded_records']
    result['quality'] = {'issues': quality['issues'], 'excluded_records': excluded}
    if quality['status'] != 'ready':
        return {**result, 'text': 'Satış tarihi veya ürün adedi doğrulanamadı. Tarih biçimini ve adet değerlerini kontrol et.'}

    frame = quality['frame']
    period_rows = apply_filters(frame, period)
    if period_rows.empty:
        return {**result, 'text': f'{period_words(start, end)} dönemi için dosyada satış kaydı yok.'}
    through_end = apply_filters(frame, {'end': end})
    marked = through_end.iloc[0:0]
    cancelled = marked
    if rule:
        marked = through_end.loc[through_end.index.isin(_returned_rows(raw, frame, quality, rule).index)]
        if rule.get('event') == 'cancellation':
            cancelled, marked = marked, marked.iloc[0:0]
    unknown_status = through_end.index[:0]
    if status_column is not None:
        statuses = raw[status_column].astype('string').str.strip().reset_index(drop=True)
        statuses = statuses.drop(index=[number - 1 for number in excluded]).reset_index(drop=True)
        unknown_status = through_end.index.intersection(statuses.index[statuses.isna() | statuses.eq('')])
    active = through_end.drop(index=cancelled.index.union(unknown_status))
    signed_returns = active.quantity.lt(0)
    returned = active.loc[signed_returns | active.index.isin(marked.index)]
    sales = active.drop(index=returned.index)
    has_return_rule = rule is not None and rule.get('event', 'return') == 'return'
    # Eksik satırlar veya okunamayan durumlar iade toplamının eksiksizliğini doğrulamayı engeller.
    blank_status = len(period_rows.index.intersection(unknown_status))
    complete = not excluded and not blank_status
    selected, product_key, gross, returned_count, has_returns = _period_totals(
        sales, returned, period, returns_defined=has_return_rule, period_complete=complete,
    )
    net_known = returned_count is not None
    selected['date'] = selected.date.dt.strftime('%Y-%m-%d')
    total = gross - returned_count if net_known else gross
    scope = _display_period(period, show_year=True)
    prefix = '' if complete else 'Dosyadaki okunabilen kayıtlara göre '
    basis = 'brüt ' if has_returns and not net_known else ''
    summary = f'{prefix}{scope} döneminde {basis}{_display_count(gross)} adet ürün sattın.'
    if net_known:
        summary += (f' Bunların {_display_count(returned_count)} adedi iade edildi, geriye {_display_count(total)} adet kaldı.'
                    if returned_count else ' Bu satışlara bağlı iade kaydı görünmüyor.')
    lines = [summary]
    comparison_note = None
    if complete:
        comparison, comparison_note = _previous_month_comparison(
            frame, sales, returned, period, returns_defined=has_return_rule, unknown_status=unknown_status,
            net_known=net_known, completed_month=completed_month,
        )
        if comparison:
            result['previous_month_comparison'] = comparison
            lines.extend(['', _comparison_text(comparison, period, completed_month=completed_month)])

    notes = [f'Dayanak: {Path(path).name} dosyasındaki {_display_count(len(selected))} satış kalemini topladım.']
    if has_returns and not net_known:
        notes.append('İade kayıtlarının bu dönemin satışlarıyla eşleşmesi doğrulanamadı. Gösterilen adet brüt satıştır.')
    cancelled_count = len(period_rows.index.intersection(cancelled.index))
    if cancelled_count:
        notes.append(f'{cancelled_count} iptal kaydı satış hesabından çıkarıldı.')
    if blank_status:
        notes.append(f'İşlem durumu boş olan {blank_status} kayıt hesaba katılmadı.')
    if excluded:
        notes.append(f'Dosya ayarına göre okunamayan {len(excluded)} kayıt dışarıda bırakıldı.')
    if quality['duplicate_records_retained']:
        notes.append('Birebir tekrar eden satırlar dosyada yer aldığı gibi sayıldı.')

    result.update(status='partial' if excluded or blank_status else 'ok', sales_quantity=total,
                  gross_quantity=gross, returned_quantity=returned_count,
                  net_quantity=total if net_known else None, cancelled_records=cancelled_count)
    if not selected.empty:
        result['sales_units_by_day'] = sorted(_count_rows(selected, 'date', net_known=net_known), key=lambda row: row['date'])
        result['next_analysis'] = 'sales_units_by_day'
        if product_key:
            products = _count_rows(selected, product_key, net_known=net_known)
            daily_products = _count_rows(selected, 'date', product_key, net_known=net_known)
            ranking_field = 'net_quantity' if net_known else 'gross_quantity'
            products.sort(key=lambda row: (-row[ranking_field], row[product_key]))
            daily_products.sort(key=lambda row: (row['date'], -row[ranking_field], row[product_key]))
            names = {}
            if product_key == 'product_id' and 'product' in selected:
                names = selected.groupby(product_key)['product'].agg(lambda values: tuple(values.dropna().unique())).to_dict()
            for row in (*products, *daily_products):
                key = row[product_key]
                labels = names.get(key, ())
                row['label'] = f'{labels[0]} ({key})' if len(labels) == 1 else key
            result['sales_units_by_product'] = products
            result['sales_units_by_day_and_product'] = daily_products
            leader = products[0]
            leader_count = leader[ranking_field]
            if complete and leader_count > 0 and (len(products) == 1 or leader_count > products[1][ranking_field]):
                share = 100 * leader_count / total
                result['leading_product'] = {'label': leader['label'], 'quantity': leader_count, 'share_percent': share}
                if leader_count == total:
                    # Ürün filtresi varken "hepsi bu ürün" bilgi değil; filtresizken de dosyanın değil dönemin tamamı.
                    if not getattr(config, 'row_filters', None):
                        lines.extend(['', f'Bu dönemde satılan ürünlerin tamamı {leader["label"]}.'])
                else:
                    basis_text = 'İadeler sonrası' if net_known else 'Toplamda'
                    share_text = ('satış adedinin dörtte birini oluşturdu' if 4 * leader_count == total
                                  else f'satış adedindeki payı {_display_percent(share)} oldu')
                    lines.extend(['', f'En çok satılan ürün {leader["label"]}. {basis_text} '
                                      f'{_display_count(leader_count)} adetle {share_text}.'])
            elif completed_month and complete and leader_count > 0 and products[-1][ranking_field] == leader_count:
                if len(products) == 2:
                    items = f'{products[0]["label"]} ve {products[1]["label"]}'
                    lines.extend(['', f'Satış adedi iki ürüne eşit dağıldı. {items} için ürün başına '
                                      f'{_display_count(leader_count)} adet.'])
                else:
                    lines.extend(['', f'Satış adedi {len(products)} ürüne eşit dağıldı. Ürün başına '
                                      f'{_display_count(leader_count)} adet.'])
    if completed_month and comparison_note:
        lines.extend(['', comparison_note])
    lines.extend(['', *notes])
    if not selected.empty:
        lines.extend(['', _followup_prompt(result)])
    return {**result, 'text': '\n'.join(lines)}


def _followup_prompt(answer):
    if answer.get('sales_units_by_day_and_product'):
        month = 'Geçen ay' if answer.get('period_rule') == 'last_complete_month' else 'Bu ay'
        return (f'{month} hangi üründen kaç adet sattığını görmek için “ürünler”, '
                'hangi gün ne sattığını görmek için “günlük” yazabilirsin.')
    return 'Günlere göre satış adetlerini görmek için “günlük” yazabilirsin.'


def _quantity_table(rows, labels, *, net_known):
    headers = ('Brüt satış', 'İade', 'Net satış') if net_known else ('Satış adedi',)
    measures = ('gross_quantity', 'returned_quantity', 'net_quantity') if net_known else ('gross_quantity',)
    return _aligned_table([
        (*labels.values(), *headers),
        *(tuple(table_date(row[key]) if key == 'date' else row[key] for key in labels) + tuple(_display_count(row[key]) for key in measures) for row in rows),
    ])


def quantity_breakdown_answer(previous, *, by_product):
    period = previous['period']
    net_known = previous['net_quantity'] is not None
    lines = [f'{period_words(period["start"], period["end"])} için {"ürünlere" if by_product else "günlere"} göre satış adedi.',
             '']
    if by_product:
        lines.extend(_quantity_table(previous['sales_units_by_product'], {'label': 'Ürün'}, net_known=net_known))
    else:
        daily_products = previous.get('sales_units_by_day_and_product')
        if daily_products:
            lines.extend(_quantity_table(daily_products, {'date': 'Tarih', 'label': 'Ürün'}, net_known=net_known))
            lines.extend(['', 'Gün toplamları'])
        lines.extend(_quantity_table(previous['sales_units_by_day'], {'date': 'Tarih'}, net_known=net_known))
        if not daily_products:
            lines.append('Günlük ürün dökümü için dosyada ürün kodu veya ürün adı eşlenmiş olmalı.')
    if previous['status'] == 'partial':
        lines.append('Tablo, önceki cevaptaki okunabilen kayıtları kapsıyor.')
    lines.extend(['', _followup_prompt(previous)])
    return {**previous, 'followed_suggestion': True, 'text': '\n'.join(lines)}
