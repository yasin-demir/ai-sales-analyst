"""Trendyol iade Excel'ini satış dosyasına gerek kalmadan okur."""
from collections import Counter
from datetime import date, datetime
from pathlib import Path

from .answer_details import offer_details
from .date_text import period_words, table_date
from .importing import ImportConfig, normalized, parse_number, read_input
from .sales_assistant import _aligned_table


# Kılavuzun Excel örneğinde görünen başlıklar tarihlerin anlamını belirler.
EVENT_HEADERS = {
    'received': 'İade Satıcıya Teslim Edilme Tarihi',
    'requested': 'İade Talep Tarihi',
}


def _excel_day(value):
    """Excel tarih hücresini veya Trendyol tarih metnini takvim gününe çevir."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    for format_string in ('%d.%m.%Y %H:%M:%S', '%d.%m.%Y %H:%M', '%d.%m.%Y', '%Y-%m-%d'):
        try:
            return datetime.strptime(text, format_string).date()
        except ValueError:
            continue
    raise ValueError('İade tarihi okunamadı.')


def _quantity(value, config):
    """Doğrulanabilen adet değerini kullan; eksik adedi satır sayısından çıkarma."""
    try:
        number = parse_number(value, config)
    except ValueError:
        return None
    return int(number) if number > 0 and number.is_integer() else None


def trendyol_returns_answer(path, period, event, *, offer_daily=True):
    """İade Excel'inde seçilen aya ait teslimleri veya talepleri barkoda göre özetle."""
    path = Path(path)
    result = {'status': 'unavailable', 'period': period, 'date_basis': event,
              'source': path.name, 'products': [], 'source_rows': []}
    if path.suffix.lower() != '.xlsx':
        return {**result, 'text': 'Trendyol iade raporunu .xlsx olarak yüklemelisin.'}

    config = ImportConfig()
    raw = read_input(path, config)
    event_header = EVENT_HEADERS[event]
    columns = _column_index(raw)
    try:
        line_id = _find_column(columns, LINE_ID_HEADERS)
    except ValueError as exc:
        return {**result, 'text': str(exc)}
    required = ('Barkod', 'Sipariş Numarası', event_header)
    missing = [header for header in required if normalized(header) not in columns]
    if missing:
        return {**result, 'text': 'İade Excel’inde gerekli sütunlar bulunamadı: ' + ', '.join(missing) + '.'}
    used = (*required, 'Ürün Adı', 'İade Adedi', 'Sipariş Tarihi')
    ambiguous = [header for header in used if len(columns.get(normalized(header), [])) > 1]
    if ambiguous:
        return {**result, 'text': 'İade Excel’inde ayırt edilemeyen sütunlar var: ' + ', '.join(ambiguous) + '.'}
    labels = {header: columns[normalized(header)][0] for header in used if normalized(header) in columns}
    start, end = (date.fromisoformat(period[key]) for key in ('start', 'end'))

    result['has_return_quantity'] = 'İade Adedi' in labels
    duplicates = raw.duplicated(keep=False)
    records, invalid_rows = [], []
    for index, row in raw.iterrows():
        record_number = int(index) + 1
        event_value = row[labels[event_header]]
        if not str(event_value).strip():
            # Boş teslim tarihi olan talep teslim alınmış olarak gösterilemez.
            continue
        try:
            event_day = _excel_day(event_value)
        except ValueError:
            invalid_rows.append(record_number)
            continue
        if not start <= event_day <= end:
            continue
        barcode = str(row[labels['Barkod']]).strip()
        if not barcode:
            invalid_rows.append(record_number)
            continue
        order = str(row[labels['Sipariş Numarası']]).strip()
        product = str(row[labels['Ürün Adı']]).strip() if 'Ürün Adı' in labels else ''
        quantity = _quantity(row[labels['İade Adedi']], config) if 'İade Adedi' in labels else None
        record = {'record': record_number, 'date': event_day.isoformat(), 'product_id': barcode,
                  'product': product or None, 'order_id': order or None, 'quantity': quantity}
        if line_id and str(row[line_id]).strip():
            record['order_line_id'] = str(row[line_id]).strip()
        if 'Sipariş Tarihi' in labels:
            try:
                record['original_sale_date'] = _excel_day(row[labels['Sipariş Tarihi']]).isoformat()
            except ValueError:
                pass
        if duplicates.at[index]:
            record['duplicate_source_row'] = True
        records.append(record)

    bounds = period_words(start, end)
    event_label = 'satıcıya ulaşan iadeler' if event == 'received' else 'açılan iade talepleri'
    notes = []
    if invalid_rows:
        notes.append(f'{len(invalid_rows)} kayıtta tarih veya barkod okunamadı. Özet bu kayıtları içermiyor.')
    if not records:
        text = '\n'.join([f'{bounds} döneminde dosyada {event_label} için kayıt bulunamadı.', *notes])
        return {**result, 'status': 'partial' if invalid_rows else 'ok',
                'invalid_source_rows': invalid_rows, 'text': text}

    by_product = {}
    for record in records:
        by_product.setdefault(record['product_id'], []).append(record)
    products = []
    for barcode, rows in by_product.items():
        names = {row['product'] for row in rows if row['product']}
        name = next(iter(names)) if len(names) == 1 else None
        quantities = [row['quantity'] for row in rows]
        products.append({'product_id': barcode, 'product': name, 'records': len(rows),
                         'quantity': sum(quantities) if None not in quantities else None})
    quantity_available = all(product['quantity'] is not None for product in products)
    ranking = 'quantity' if quantity_available else 'records'
    products.sort(key=lambda row: (-row[ranking], row['product_id']))

    has_quantity = any(row['quantity'] is not None for row in products)
    product_table = [('Ürün / barkod', 'İade kaydı', 'Adet') if has_quantity else ('Ürün / barkod', 'İade kaydı')]
    for product in products:
        label = product['product_id']
        if product['product']:
            label = f"{product['product']} ({label})"
        cells = (label, str(product['records']))
        if has_quantity:
            cells += (str(product['quantity']) if product['quantity'] is not None else '—',)
        product_table.append(cells)

    evidence = [('Dosya kaydı', 'Teslim tarihi' if event == 'received' else 'Talep tarihi', 'Sipariş no', 'Barkod')]
    for row in records[:5]:
        evidence.append((str(row['record']), table_date(row['date']), row['order_id'] or '—', row['product_id']))
    summary = f"Bu dönemde {event_label} için dosyada {len(records)} kayıt var. "
    summary += (f"Bu kayıtlar {products[0]['product_id']} barkodlu ürüne ait." if len(products) == 1
                else f'Bu kayıtlar {len(products)} farklı barkoda ait.')
    leaders = [row for row in products if row[ranking] == products[0][ranking]]
    measure = 'adet' if quantity_available else 'kayıt'
    if len(products) > 1:
        if len(leaders) == 1:
            label = leaders[0]['product'] or leaders[0]['product_id']
            summary += f" En çok iade {label} ürününde ({leaders[0][ranking]} {measure})."
        else:
            summary += f" En yüksek iade sayısında {len(leaders)} ürün eşit ({leaders[0][ranking]} {measure})."
    summary += f" Ürünler {'iade adedine' if quantity_available else 'iade kaydı sayısına'} göre sıralandı."
    lines = [bounds, '', summary, '', *_aligned_table(product_table), '',
             'Dayanak olan dosya kayıtları', *_aligned_table(evidence)]
    if len(records) > len(evidence) - 1:
        lines.append(f'İlk {len(evidence) - 1} kayıt gösteriliyor.')
    if any(product['quantity'] is None for product in products):
        lines.append('Adedi dosyada belli olmayan iadeler kayıt olarak sayıldı.')
    lines.extend(notes)
    answer = {**result, 'status': 'partial' if invalid_rows else 'ok', 'ranking': ranking,
              'products': products, 'source_rows': records, 'invalid_source_rows': invalid_rows,
              'text': '\n'.join(lines)}
    days = Counter(row['date'] for row in records)
    if offer_daily and len(days) > 1:
        return offer_details(answer, 'İade kayıtlarının günlere dağılımını göstereyim mi?',
                             '\n'.join([f'{bounds} döneminde gün gün {event_label} kayıtları.',
                                        *_aligned_table([('Tarih', 'İade kaydı')] +
                                        [(table_date(day), str(count)) for day, count in sorted(days.items())])]),
                             'İade kayıtlarını gün gün göster', 'Gün gün göster', kind='event_days')
    return answer



