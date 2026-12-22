"""Onaylı dosya kuralıyla bir dönem içindeki iade veya iptal hareketlerini özetler."""
import json
from pathlib import Path

import pandas as pd

from .answer_details import offer_details
from .date_text import period_words, table_date
from .importing import normalized, prepare, read_input
from .questions import AnalysisFilters, apply_filters
from .sales_assistant import _aligned_table, _amount, _number


def load_return_rule(path):
    """Aynı rapor biçimindeki dosyalar için kaydedilen iade kuralını oku."""
    return _validate_rule(json.loads(Path(path).read_text(encoding='utf-8-sig')))


def _validate_rule(rule):
    """Yönteme göre gerekli ayarları doğrula.

    İsteğe bağlı 'date_column': iade satırının iadenin geldiği günü taşıyan sütun (ör. Trendyol 'İade Tarihi').
    Verilirse "bu ay gelen iadeler" ve aylık iade seyri bu güne göre sayılır; satış toplamları ve iade oranı yine
    satırın kendi tarihine (sipariş günü) göre kalır.
    """
    if isinstance(rule, dict):
        method = rule.get('method')
        date_column = rule.get('date_column')
        if 'date_column' in rule and not (isinstance(date_column, str) and date_column.strip()):
            raise ValueError('İşlem kuralındaki iade tarihi sütunu boş olamaz.')
        fields = set(rule) - {'event', 'date_column'}
        if rule.get('event', 'return') in ('return', 'cancellation'):
            if method in ('negative_sales', 'negative_quantity', 'all_rows') and fields == {'method'}:
                return rule
            if method == 'status' and fields == {'method', 'column', 'values'}:
                column, values = rule['column'], rule['values']
                if (isinstance(column, str) and column.strip() and isinstance(values, list) and values
                        and all(isinstance(value, str) and value.strip() for value in values)):
                    return rule
    raise ValueError('İşlem kuralında geçerli bir yöntem, işlem türü ve gerekiyorsa durum sütunu ile değerleri belirtilmeli.')


def _returned_rows(raw, frame, quality, rule):
    """Dosyada tanımlanan işareti doğrulanmış satış satırlarıyla eşleştir."""
    method = rule['method']
    if method == 'negative_sales':
        return frame.loc[frame['sales'].lt(0)]
    if method == 'negative_quantity':
        if 'quantity' not in frame:
            raise ValueError('Eksi adedi işlem işareti olarak kullanmak için adet sütunu eşlenmeli.')
        return frame.loc[frame['quantity'].lt(0)]
    if method == 'all_rows':
        return frame
    column = rule['column']
    if column not in raw:
        raise ValueError(f'İşlem kuralında belirtilen sütun dosyada yok: {column}')
    values = {normalized(value) for value in rule['values']}
    status = raw.reset_index(drop=True)[column]
    flags = status.notna() & status.map(normalized).isin(values)
    # İçe aktarma dışlanan satırları kaldırıp dizini sıfırlar. İşaretler aynı sırayı izlemeli.
    excluded = quality['excluded_records']
    if excluded:
        flags = flags.drop([row_number - 1 for row_number in excluded]).reset_index(drop=True)
    return frame.loc[flags]


def _on_return_day(raw, frame, quality, rule):
    """İade satırları; kuralda 'date_column' varsa 'date' alanı iadenin geldiği gündür.

    Sütun okunamayan satır kendi tarihinde kalır (iade günü bilinmiyorsa satış günü). Dizin hizası _returned_rows'taki
    durum sütunuyla aynı: dışlanan satırlar düşülür, sıra korunur.
    """
    returned = _returned_rows(raw, frame, quality, rule)
    column = rule.get('date_column')
    if not column:
        return returned
    if column not in raw:
        raise ValueError(f'İşlem kuralında belirtilen iade tarihi sütunu dosyada yok: {column}')
    days = pd.to_datetime(raw.reset_index(drop=True)[column], errors='coerce', format='mixed')
    excluded = quality['excluded_records']
    if excluded:
        days = days.drop([row_number - 1 for row_number in excluded]).reset_index(drop=True)
    return returned.assign(date=days.loc[returned.index].fillna(returned['date']))


def counts_by_return_day(rule):
    """İadeler satış gününe göre değil, geldikleri güne göre mi sayılıyor?"""
    return bool(rule) and bool(rule.get('date_column')) and rule.get('event', 'return') == 'return'


