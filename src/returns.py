"""Onaylı dosya kuralıyla bir dönem içindeki iade hareketlerini özetler."""
import json
from pathlib import Path

from .importing import normalized, prepare, read_input
from .questions import AnalysisFilters, apply_filters
from .sales_assistant import _aligned_table, _amount


def load_return_rule(path):
    """Aynı rapor biçimindeki dosyalar için kaydedilen iade kuralını oku."""
    return _validate_rule(json.loads(Path(path).read_text(encoding='utf-8-sig')))


def _validate_rule(rule):
    """Yönteme göre gerekli ayarları doğrula."""
    if isinstance(rule, dict):
        method = rule.get('method')
        if method in ('negative_sales', 'negative_quantity', 'all_rows') and set(rule) == {'method'}:
            return rule
        if method == 'status' and set(rule) == {'method', 'column', 'values'}:
            column, values = rule['column'], rule['values']
            if (isinstance(column, str) and column.strip() and isinstance(values, list) and values
                    and all(isinstance(value, str) and value.strip() for value in values)):
                return rule
    raise ValueError('İade kuralında geçerli bir yöntem ve gerekiyorsa sütun adı ile iade değerleri belirtilmeli.')


def _returned_rows(raw, frame, quality, rule):
    """Dosyada tanımlanan işareti doğrulanmış satış satırlarıyla eşleştir."""
    method = rule['method']
    if method == 'negative_sales':
        return frame.loc[frame['sales'].lt(0)]
    if method == 'negative_quantity':
        if 'quantity' not in frame:
            raise ValueError('Eksi adetle iade belirlemek için adet sütunu eşlenmeli.')
        return frame.loc[frame['quantity'].lt(0)]
    if method == 'all_rows':
        return frame
    column = rule['column']
    if column not in raw:
        raise ValueError(f'İade kuralında belirtilen sütun dosyada yok: {column}')
    values = {normalized(value) for value in rule['values']}
    status = raw.reset_index(drop=True)[column]
    flags = status.notna() & status.map(normalized).isin(values)
    # İçe aktarma dışlanan satırları kaldırıp dizini sıfırlar. İşaretler aynı sırayı izlemeli.
    excluded = quality['excluded_records']
    if excluded:
        flags = flags.drop([row_number - 1 for row_number in excluded]).reset_index(drop=True)
    return frame.loc[flags]


def _source_evidence(selected, raw, config, excluded, product_key, rule):
    """Özeti oluşturan ilk beş kaydın dosyadaki sırasını ve işaretli tutarını göster."""
    if excluded:
        # Hazırlama sonrası sırası değişen kayıtları dosyadaki özgün konuma bağla.
        source_positions = [number for number in range(1, len(raw) + 1) if number not in excluded]
    status_column = rule.get('column')
    headings = ['Dosya kaydı', 'Tarih', 'Ürün', 'Dosyadaki tutar']
    if 'quantity' in selected:
        headings.append('Dosyadaki adet')
    if status_column:
        headings.append(status_column)
    table = [headings]
    records = []
    for index, row in selected.head(5).iterrows():
        position = source_positions[index] if excluded else index + 1
        currency = row.get('currency', config.currency) or 'kaynak birimi'
        unit = 'TL' if currency == 'TRY' else currency
        record = {'record': int(position), 'date': row['date'].date().isoformat(),
                  'product': str(row[product_key]), 'sales': float(row['sales']), 'currency': currency}
        display = [str(position), record['date'], record['product'], _amount(record['sales'], unit)]
        if 'quantity' in selected:
            record['quantity'] = int(row['quantity'])
            display.append(str(record['quantity']))
        if status_column:
            record['marker'] = str(raw.iloc[position - 1][status_column])
            display.append(record['marker'])
        table.append(display)
        records.append(record)

    lines = ['İadenin dayandığı dosya kaydı' if len(selected) == 1 else 'İadeye dayanak olan dosya kayıtları',
             *_aligned_table(table)]
    lines.append('Dosya kaydı numarasında başlık satırı sayılmaz.')
    if len(selected) > len(records):
        lines.append(f'Toplam {len(selected)} iade kaydının ilk {len(records)} tanesi gösteriliyor.')
    return records, '\n'.join(lines)