# Kalem kimliği olan iki dosya doğrudan eşleşebilir; Excel çıktılarında anahtar genellikle sipariş ve barkoddur.
LINE_ID_HEADERS = ('Sipariş Kalem Kimliği', 'Sipariş Satır Kimliği', 'orderLineItemId')


def _column_index(frame):
    columns = {}
    for header in frame.columns:
        columns.setdefault(normalized(header), []).append(header)
    return columns


def _find_column(columns, names):
    found = [column for name in names for column in columns.get(normalized(name), [])]
    if len(found) > 1:
        raise ValueError('Ayırt edilemeyen sütunlar: ' + ', '.join(found) + '.')
    return found[0] if found else None


def read_trendyol_sales(path, *, for_rate=False):
    """Her iki analizin kullandığı satış kimliklerini ve sipariş tarihini oku."""
    path = Path(path)
    if path.suffix.lower() != '.xlsx':
        raise ValueError('Satış dosyasını .xlsx olarak yüklemelisin.')
    config = ImportConfig()
    sales = read_input(path, config)
    columns = _column_index(sales)
    required = {
        'Sipariş numarası': ('Sipariş No', 'Sipariş Numarası'),
        'Barkod': ('Barkod',),
        'Sipariş Tarihi': ('Sipariş Tarihi',),
    }
    if for_rate:
        required['Adet'] = ('Adet', 'Satış Adedi', 'Satılan Adet')
    labels = {field: _find_column(columns, aliases) for field, aliases in required.items()}
    line_id = _find_column(columns, LINE_ID_HEADERS)
    state = _find_column(columns, ('Durum', 'Sipariş Durumu')) if for_rate else None
    missing = [field for field, column in labels.items() if column is None]
    if missing:
        raise ValueError('Satış Excel’inde gerekli sütunlar bulunamadı: ' + ', '.join(missing) + '.')

    duplicates = sales.duplicated(keep=False) if for_rate else None
    sales_rows = []
    for index, row in sales.iterrows():
        sale = {'record': int(index) + 1, 'order_id': str(row[labels['Sipariş numarası']]).strip(),
                'product_id': str(row[labels['Barkod']]).strip(), 'date': row[labels['Sipariş Tarihi']],
                'line_id': str(row[line_id]).strip() if line_id else ''}
        if for_rate:
            sale['quantity'] = _quantity(row[labels['Adet']], config)
            sale['duplicate_source_row'] = bool(duplicates.at[index])
            sale['cancelled'] = state is not None and normalized(row[state]) in (
                'iptal', 'iptal edildi', 'iptal edilen', 'cancelled', 'canceled',
            )
        sales_rows.append(sale)
    return sales_rows, line_id is not None


