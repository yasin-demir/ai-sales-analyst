"""Doğrulanmış analiz isteğini tarihlere, sayısal sonuca ve Türkçe cevap metnine dönüştürür."""
from datetime import date

from .date_text import period_words
from .periods import last_two_complete_months
from .question_io import answer_file_question


# Model çağırmadan doğrudan çalıştırılabilen hazır dönem karşılaştırması kararı.
READY = {'status': 'ready', 'analysis': 'period_comparison',
         'period_rule': 'last_two_complete_months'}


def validate_decision(decision):
    """Model çıktısını izin verilen karar alanlarıyla sınırla; tarih, filtre veya kod kabul etme."""
    if not isinstance(decision, dict):
        raise ValueError('Model decision must be an object.')
    # Kararın çalıştırılabilir mi yoksa açıklama gerektiriyor mu olduğunu belirle.
    status = decision.get('status')
    if status == 'ready':
        if decision != READY:
            raise ValueError('Only an unfiltered last-two-complete-months comparison is supported.')
    elif status in ('needs_clarification', 'unsupported'):
        field = 'question' if status == 'needs_clarification' else 'message'
        if set(decision) != {'status', field} or not isinstance(decision[field], str) or not 1 <= len(decision[field].strip()) <= 1000:
            raise ValueError('A nonempty clarification question or unsupported message is required.')
    else:
        raise ValueError('Unknown decision status.')
    return dict(decision)


# Karardan analiz türünü, referans tarihten karşılaştırmanın kesin günlerini çıkar.
def resolve_request(decision, reference_date: date):
    decision = validate_decision(decision)
    if decision['status'] != 'ready':
        raise ValueError('An unresolved decision cannot be executed.')
    return {'analysis': 'period_comparison',
            'comparison': last_two_complete_months(reference_date)}


# Rapor sayısını kullanıcıya gösterilecek ondalık biçime çevir.
def _number(value):
    return f'{value:,.2f}'.translate(str.maketrans({',': '.', '.': ','}))


# Katkının yönü açık görülsün diye pozitif farkı artı işaretiyle göster.
def _signed_number(value):
    formatted=_number(value)
    return formatted if value < 0 else '+' + formatted


def render_answer(payload):
    """Cevap metnindeki sayıları Python’un doğrulanmış analiz sonucundan al."""
    decision = payload['decision']
    if decision['status'] != 'ready':
        return decision.get('question', decision.get('message'))
    # Başlangıç ve bitiş günlerini yanıtın başında kullanıcıya göster.
    bounds = payload['request']['comparison']
    # Cevap cümlelerini bir listeye biriktir. Sonunda ayrı satırlar halinde birleştirilir.
    lines = [f"Önceki dönem: {bounds['baseline_start']} – {bounds['baseline_end']}",
             f"Son tamamlanmış dönem: {bounds['current_start']} – {bounds['current_end']}"]
    # Sorunun sayısal sonucunu al. Cevaptaki rakamlar bu hesaplanmış veriden gelir.
    result = payload['analysis_result']
    if result['answer'] is None:
        lines.append('Veri doğrulaması tamamlanamadı; analiz yapılmadı.')
        lines.extend(issue['message'] for issue in result['quality']['issues'])
        return '\n'.join(lines)
    for entry in result['answer']['results']:
        unit = entry['units']['amount']
        lines.append(f'Birim: {unit}')
        if entry['status'] != 'ok':
            lines.append('Karşılaştırma üretilemedi; durum: ' + entry['status'])
        else:
            periods = entry['periods']
            lines.append(f"Kayıt sayısı: önceki {periods['baseline']['records']}, son {periods['current']['records']}.")
            # Sonuç satırlarını ölçü adına göre sakla. Böylece satış ve kâr aynı metin kalıbıyla gösterilebilir.
            records = {row['metric']: row for row in entry['records']}
            for metric, label in [('sales', 'Satış'), ('profit', 'Kâr')]:
                if metric not in records:
                    lines.append(f'{label} alanı yok; karşılaştırması hesaplanamadı.')
                    continue
                row = records[metric]
                change = row['relative_change_percent']
                # Tanımlı bir yüzde varsa biçimlendir. Yüzde hesaplanamadığında sebebini göster.
                rate = (f'%{_number(change)}' if change is not None else
                        'Yüzde değişim tanımsız: önceki değer sıfır, negatif veya eksik.')
                lines.append(f"{label}: {_number(row['baseline'])} -> {_number(row['current'])} {unit}. "
                             f"Fark: {_number(row['absolute_change'])} {unit}; {rate}")
            # Satış farkının sipariş sayısı ve sipariş tutarı bileşenleri varsa ayrıca göster.
            drivers=entry.get('sales_decomposition')
            if drivers:
                lines.append('Satış farkının hesaplanan katkıları:')
                lines.append(f"Sipariş sayısı: {drivers['baseline_orders']} -> {drivers['current_orders']}; "
                             f"sipariş başına ortalama tutar: {_number(drivers['baseline_average_order_value'])} -> "
                             f"{_number(drivers['current_average_order_value'])} {unit}.")
                lines.append(f"Sipariş sayısı katkısı: {_signed_number(drivers['order_count_effect'])} {unit}; "
                             f"ortalama sipariş tutarı katkısı: {_signed_number(drivers['average_order_value_effect'])} {unit}; "
                             f"toplam satış farkı: {_signed_number(drivers['total_sales_change'])} {unit}.")
        lines.extend('Uyarı: ' + warning for warning in entry['warnings'])
    return '\n'.join(lines)


