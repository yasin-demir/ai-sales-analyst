"""Seçilen aydaki satışların teslim edilmiş iadelerini hesaplar."""
from collections import Counter
from pathlib import Path

from .answer_details import offer_details
from .date_text import day_words, period_words, table_date
from .sales_assistant import _aligned_table, _number
from .trendyol_returns import _excel_day, match_return_records, read_trendyol_sales, trendyol_returns_answer


def trendyol_return_rate(path, sales_file, sale_period, reference_date):
    """Satış dönemini sabit tut ve hesap gününe kadar gelen eşleşmiş iadeleri say."""
    as_of = reference_date.isoformat()
    start, end = sale_period['start'], sale_period['end']
    result = {'status': 'unavailable', 'period': sale_period, 'date_basis': 'received', 'as_of': as_of,
              'return_source': Path(path).name, 'products': []}
    if sales_file is None:
        return {**result, 'text': 'İade oranı için satış Excel’i de gerekli. Dosyayı --sales-file ile verebilirsin.'}
    result['sales_source'] = Path(sales_file).name
    try:
        sales, has_line_ids = read_trendyol_sales(sales_file, for_rate=True)
    except ValueError as exc:
        return {**result, 'text': str(exc)}

    cohort = {}
    sales_by_number = {}
    missing_sales, unknown_dates, duplicate_sales = [], [], []
    line_id_counts = Counter(sale['line_id'] for sale in sales if sale['line_id'] and not sale['cancelled'])
    cancelled_count = 0
    for sale in sales:
        number = sale['record']
        try:
            sale_day = _excel_day(sale['date']).isoformat()
        except ValueError:
            if not sale['cancelled']:
                unknown_dates.append(number)
            continue
        sales_by_number[number] = {**sale, 'date': sale_day}
        if not start <= sale_day <= end:
            continue
        if sale['cancelled']:
            cancelled_count += 1
        elif sale['duplicate_source_row'] or (sale['line_id'] and line_id_counts[sale['line_id']] > 1):
            duplicate_sales.append(number)
        elif not sale['order_id'] or not sale['product_id'] or sale['quantity'] is None:
            missing_sales.append(number)
        else:
            cohort[number] = sales_by_number[number]

    if unknown_dates or missing_sales:
        return {**result, 'invalid_sales_dates': unknown_dates, 'incomplete_sales': missing_sales,
                'text': ('Satış Excel’inde tarihi okunamayan veya seçilen ayda sipariş, barkod ya da adedi '
                         'eksik satırlar var. Bu satırlar tamamlanınca iade oranı hesaplanabilir.')}
    if duplicate_sales:
        return {**result, 'duplicate_sales': duplicate_sales,
                'text': 'Seçilen ayda yinelenen satış kayıtları var. Satış adedi doğrulanınca iade oranı hesaplanabilir.'}
    if not cohort:
        return {**result, 'status': 'insufficient_data', 'text': f'{period_words(start, end)} döneminde geçerli satış bulunamadı.'}

    # Mart satışının Nisan teslimini de saymak için iade aralığı hesap gününe kadar açık kalır.
    returns = trendyol_returns_answer(path, {'start': start, 'end': as_of}, 'received', offer_daily=False)
    if returns['status'] == 'unavailable':
        return {**result, 'text': returns['text']}
    if not returns['has_return_quantity']:
        return {**result, 'text': 'İade oranı için iade Excel’inde İade Adedi sütunu gerekli.'}
    if returns['invalid_source_rows']:
        return {**result, 'invalid_returns': returns['invalid_source_rows'],
                'text': 'İade dosyasındaki bazı teslim tarihleri veya barkodlar okunamadı. Kesin iade oranı hesaplanamadı.'}

    return_rows = returns['source_rows']
    matched = match_return_records(return_rows, sales, has_line_ids)
    unresolved, included = [], []
    returned_per_sale = Counter()
    for returned, match in zip(return_rows, matched):
        original_date = returned.get('original_sale_date')
        if match['status'] != 'matched':
            # Özgün tarihi kapsam dışında ve adayları da farklı aydaysa bu iade oranı etkilemez.
            if (original_date and not start <= original_date <= end
                    and all(number in sales_by_number and number not in cohort
                            for number in match['candidate_records'])):
                continue
            unresolved.append({'return_record': returned['record'], 'reason': match['status']})
            continue

        number = match['sale_record']
        sale_in_period = start <= match['sale_date'] <= end
        if original_date and original_date != match['sale_date']:
            if sale_in_period or start <= original_date <= end:
                unresolved.append({'return_record': returned['record'], 'reason': 'sale_date_mismatch'})
            continue
        if not sale_in_period:
            continue
        if number not in cohort:
            unresolved.append({'return_record': returned['record'], 'reason': 'cancelled_sale'})
        elif returned.get('duplicate_source_row'):
            unresolved.append({'return_record': returned['record'], 'reason': 'duplicate_return'})
        elif returned['quantity'] is None:
            unresolved.append({'return_record': returned['record'], 'reason': 'missing_return_quantity'})
        else:
            returned_per_sale[number] += returned['quantity']
            included.append({**match, 'quantity': returned['quantity']})

    excess = [number for number, quantity in returned_per_sale.items() if quantity > cohort[number]['quantity']]
    if unresolved or excess:
        notes = []
        if unresolved:
            messages = {
                'missing_return_quantity': 'iade adedi eksik',
                'duplicate_return': 'iade dosyasında aynı kayıt tekrarlanıyor',
                'cancelled_sale': 'iade iptal edilmiş bir satışa bağlı',
                'sale_date_mismatch': 'iki dosyadaki satış tarihleri uyuşmuyor',
            }
            for reason, count in Counter(row['reason'] for row in unresolved).items():
                notes.append(f"{count} iade kaydı için {messages.get(reason, 'özgün satış tek ve tutarlı biçimde doğrulanamadı')}.")
        if excess:
            notes.append(f'{len(excess)} satış kaydında iade adedi satılan adedi aşıyor.')
        return {**result, 'unresolved_returns': unresolved, 'excess_sales': excess,
                'text': '\n'.join(['İade oranını hesaplayamadım.', *notes])}

    sold_by_product, returned_by_product = Counter(), Counter()
    for number, sale in cohort.items():
        barcode = sale['product_id']
        sold_by_product[barcode] += sale['quantity']
        returned_by_product[barcode] += returned_per_sale[number]
    products = [
        {'product_id': barcode, 'sold': sold, 'returned': returned_by_product[barcode],
         'rate_percent': returned_by_product[barcode] / sold * 100}
        for barcode, sold in sold_by_product.items()
    ]
    products.sort(key=lambda row: (-row['returned'], -row['rate_percent'], row['product_id']))
    total_sold, total_returned = sum(sold_by_product.values()), sum(returned_per_sale.values())
    rate = total_returned / total_sold * 100
    table = [('Ürün / barkod', 'Satılan adet', 'İade edilen adet', 'İade oranı')]
    table.extend((row['product_id'], str(row['sold']), str(row['returned']), _format_rate(row['rate_percent']))
                 for row in products)
    lines = [
        f'Satış dönemi: {period_words(start, end)}',
        f'Dosyalara göre {period_words(start, end)} döneminde sattığın {total_sold} üründen {total_returned} adedi '
        f'{day_words(as_of)} tarihine kadar sana geri ulaştı. İade oranı {_format_rate(rate)}.',
        'Dayanak: Satış ve iade Excel’lerinde eşleşen, satıcıya ulaşmış iade adetlerini dönemin satış adedine böldüm.',
    ]
    if total_returned:
        lead = products[0]
        volume_leaders = [row for row in products if row['returned'] == lead['returned']]
        if len(volume_leaders) == 1:
            lines.append(f'Yorum: En çok iade {lead["product_id"]} barkodunda '
                         f'({lead["returned"]}/{lead["sold"]} adet, {_format_rate(lead["rate_percent"])}).')
        else:
            lines.append(f'Yorum: En yüksek iade adedinde {len(volume_leaders)} ürün eşit ({lead["returned"]} adet).')
        rate_lead = max(products, key=lambda row: row['rate_percent'])
        if rate_lead['rate_percent'] > lead['rate_percent']:
            lines.append(f'En yüksek oran {rate_lead["product_id"]} barkodunda '
                         f'({rate_lead["returned"]}/{rate_lead["sold"]} adet, {_format_rate(rate_lead["rate_percent"])}).')
    lines.extend(['', *_aligned_table(table)])
    if cancelled_count:
        lines.append(f'Satış tablosundaki {cancelled_count} iptal kaydı hesaba katılmadı.')
    if included:
        lines.extend(['', 'Hesabın dayanağı', *_return_evidence(included[:5])])
        if len(included) > 5:
            lines.append(f'{len(included)} eşleşmenin ilk 5’i gösteriliyor.')
    answer = {**result, 'status': 'ok', 'products': products, 'sold': total_sold,
              'returned': total_returned, 'rate_percent': rate, 'source_rows': included,
              'text': '\n'.join(lines)}
    if total_returned:
        focus = {row['product_id'] for row in volume_leaders}
        matches = [row for row in included if row['barcode'] in focus]
        details = [f'{period_words(start, end)} satışlarından {day_words(as_of)} tarihine kadar en çok iade görülen ürünlerin kayıtları.',
                   f'Dayanak: {len(matches)} eşleşmiş iade kaydı.', *_return_evidence(matches[:20])]
        if len(matches) > 20:
            details.append('İlk 20 kayıt gösteriliyor.')
        return offer_details(answer, 'En çok iade gelen ürünlerin bağlı siparişlerini göstereyim mi?',
                             '\n'.join(details), 'Bağlı siparişleri göster', 'En çok iade gelen ürünlerin siparişlerini göster',
                             kind='return_orders')
    return answer


def _return_evidence(rows):
    headers = ('Barkod', 'İade kaydı', 'Satış kaydı', 'Sipariş no', 'Satış tarihi', 'Teslim tarihi', 'İade adedi')
    return _aligned_table([headers] + [
        (row['barcode'], str(row['return_record']), str(row['sale_record']), row['order_id'],
         table_date(row['sale_date']), table_date(row['return_date']), str(row['quantity'])) for row in rows
    ])


def _format_rate(value):
    return '%' + _number(value).removesuffix(',00')