def frame_by_return_day(path, config, rule):
    """Hazırlanmış tablo; iade satırlarının 'date' alanı iadenin geldiği gün. Dosya hazır değilse None."""
    raw = read_input(path, config)
    quality = prepare(raw, config, require_sales=False)
    if quality['status'] != 'ready':
        return None
    frame = quality['frame'].copy()
    returned = _on_return_day(raw, frame, quality, _validate_rule(rule))
    frame.loc[returned.index, 'date'] = returned['date']
    return frame


def return_days(path, config, rule):
    """İadelerin geldiği günler (date listesi); okunamazsa boş."""
    try:
        raw = read_input(path, config)
        days = pd.to_datetime(raw[rule['date_column']], errors='coerce', format='mixed').dropna()
    except (OSError, ValueError, KeyError):
        return []
    return [day.date() for day in days]


def return_day_note(rule):
    """Cevabın hangi tarihe göre sayıldığı (yalnızca iade günü biliniyorsa)."""
    if rule.get('date_column') and rule.get('event', 'return') == 'return':
        return ('İadeler size geldikleri güne göre sayıldı. Bu dönemde satılıp sonradan iade edilenleri görmek için '
                'iade oranını sorabilirsiniz.')
    return None


def returns_note(path, config, period, rule, fields):
    """Toplamlar iadeleri düştü mü? Dosyaya bakıp söyler; dönemde iade yoksa None.

    Sıralama, trend, döküm ve oranlar satırları olduğu gibi toplar. İade satırı dosyada eksi değerliyse
    (ör. adet -1) toplam zaten net olur; artı değerliyse (ör. durum sütunu 'İade') satış gibi sayılır.
    Eskiden her iki durumda da "kural uygulanmadı" yazıyordu: eksi satırlı dosyalarda yanıltıcıydı.
    fields: toplanan ortak alanlar ('sales', 'profit', 'quantity', 'order_id').
    """
    if rule is None:
        return None
    try:
        rule = _validate_rule(rule)
        raw = read_input(path, config)
        quality = prepare(raw, config, require_sales=False)
        if quality['status'] != 'ready':
            raise ValueError('dosya hazır değil')
        returned = apply_filters(_returned_rows(raw, quality['frame'], quality, rule),
                                 {'start': period['start'], 'end': period['end']})
    except (ValueError, KeyError):
        return 'İade/iptal satırlarının toplama nasıl girdiği doğrulanamadı; tutarlar dosyadaki haliyle toplandı.'
    label = 'iptal' if rule.get('event') == 'cancellation' else 'iade'
    if returned.empty:
        return None
    count = len(returned)
    if rule['method'] == 'all_rows':
        return f'Dosyanın tamamı {label} kaydı; rakamlar {label} tutarlarıdır.'
    values = [name for name in fields if name in returned and name != 'order_id']
    if not values:
        return f'Bu dönemde {count} {label} kaydı var; sipariş sayısından ayrıca düşülmedi.'
    # Satırın yönünü adet ve satış söyler. Kâr yön göstermez: zararla satılmış ürünün iadesinde kâr artıdır
    # (satış -600, kâr +40) ama satır yine toplamdan düşülür (eval #21, #72).
    direction = [name for name in ('quantity', 'sales') if name in returned] or values
    if all(returned[name].dropna().le(0).all() for name in direction):
        return f'Bu dönemdeki {count} {label} kaydı dosyada eksi değerli; toplamdan düşüldü, rakamlar net.'
    return (f'Bu dönemdeki {count} {label} kaydı dosyada artı değerli olduğu için satış gibi toplandı; '
            f'rakamlar {label}ler düşülmeden hesaplandı.')


def _source_evidence(selected, raw, config, excluded, product_key, rule, label):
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
        display = [str(position), table_date(record['date']), record['product'], _amount(record['sales'], unit)]
        if 'quantity' in selected:
            record['quantity'] = int(row['quantity'])
            display.append(str(record['quantity']))
        if status_column:
            record['marker'] = str(raw.iloc[position - 1][status_column])
            display.append(record['marker'])
        table.append(display)
        records.append(record)

    if label == 'iptal':
        title = 'İptal kaydının dayanağı' if len(selected) == 1 else 'İptal kayıtlarının dayanağı'
    else:
        title = 'İadenin dayandığı dosya kaydı' if len(selected) == 1 else 'İadeye dayanak olan dosya kayıtları'
    lines = [title,
             *_aligned_table(table)]
    lines.append('Dosya kaydı numarasında başlık satırı sayılmaz.')
    if len(selected) > len(records):
        lines.append(f'Toplam {len(selected)} {label} kaydının ilk {len(records)} tanesi gösteriliyor.')
    return records, '\n'.join(lines)