# Ay adları terminal sohbetinde dönemleri daha kolay okumak için kullanılır.
_MONTHS = ('Ocak', 'Şubat', 'Mart', 'Nisan', 'Mayıs', 'Haziran',
           'Temmuz', 'Ağustos', 'Eylül', 'Ekim', 'Kasım', 'Aralık')


def _month_label(period):
    start = date.fromisoformat(period['start'])
    return f'{_MONTHS[start.month - 1]} {start.year}'


def _amount(value, unit):
    return f'{_number(value).removesuffix(",00")} {unit}' if value is not None else '—'


def _describe_change(label, row, unit, months):
    """Önce iki ayın tutarını anlat, ardından farkı kullanıcının diliyle açıkla."""
    difference = row['absolute_change']
    if difference is None:
        return f'{label} farkı hesaplanamadı.'
    previous = _amount(row['baseline'], unit)
    current = _amount(row['current'], unit)
    if difference == 0:
        return f'{label} iki ayda da {current} oldu.'
    direction = 'arttı' if difference > 0 else 'azaldı'
    before_month, after_month = months
    return (f'{label} {before_month} ayında {previous}, {after_month} ayında {current} oldu. '
            f'Böylece önceki aya göre {_amount(abs(difference), unit)} {direction}.')


def _period_table(periods, metrics, unit):
    """Aylık satış ve kâr tutarlarını terminalde yan yana hizala."""
    table = [('Ay', 'Toplam satış', 'Net kâr')]
    for side in ('baseline', 'current'):
        amounts = []
        for key in ('sales', 'profit'):
            value = metrics.get(key, {}).get(side)
            amounts.append(_amount(value, unit))
        table.append((_month_label(periods[side]), *amounts))

    return _aligned_table(table)


def _aligned_table(table):
    """İlk sütunu sola, tutarları sağa hizala."""
    first_width, *amount_widths = (max(map(len, column)) for column in zip(*table))
    lines = ['  '.join([f'{first:<{first_width}}',
                       *(f'{amount:>{width}}' for amount, width in zip(amounts, amount_widths))])
             for first, *amounts in table]
    return [lines[0], '─' * len(lines[0]), *lines[1:]]