def match_return_records(return_rows, sales_rows, has_line_id):
    """İade kayıtları için yalnızca tek ve tutarlı satış satırını kabul et."""
    by_order_product, by_line_id = {}, {}
    for sale in sales_rows:
        order, barcode = sale['order_id'], sale['product_id']
        if not order or not barcode:
            continue
        by_order_product.setdefault((order, barcode), []).append(sale)
        if sale['line_id']:
            by_line_id.setdefault(sale['line_id'], []).append(sale)

    matches = []
    for returned in return_rows:
        key = (returned['order_id'], returned['product_id'])
        record = {'return_record': returned['record'], 'return_date': returned['date'],
                  'order_id': key[0], 'barcode': key[1], 'sale_record': None, 'sale_date': None,
                  'status': 'not_found', 'candidate_records': []}
        identity = returned.get('order_line_id')
        if not key[0] and not (identity and has_line_id):
            record['status'] = 'missing_order'
        else:
            candidates = by_line_id.get(identity, []) if identity and has_line_id else by_order_product.get(key, [])
            record['candidate_records'] = [sale['record'] for sale in candidates]
            if len(candidates) > 1:
                record['status'] = 'ambiguous'
            elif candidates:
                sale = candidates[0]
                if sale['product_id'] != key[1] or (key[0] and sale['order_id'] != key[0]):
                    record['status'] = 'identity_conflict'
                else:
                    try:
                        sale_date = _excel_day(sale['date']).isoformat()
                    except ValueError:
                        record['status'] = 'invalid_sale_date'
                    else:
                        if sale_date > returned['date']:
                            record['status'] = 'date_conflict'
                        else:
                            record.update(status='matched', sale_record=sale['record'], sale_date=sale_date,
                                          order_id=sale['order_id'])
        matches.append(record)
    return matches