def product_returns_answer(path, config, period, rule):
    """İade satırlarını ürün ve para birimine göre topla; varsa iade adedini ekle."""
    result = {'status': 'unavailable', 'period': period, 'products': []}
    if rule is None:
        return {**result, 'text': (
            'Bu dosyada iadeyi hangi sütundan ya da işaretten tanıyacağımı belirtmelisin. '
            'Bu rapor biçimi için kaydettiğin iade kuralını --returns-rule ile verebilirsin.'
        )}

    rule = _validate_rule(rule)
    raw = read_input(path, config)
    quality = prepare(raw, config)
    if quality['status'] != 'ready':
        return {**result, 'text': 'Dosyada okunamayan satırlar var. Bunlar düzeltilince iade özetini çıkarabilirim.'}
    frame = quality['frame'].drop(columns=quality['blocked_fields'], errors='ignore')
    product_key = 'product_id' if 'product_id' in frame else 'product'
    if 'date' not in frame or product_key not in frame:
        return {**result, 'text': 'İadeleri ürün bazında göstermek için tarih ve ürün adı veya barkod gerekli.'}
    try:
        returned = _returned_rows(raw, frame, quality, rule)
    except ValueError as exc:
        return {**result, 'text': str(exc)}

    window = AnalysisFilters(**period)
    bounds = f"{period['start']} – {period['end']}"
    marker = {
        'negative_sales': 'Eksi satış tutarı olan satırlar iade sayıldı.',
        'negative_quantity': 'Eksi adet yazan satırlar iade sayıldı.',
        'all_rows': 'Dosyanın tamamı iade kayıtları olarak işlendi.',
        'status': f"{rule.get('column')} sütunundaki {', '.join(rule.get('values', []))} değerleri iade sayıldı.",
    }
    notes = [marker[rule['method']]]
    if quality['excluded_records']:
        notes.append(f"Veri kontrolünden geçemeyen {len(quality['excluded_records'])} dosya satırı hesaba katılmadı.")
    if apply_filters(frame, window).empty:
        text = '\n'.join([f'{bounds} arasında dosyada işlem satırı bulunmuyor.', *notes])
        return {**result, 'status': 'insufficient_data', 'text': text}
    selected = apply_filters(returned, window)
    if selected.empty:
        text = '\n'.join([f'{bounds} arasında dosyada iade olarak işaretlenmiş satır bulunmuyor.', *notes])
        return {**result, 'status': 'ok', 'text': text}

    by_currency = (selected.groupby('currency', sort=True) if 'currency' in selected
                   else [(config.currency or 'kaynak birimi', selected)])
    knows_quantity = 'quantity' in selected
    products, sections = [], []
    for currency, part in by_currency:
        unit = 'TL' if currency == 'TRY' else currency
        amounts = part.assign(return_amount=part.sales.abs())
        if knows_quantity:
            amounts = amounts.assign(return_quantity=part.quantity.abs())
        groups = []
        for key, rows in amounts.groupby(product_key, sort=False):
            name = str(key)
            if product_key == 'product_id' and 'product' in rows and rows['product'].nunique() == 1:
                name = f"{rows['product'].iloc[0]} ({name})"
            groups.append({
                'product': str(key), 'label': name, 'currency': currency,
                'return_rows': len(rows), 'amount': float(rows['return_amount'].sum()),
                'quantity': int(rows['return_quantity'].sum()) if knows_quantity else None,
            })
        groups.sort(key=lambda row: (-(row['quantity'] if knows_quantity else row['return_rows']),
                                     -row['amount'], row['product']))
        products.extend(groups)
        subject = f"{groups[0]['label']} ürünü için" if len(groups) == 1 else 'Bu dönemde'
        if knows_quantity:
            summary = f"{subject} {sum(row['quantity'] for row in groups)} adet iade görünüyor."
        else:
            summary = f"{subject} {len(part)} iade satırı var. Dosyada iade adedi bilgisi yok."
        summary += f" Toplam iade tutarı {_amount(float(amounts['return_amount'].sum()), unit)}."

        count_label = 'İade adedi' if knows_quantity else 'İade satırı'
        table = [('Ürün', count_label, 'İade tutarı')]
        table.extend((row['label'], str(row['quantity'] if knows_quantity else row['return_rows']),
                      _amount(row['amount'], unit)) for row in groups)
        sections.append('\n'.join([summary, '', *_aligned_table(table)]))

    source_rows, evidence = _source_evidence(
        selected, raw, config, set(quality['excluded_records']), product_key, rule
    )
    text = '\n\n'.join([bounds, *sections, evidence, *notes])
    return {**result, 'status': 'ok', 'method': rule['method'], 'products': products,
            'source_rows': source_rows, 'text': text}