def render_period_dialogue(payload, question, *, show_available_drivers=False):
    '''Terminal sohbetinde önce bulguyu, sonra hesap dayanağını göster.'''
    analysis = payload['analysis_result']
    entries = analysis['answer']['results']
    source = analysis['source']['file']
    mapping = analysis['import_config']['mapping']
    sections = []
    for entry in entries:
        if entry['status'] != 'ok':
            sections.append(
                f"{entry['units']['amount']} için iki dönemde de yeterli kayıt bulunamadı."
            )
            continue

        # Türkçe cevap hesaplanmış farkları kullanır. Kaynak JSON tüm teknik uyarıları korur.
        unit = entry['units']['amount']
        unit = {'TRY': 'TL', 'source units (currency unspecified)': 'kaynak birimi'}.get(unit, unit)
        periods = entry['periods']
        rows = {row['metric']: row for row in entry['records']}
        shows_orders = 'sipariş' in question.casefold()
        drivers = entry.get('sales_decomposition')
        baseline_label = _month_label(periods['baseline'])
        current_label = _month_label(periods['current'])
        months = (baseline_label.split()[0], current_label.split()[0])
        lines = [f'{baseline_label} → {current_label}', '']
        if 'profit' in rows:
            lines.extend([_describe_change('Net kârın', rows['profit'], unit, months), ''])
        else:
            lines.extend(['Dosyada kullanılabilir kâr bilgisi bulunamadı.', ''])
        lines.append(_describe_change('Satış toplamın', rows['sales'], unit, months))

        rate_labels = (('sales', 'satış'), ('profit', 'kâr'))
        rates = [f'{label} %{_number(rows[key]["relative_change_percent"])}'
                 for key, label in rate_labels if key in rows and rows[key]['relative_change_percent'] is not None]
        if rates:
            lines.append('Önceki aya göre değişim: ' + ', '.join(rates) + '.')

        columns = [mapping['sales']] + ([mapping['profit']] if 'profit' in rows else [])
        headings = ' ve '.join(f'“{column}”' for column in columns)
        baseline, current = periods['baseline'], periods['current']
        lines.extend(['', f'Dayanak: {source} dosyasındaki {headings} tutarlarını iki dönem için ayrı topladım. '
                      f'{period_words(baseline["start"], baseline["end"])} döneminde {baseline["records"]}, '
                      f'{period_words(current["start"], current["end"])} döneminde {current["records"]} kayıt kullanıldı.'])

        margin = rows.get('margin_percent', {})
        margin_change = margin.get('margin_change_pp')
        profit_rate = rows.get('profit', {}).get('relative_change_percent')
        sales_rate = rows['sales']['relative_change_percent']
        profit_change = rows.get('profit', {}).get('absolute_change')
        sales_change = rows['sales']['absolute_change']
        observations = []
        if profit_change is not None and sales_change is not None and profit_change < 0 < sales_change:
            observations.append('Satış artarken kâr düştü.')
        if margin_change is not None and abs(margin_change) >= .005:
            direction = 'düştü' if margin_change < 0 else 'yükseldi'
            observations.append(f'Satıştan kâr olarak kalan pay %{_number(margin["baseline"])} '
                                f'seviyesinden %{_number(margin["current"])} seviyesine {direction}.')
        elif profit_rate is not None and sales_rate is not None and profit_rate < sales_rate < 0:
            observations.append('Oran olarak baktığımızda kârdaki düşüş daha belirgin.')
        if observations:
            lines.append('Yorum: ' + ' '.join(observations))
        lines.extend(['', 'Dosyadaki aylık toplamlar', *_period_table(periods, rows, unit)])
        if shows_orders or (show_available_drivers and drivers):
            if drivers:
                lines.append(f"Sipariş sayısı: {drivers['baseline_orders']} → {drivers['current_orders']}. "
                             f"Sipariş başına ortalama: "
                             f"{_amount(drivers['baseline_average_order_value'], unit)} → "
                             f"{_amount(drivers['current_average_order_value'], unit)}.")
                lines.append(f"Sipariş sayısı katkısı: {_signed_number(drivers['order_count_effect'])} "
                             f"{entry['units']['amount']}, ortalama sipariş tutarı katkısı: "
                             f"{_signed_number(drivers['average_order_value_effect'])} {entry['units']['amount']}. "
                             f"Toplam satış farkı: {_signed_number(drivers['total_sales_change'])} {unit}.")
            else:
                lines.append('Sipariş sayısının katkısını hesaplamak için iki ayda da sipariş numaraları gerekli.')
        excluded = entry['scope'].get('explicitly_excluded_records', 0)
        if excluded:
            lines.extend(['', f'Dosyadaki {excluded} satır veri kontrolünden geçemediği için hesaba alınmadı.'])
        sections.append('\n'.join(lines))
    return '\n\n'.join(sections)


def execute_decision(path, config, decision, reference_date: date):
    """Dosya analizine yalnızca doğrulanmış ve çalıştırılmaya hazır kararları gönder."""
    decision = validate_decision(decision)
    if type(reference_date) is not date:
        raise ValueError('reference_date must be a datetime.date.')
    # Karar, analiz isteği, sayısal sonuç ve cevap metni aynı dönüş değerinde taşınır.
    payload = {'schema_version': 1, 'reference_date': reference_date.isoformat(),
               'decision': decision, 'status': decision['status'],
               'request': None, 'analysis_result': None}
    if decision['status'] == 'ready':
        payload['request'] = resolve_request(decision, reference_date)
        # Dosya analizini çağır. Cevap metni sonraki adımda bu sonuçtan hazırlanır.
        payload['analysis_result'] = answer_file_question(path, config, payload['request'])
        payload['status'] = payload['analysis_result']['status']
    payload['text'] = render_answer(payload)
    return payload