def match_trendyol_sales(returns, sales_path):
    """Her iade kaydının ait olduğu tek satış satırını, dosya dayanağıyla göster."""
    result = {'status': 'unavailable', 'period': returns['period'], 'date_basis': returns['date_basis'],
              'return_source': returns['source'], 'matches': []}
    if returns['status'] not in ('ok', 'partial'):
        return {**result, 'status': returns['status'], 'text': returns['text']}
    if not returns['source_rows']:
        return {**result, 'status': returns['status'], 'text': returns['text']}
    if sales_path is None:
        return {**result, 'text': (
            'Bu iadelerin hangi satışa ait olduğunu bulmak için satış Excel’i de gerekli. '
            'Komuta --sales-file ekleyip satış dosyanın yolunu verebilirsin.'
        )}

    result['sales_source'] = Path(sales_path).name
    try:
        sales, has_line_id = read_trendyol_sales(sales_path)
    except ValueError as exc:
        return {**result, 'text': str(exc)}
    matches = match_return_records(returns['source_rows'], sales, has_line_id)

    matched = sum(row['status'] == 'matched' for row in matches)
    ambiguous = sum(row['status'] == 'ambiguous' for row in matches)
    not_found = sum(row['status'] == 'not_found' for row in matches)
    summary = f"{len(matches)} iade kaydının {matched} tanesini satış Excel’indeki siparişlere bağladım."
    if ambiguous:
        summary += f' {ambiguous} kayıt için birden fazla satış satırı var.'
    if not_found:
        summary += f' {not_found} kayıt için satış bulunamadı.'
    other = len(matches) - matched - ambiguous - not_found
    if other:
        summary += f' {other} kayıtta sipariş bilgisi veya tarih doğrulanamadı.'
    date_label = 'Teslim tarihi' if returns['date_basis'] == 'received' else 'Talep tarihi'
    period = returns['period']
    bounds = period_words(period['start'], period['end'])
    basis = ('Dayanak: İade ve satış dosyalarını sipariş numarası ve barkodla, '
             'iki dosyada da kalem kimliği varsa kalem kimliğiyle karşılaştırdım.')
    lines = [bounds, '', summary, '', basis, *_matches_table(matches, date_label, limit=10),
             'Kayıt numaralarında Excel başlığı sayılmaz.']
    if len(matches) > 10:
        lines.append(f'İlk 10 kayıt gösteriliyor. JSON çıktısında {len(matches)} kaydın tamamı var.')
    if returns.get('invalid_source_rows'):
        lines.append(f"İade dosyasındaki {len(returns['invalid_source_rows'])} kayıt okunamadığı için hesaba girmedi.")
    answer = {**result, 'status': returns['status'], 'matches': matches, 'matched_count': matched,
              'text': '\n'.join(lines)}
    unresolved = [row for row in matches if row['status'] != 'matched']
    if unresolved:
        details = [f'{bounds} döneminde eşleşmeyen {len(unresolved)} iade kaydı.', basis,
                   *_matches_table(unresolved, date_label, limit=20)]
        if len(unresolved) > 20:
            details.append('İlk 20 kayıt gösteriliyor. Önceki eşleştirme çıktısında tüm kayıtlar yer alıyor.')
        return offer_details(answer, 'Eşleşmeyen kayıtları ve nedenlerini ayrı göstereyim mi?',
                             '\n'.join(details), 'Eşleşmeyen kayıtları göster', 'Eşleşmeyenleri göster',
                             kind='unmatched_returns')
    return answer


def _matches_table(matches, date_label, *, limit):
    table = [('Sipariş no', 'Barkod', 'Satış tarihi', date_label, 'Satış kaydı / aday', 'İade kaydı', 'Sonuç')]
    status_names = {'matched': 'Eşleşti', 'not_found': 'Satış bulunamadı',
                    'ambiguous': 'Birden fazla aday', 'missing_order': 'Sipariş no eksik',
                    'identity_conflict': 'Kimlik bilgileri uyuşmuyor',
                    'date_conflict': 'Satış tarihi iadeden sonra',
                    'invalid_sale_date': 'Satış tarihi okunamadı'}
    for row in matches[:limit]:
        sale_records = str(row['sale_record'] or '—')
        if row['status'] == 'ambiguous':
            candidates = row['candidate_records']
            sale_records = ', '.join(map(str, candidates[:3]))
            if len(candidates) > 3:
                sale_records += f' +{len(candidates) - 3}'
        table.append((row['order_id'] or '—', row['barcode'], table_date(row['sale_date']), table_date(row['return_date']),
                      sale_records, str(row['return_record']), status_names[row['status']]))
    return _aligned_table(table)