GROUP_WORDS = {  # group → (tablo başlığı, "X ürünü için", "X ürününde", "N ürün eşit", eksik alan adı)
    'product': ('Ürün', 'ürünü', 'ürününde', 'ürün', 'ürün adı veya barkod'),
    'category': ('Kategori', 'kategorisi', 'kategorisinde', 'kategori', 'kategori'),
    'region': ('Bölge', 'bölgesi', 'bölgesinde', 'bölge', 'bölge'),
}


def product_returns_answer(path, config, period, rule, *, event='return', group='product', known_days=()):
    """İade veya iptal satırlarını ürün (ya da kategori, bölge) ve para birimine göre topla.
    known_days: dosyada satırı olmasa da kapsandığı bilinen günler (ekstrenin günleri); o günlerde satır yoksa iade yoktur."""
    result = {'status': 'unavailable', 'period': period, 'products': []}
    label = 'iptal' if event == 'cancellation' else 'iade'
    heading = 'İ' + label[1:]
    title, subject_word, place_word, plural_word, field_word = GROUP_WORDS[group]
    if rule is None:
        return {**result, 'text': (
            f'Bu dosyada {label} kayıtlarını tanımak için bir dosya kuralı gerekli. '
            'Bu rapor biçimi için kaydettiğin kuralı --returns-rule ile verebilirsin.'
        )}

    rule = _validate_rule(rule)
    source_event = rule.get('event', 'return')
    if source_event != event:
        explanation = {
            'return': 'Bu dosyanın kuralı iptal kayıtlarını tanımlıyor. Hangi ürünlerin iade edildiğini söyleyebilmem için iade bilgisi gerekli. İptal edilen ürünleri listeleyebilirim.',
            'cancellation': 'Bu dosyanın kuralı iade kayıtlarını tanımlıyor. Hangi ürünlerin iptal edildiğini söyleyebilmem için iptal bilgisi gerekli. İade edilen ürünleri listeleyebilirim.',
        }
        return {**result, 'event': source_event, 'text': explanation[event]}
    if event == 'cancellation':
        result['event'] = event
    raw = read_input(path, config)
    quality = prepare(raw, config)
    if quality['status'] != 'ready':
        return {**result, 'text': f'Dosyada okunamayan satırlar var. Bunlar düzeltilince {label} özetini çıkarabilirim.'}
    frame = quality['frame'].drop(columns=quality['blocked_fields'], errors='ignore')
    product_key = 'product_id' if 'product_id' in frame else 'product'
    if 'date' not in frame or product_key not in frame:
        return {**result, 'text': f'{heading} kayıtlarını ürün bazında göstermek için tarih ve ürün adı veya barkod gerekli.'}
    group_key = product_key if group == 'product' else group
    if group_key not in frame:
        # Ürün listesine sessizce düşmek yanlış cevap olur: kullanıcı onu kategori/bölge listesi sanar.
        return {**result, 'unsupported': 'missing_field', 'text': (
            f'Dosyada {field_word} bilgisi yok; {label} kayıtlarını {field_word} bazında gösteremiyorum. '
            f'Ürün bazında {label}leri sorabilirsin; örneğin "Kasım\'da hangi ürünler {label} edildi?".')}
    try:
        returned = _on_return_day(raw, frame, quality, rule)
    except ValueError as exc:
        return {**result, 'text': str(exc)}

    window = AnalysisFilters(**period)
    bounds = period_words(period['start'], period['end'])
    marker = {
        'negative_sales': f'Eksi satış tutarı olan satırlar {label} sayıldı.',
        'negative_quantity': f'Eksi adet yazan satırlar {label} sayıldı.',
        'all_rows': f'Dosyanın tamamı {label} kayıtları olarak işlendi.',
        'status': f"{rule.get('column')} sütunundaki {', '.join(rule.get('values', []))} değerleri {label} sayıldı.",
    }
    notes = [marker[rule['method']]]
    if return_day_note(rule):
        notes.append(return_day_note(rule))
    if quality['excluded_records']:
        notes.append(f"Veri kontrolünden geçemeyen {len(quality['excluded_records'])} dosya satırı hesaba katılmadı.")
    selected = apply_filters(returned, window)
    # İade günü ayrı tutuluyorsa dönemde satış olmasa da iade gelmiş olabilir: "işlem yok" yalnızca ikisi de yoksa.
    known = any(period['start'] <= day.isoformat() <= period['end'] for day in known_days)
    if selected.empty and not known and apply_filters(frame, window).empty:
        text = '\n'.join([f'{bounds} döneminde dosyada işlem satırı bulunmuyor.', *notes])
        return {**result, 'status': 'insufficient_data', 'text': text}
    if selected.empty:
        text = '\n'.join([f'{bounds} döneminde dosyada {label} olarak işaretlenmiş satır bulunmuyor.', *notes])
        return {**result, 'status': 'ok', 'text': text}

    by_currency = (selected.groupby('currency', sort=True) if 'currency' in selected
                   else [(config.currency or 'kaynak birimi', selected)])
    knows_quantity = 'quantity' in selected
    products, sections = [], []
    days = [('Tarih', 'Birim', f'{heading} kaydı', f'{heading} tutarı')]
    for currency, part in by_currency:
        unit = 'TL' if currency == 'TRY' else currency
        amounts = part.assign(return_amount=part.sales.abs())
        if knows_quantity:
            amounts = amounts.assign(return_quantity=part.quantity.abs())
        groups = []
        for key, rows in amounts.groupby(group_key, sort=False):
            name = str(key)
            if group_key == 'product_id' and 'product' in rows and rows['product'].nunique() == 1:
                name = f"{rows['product'].iloc[0]} ({name})"
            groups.append({
                'product': str(key), 'label': name, 'currency': currency,
                'return_rows': len(rows), 'amount': float(rows['return_amount'].sum()),
                'quantity': int(rows['return_quantity'].sum()) if knows_quantity else None,
            })
        groups.sort(key=lambda row: (-(row['quantity'] if knows_quantity else row['return_rows']),
                                     -row['amount'], row['product']))
        products.extend(groups)
        subject = f"{groups[0]['label']} {subject_word} için" if len(groups) == 1 else 'Bu dönemde'
        if knows_quantity:
            quantity = sum(row['quantity'] for row in groups)
            if event == 'cancellation':
                summary = f"{subject} iptal kayıtlarında {_number(quantity).removesuffix(',00')} adet görünüyor."
            else:
                summary = f'{subject} {quantity} adet iade görünüyor.'
        else:
            summary = f"{subject} {len(part)} {label} satırı var. Dosyada {label} adedi bilgisi yok."
        summary += f" Toplam {label} tutarı {_amount(float(amounts['return_amount'].sum()), unit)}."

        count_label = f'{heading} adedi' if knows_quantity else f'{heading} satırı'
        key = 'quantity' if knows_quantity else 'return_rows'
        leaders = [item for item in groups if item[key] == groups[0][key]]
        if len(groups) > 1:
            measure = 'adet' if knows_quantity else 'kayıt'
            if len(leaders) == 1:
                summary += f" En yüksek {label} sayısı {groups[0]['label']} {place_word} ({groups[0][key]} {measure})."
            else:
                summary += (f' En yüksek {label} sayısında {len(leaders)} {plural_word} eşit '
                            f'({groups[0][key]} {measure}).')
        table = [(title, count_label, f'{heading} tutarı')]
        table.extend((row['label'], str(row['quantity'] if knows_quantity else row['return_rows']),
                      _amount(row['amount'], unit)) for row in groups)
        sections.append('\n'.join([summary, '', *_aligned_table(table)]))
        for day, rows in amounts.groupby(amounts.date.dt.strftime('%Y-%m-%d')):
            days.append((str(day), unit, str(len(rows)), _amount(rows.return_amount.sum(), unit)))

    source_rows, evidence = _source_evidence(
        selected, raw, config, set(quality['excluded_records']), product_key, rule, label
    )
    text = '\n\n'.join([bounds, *sections, evidence, *notes])
    if group != 'product':
        result['group_by'] = group   # 'products' satırları bu durumda kategori/bölge taşır
    answer = {**result, 'status': 'ok', 'method': rule['method'], 'products': products,
              'source_rows': source_rows, 'text': text}
    if selected.date.dt.normalize().nunique() > 1:
        return offer_details(answer, f'{heading} kayıtlarının günlere dağılımını göstereyim mi?',
                             '\n'.join([f'{bounds} döneminde gün gün {label} kayıtları.', notes[0],
                                        *_aligned_table([days[0], *sorted(days[1:])])]),
                             f'{heading} kayıtlarını gün gün göster', 'Gün gün göster', kind='event_days')
    return answer
