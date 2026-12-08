"""Doğrulanmış satış kayıtlarından sohbet için ürün kârı ve gider cevapları üretir."""
from dataclasses import replace
from math import fsum, isclose
from pathlib import Path

from .answer_details import offer_details
from .contribution import compare_product_contribution, prepare_contribution, summarize_product_contribution
from .importing import prepare, read_input
from .questions import AnalysisFilters, apply_filters
from .sales_assistant import _aligned_table, _amount, _month_label, _number, _signed_number


def profit_breakdown_answer(path, config, comparison, *, by_category=False, category=None, currency=None):
    """Kâr farkını ürün veya kategori ve para birimi bazında hesapla."""
    quality = prepare(read_input(path, config), config)
    frame = quality['frame'].drop(columns=quality['blocked_fields'], errors='ignore')
    notes = [issue['message'] for issue in quality['issues']]
    result = {'status': 'unavailable', 'periods': comparison, 'results': [],
              'warnings': notes, 'next_analysis': None}
    if quality['status'] != 'ready':
        return {**result, 'text': 'Veri doğrulaması tamamlanamadı.\n' + '\n'.join(notes)}
    group_key = 'category' if by_category else ('product_id' if 'product_id' in frame else 'product')
    group_label = 'kategori' if by_category else 'ürün'
    groups_field = 'categories' if by_category else 'products'
    if not {'date', 'profit', group_key}.issubset(frame):
        field = 'kategori' if by_category else 'ürün kimliği veya ürün adı'
        return {**result, 'text': f'Bu karşılaştırma için tarih, kâr ve {field} gerekli.'}
    if category is not None:
        if 'category' not in frame:
            return {**result, 'text': 'Bu karşılaştırma için kategori sütunu gerekli.'}
        frame = frame.loc[frame.category.eq(category)]
        if 'currency' in frame:
            frame = frame.loc[frame.currency.eq(currency)]
        result['category'] = category

    # Kâr sorusunda dosyadaki kârı kullan. Gider sonrası katkı ayrı bir ölçüdür.
    profit_config = replace(config, contribution=None)
    baseline, current = (
        apply_filters(frame, AnalysisFilters(start=comparison[f'{period}_start'],
                                             end=comparison[f'{period}_end']))
        for period in ('baseline', 'current')
    )
    scope = frame.loc[frame.index.isin(baseline.index) | frame.index.isin(current.index)]
    sections = (scope.groupby('currency', sort=True) if 'currency' in scope
                else [(config.currency or 'kaynak birimi', scope)])
    lines = [
        f"Önceki dönem: {comparison['baseline_start']} – {comparison['baseline_end']}",
        f"Son dönem: {comparison['current_start']} – {comparison['current_end']}",
        f"Dayanak: {Path(path).name} dosyasındaki {config.mapping['profit']} sütunu "
        f'her dönem için {group_label} bazında toplandı.',
    ]
    if category is not None:
        lines.insert(0, f'{category} kategorisindeki ürünlerin kâr farkı.')
    for unit, part in sections:
        counts = [int(part.index.isin(period.index).sum()) for period in (baseline, current)]
        analysis = compare_product_contribution(part, comparison, profit_config,
                                                group_by=[group_key], include_orders=False)
        if analysis['status'] != 'ok':
            result['results'].append({'unit': unit, 'status': 'insufficient_data', 'records': counts})
            lines.append(f'{unit}: Her iki dönemde de kayıt bulunmalı. Kayıt sayıları: {counts[0]} → {counts[1]}.')
            continue

        rows = analysis['products']
        total_change = analysis['change']
        if not isclose(fsum(row['change'] for row in rows), total_change, rel_tol=1e-9, abs_tol=.005):
            raise RuntimeError('Grup kâr farkları dönem toplamıyla uzlaşmadı.')
        if group_key == 'product_id' and 'product' in part:
            # Aynı barkodda ad değişirse hesabı bölme. Adı yalnızca tek anlamlıysa göster.
            names = part.groupby(group_key)['product'].unique()
            for row in rows[:5] + rows[-5:]:
                labels = names[row['product']]
                if len(labels) == 1:
                    row['label'] = f"{labels[0]} ({row['product']})"

        declining = [row for row in rows[:5] if row['change'] < -.005]
        displayed = declining or [row for row in rows[-5:][::-1] if row['change'] > .005]
        group_rows = displayed if not by_category else [
            {**{key: value for key, value in row.items() if key != 'product'}, 'category': row['product']}
            for row in displayed
        ]
        result['results'].append({'unit': unit, 'status': 'ok', 'records': counts,
                                  'baseline': analysis['baseline']['result'],
                                  'current': analysis['current']['result'],
                                  'change': total_change, groups_field: group_rows,
                                  'remaining_change': total_change - fsum(row['change'] for row in displayed)})
        lines.append(f"{unit} | Kayıt: {counts[0]} → {counts[1]}. "
                     f"Net kâr: {_number(analysis['baseline']['result'])} → "
                     f"{_number(analysis['current']['result'])}. Fark: {_signed_number(total_change)}.")
        if any(row['status'] in ('new', 'absent') for row in displayed):
            lines.append(f'Bir dönemde görünmeyen {group_label} için dosyadaki dönem toplamı sıfır kabul edildi.')
        if not declining:
            lines.append(f'Kârı düşen {group_label} bulunmadı.' + (' En yüksek artışlar:' if displayed else ''))
        for row in displayed:
            lines.append(f"• {row.get('label', row['product'])}: {_number(row['baseline']['result'])} → "
                         f"{_number(row['current']['result'])} {unit}; fark {_signed_number(row['change'])} {unit}.")
        if displayed:
            lines.append(f"Diğer {group_label}lerin toplam farkı: "
                         f"{_signed_number(result['results'][-1]['remaining_change'])} {unit}.")
        if displayed:
            lead = displayed[0]
            movement = 'düşüşü' if declining else 'artışı'
            label = lead.get('label', lead['product'])
            location = f'{label} kategorisinde' if by_category else f'{label} ürününde'
            lines.append(f'Yorum: En büyük kâr {movement} {location} görülüyor '
                         f'({_amount(abs(lead["change"]), unit)}).')
    completed = [entry for entry in result['results'] if entry['status'] == 'ok']
    if completed:
        result['status'] = 'ok' if len(completed) == len(result['results']) else 'partial'
    if scope.empty:
        lines.append('Seçilen dönemlerde kayıt bulunamadı.')
    elif not completed:
        result['status'] = 'insufficient_data'
    lines.extend(f'Uyarı: {note}' for note in notes if note)
    result['text'] = '\n'.join(lines)
    if len(result['results']) == 1 and completed and completed[0][groups_field]:
        first = completed[0][groups_field][0]
        unit = completed[0]['unit']
        if by_category and first['status'] not in ('new', 'absent') and {'product_id', 'product'} & set(frame):
            result.update(next_analysis='category_products',
                          category_focus={'category': first['category'], 'currency': unit})
            result['text'] += f'\n\nSonraki adım: {first["category"]} kategorisindeki ürünlerin kâr farkını göstereyim mi?'
        elif not by_category:
            if first['change'] < -.005 and 'quantity' in first['baseline'] and 'quantity' in first['current']:
                result['next_analysis'] = 'product_quantity'
                result['text'] += '\n\nSonraki adım: Kârı en çok düşen ürünün net satış adedi nasıl değişti, bakalım mı?'
            else:
                return _offer_product_sales(result, first, unit)
    return result


def product_quantity_answer(previous):
    """Öneri kabul edilince en çok düşen ürünün aynı dönemlerdeki net adedini göster."""
    row = previous['results'][0]['products'][0]
    before, after = row['baseline']['quantity'], row['current']['quantity']
    periods = previous['periods']
    label = row.get('label', row['product'])
    if before == after:
        observation = 'Kâr düşerken net satış adedi aynı kaldı.'
    else:
        observation = 'Kârla birlikte net satış adedi düştü.' if after < before else 'Kâr düşerken net satış adedi arttı.'
    result = {
        'status': 'ok', 'periods': periods, 'product': row['product'],
        'baseline_quantity': before, 'current_quantity': after, 'change': after - before,
        'next_analysis': None,
        'text': (f"{label} için net satış adedi {before} → {after}. Fark: {after - before:+d} adet.\n"
                 f"Dayanak: {periods['baseline_start']} – {periods['baseline_end']} ve "
                 f"{periods['current_start']} – {periods['current_end']} arasındaki adet toplamları.\n"
                 f'Yorum: {observation}'),
    }
    return _offer_product_sales(result, row, previous['results'][0]['unit'])


def _offer_product_sales(result, row, unit):
    label = row.get('label', row['product'])
    before, after = row['baseline']['sales'], row['current']['sales']
    periods = result['periods']
    result_text = (f'{label} için satış tutarı {_amount(before, unit)} → {_amount(after, unit)}. '
                   f'Fark {_signed_number(after - before)} {unit}.\n'
                   f'Dayanak: {periods["baseline_start"]} – {periods["baseline_end"]} ve '
                   f'{periods["current_start"]} – {periods["current_end"]} dönemlerinin satış toplamları.')
    return offer_details(result, f'{label} ürününün satış tutarı nasıl değişti, göstereyim mi?', result_text,
                         'Satış tutarını göster', 'Ürünün satış tutarını göster', kind='product_sales')



def _expense_findings(rows, ratio_lead, unit):
    """Toplamda kalan tutar ve satıştan kalan pay farklıysa iki bulguyu ayır."""
    lead = rows[0]
    if ratio_lead and ratio_lead['result'] == lead['result']:
        lead = ratio_lead
    label = lead.get('label', lead['product'])
    amount = _amount(abs(lead['result']), unit)
    if lead['result'] < 0:
        return [f'Bu dönemde giderler çıkınca hiçbir üründen para kalmadı. En düşük açık {label} ürününde, {amount}.']
    if lead['result'] == 0:
        return [f'Giderleri çıkınca {label} başa baş kaldı. Bu dönemde giderlerden sonra artıda kalan ürün yok.']

    tied = len(rows) > 1 and lead['result'] == rows[1]['result']
    if tied:
        total = f'İlk sıradaki ürünlerin her birinden {amount} kaldı.'
    else:
        total = f'{label} ürününden giderler çıktıktan sonra {amount} kaldı.'
    if ratio_lead is None or ratio_lead['result'] <= 0:
        return [total]

    ratio = f"%{_number(ratio_lead['margin_percent']).removesuffix(',00')}"
    if ratio_lead is lead:
        if len(rows) > 1:
            total += f' Satıştan kalan payı da {ratio} ile en yüksek.'
        else:
            total += f' Giderlerden sonra satış tutarının {ratio} kadarı kaldı.'
        return [total]

    ratio_label = ratio_lead.get('label', ratio_lead['product'])
    ratio_amount = _amount(ratio_lead['result'], unit)
    ratio_text = f'{ratio_label} ürününden {ratio_amount} kaldı. Satış parasının {ratio} kadarı sende kaldı.'
    if lead['margin_percent'] is not None:
        lead_ratio = f"%{_number(lead['margin_percent']).removesuffix(',00')}"
        ratio_text += f' {label} ürününde bu pay {lead_ratio}.'
    total_heading = 'En çok para bırakan ürünler' if tied else 'En çok para bırakan ürün'
    return [total_heading, total, '', 'Satışına göre daha çok para bırakan ürün', ratio_text]


def _expense_difference(rows, unit):
    """Eşit satışta kalan tutar farkını gider kalemleriyle açıkla."""
    if len(rows) < 2:
        return None
    lead, runner_up = rows[:2]
    gap = lead['result'] - runner_up['result']
    if (lead['sales'] <= 0 or lead['result'] <= 0 or gap < .005
            or not isclose(lead['sales'], runner_up['sales'], abs_tol=1e-9, rel_tol=0)):
        return None

    labels = (('product_cost', 'ürün maliyeti'), ('commission', 'komisyon'), ('shipping_cost', 'kargo'))
    differences = [(label, runner_up[field] - lead[field]) for field, label in labels]
    lower = [f'{label} {_amount(delta, unit)}' for label, delta in differences if delta >= .005]
    higher = [f'{label} {_amount(-delta, unit)}' for label, delta in differences if delta <= -.005]
    reasons = []
    if lower:
        reasons.append(' ve '.join(lower) + ' daha düşük')
    if higher:
        reasons.append(' ve '.join(higher) + ' daha yüksek')
    if not reasons:
        return None
    lead_name = lead.get('label', lead['product'])
    runner_name = runner_up.get('label', runner_up['product'])
    return (f'İki ürün de {_amount(lead["sales"], unit)} satış yaptı. {lead_name} ürününden, '
            f'{runner_name} ürününe göre {_amount(gap, unit)} daha fazla kaldı. '
            f'{lead_name} için ' + ', '.join(reasons) + '.')


def product_expense_answer(path, config, comparison):
    """Son tamamlanmış ayda ürün maliyeti, komisyon ve kargodan sonra kalanı göster."""
    period = {'start': comparison['current_start'], 'end': comparison['current_end']}
    result = {'status': 'unavailable', 'period': period, 'products': [], 'next_analysis': None}
    if config.contribution is None:
        return {**result, 'text': (
            'Giderlerden sonra ne kaldığını hesaplamak için ürün maliyeti, komisyon ve kargo '
            'sütunlarını eşleştirip bu tutarların dosyada nasıl yazıldığını belirtmen gerekiyor.'
        )}

    quality = prepare(read_input(path, config), config)
    result['warnings'] = [issue['message'] for issue in quality['issues']]
    if quality['status'] != 'ready':
        return {**result, 'text': 'Dosyadaki geçersiz satış satırları düzeltilince gider hesabını yapabilirim.'}

    # Ortak sipariş giderlerini tüm dosya üzerinden böl, ardından ilgili ayı seç.
    frame, issue = prepare_contribution(quality['frame'], config, quality)
    if issue:
        labels = {'date': 'tarih', 'order_id': 'sipariş numarası', 'product_id': 'ürün kimliği',
                  'quantity': 'adet', 'sales': 'satış', 'product_cost': 'ürün maliyeti',
                  'commission': 'komisyon', 'shipping_cost': 'kargo'}
        prefix = 'Eksik veya geçersiz alanlar: '
        if issue.startswith(prefix):
            fields = issue.removeprefix(prefix).split(', ')
            issue = prefix + ', '.join(labels.get(field, field) for field in fields)
        return {**result, 'text': issue}
    selected = apply_filters(frame, AnalysisFilters(**period))
    month = _month_label(period)
    if selected.empty:
        return {**result, 'status': 'insufficient_data',
                'text': f'Dosyada {month} dönemine ait satış satırı bulunamadı.'}
    unknown = int(selected['contribution'].isna().sum())
    if unknown:
        return {**result, 'text': (
            f'{month} döneminde {unknown} satış satırının maliyeti, komisyonu veya kargosu '
            'hesaplanamadı. Bu tutarlar tamamlandığında ürünleri karşılaştırabilirim.'
        )}

    unit = str(selected['currency'].iloc[0]) if 'currency' in selected else config.currency
    unit = 'TL' if unit == 'TRY' else unit
    rows = sorted(summarize_product_contribution(selected), key=lambda row: (-row['result'], row['product']))
    if 'product' in selected and 'product' not in quality['blocked_fields']:
        names = selected.groupby('product_id')['product'].unique()
        for row in rows:
            labels = names[row['product']]
            if len(labels) == 1:
                row['label'] = f"{labels[0]} ({row['product']})"

    margin_rows = [row for row in rows if row['margin_percent'] is not None]
    ratio_lead = max(margin_rows, key=lambda row: (row['margin_percent'], row['result']), default=None)
    lines = [month, '', *_expense_findings(rows, ratio_lead, unit)]
    difference = _expense_difference(rows, unit)
    if difference:
        lines.extend(['', difference])

    columns = ('sales', 'product_cost', 'commission', 'shipping_cost', 'result')
    table = [('Ürün', 'Satış', 'Maliyet', 'Komisyon', 'Kargo', 'Kalan', 'Satıştan kalan pay')]
    shown = rows[:10]
    if ratio_lead and ratio_lead not in shown:
        shown.append(ratio_lead)
    for row in shown:
        margin = row['margin_percent']
        table.append((row.get('label', row['product']),
                      *(_amount(row[key], unit) for key in columns),
                      f'%{_number(margin).removesuffix(",00")}' if margin is not None else '—'))
    lines.extend(['', 'Dosyadaki gider hesabı', *_aligned_table(table)])
    if len(rows) > len(shown):
        lines.append(f'Tabloda {len(rows)} üründen {len(shown)} tanesi gösteriliyor.')
    lines.append('Kalan tutar, satıştan ürün maliyeti, komisyon ve kargo çıkarılarak hesaplandı.')
    expenses = [('Ürün maliyeti', fsum(row['product_cost'] for row in rows)),
                ('Komisyon', fsum(row['commission'] for row in rows)),
                ('Kargo', fsum(row['shipping_cost'] for row in rows))]
    expenses.sort(key=lambda item: -item[1])
    answer = {**result, 'status': 'ok', 'unit': unit, 'products': rows, 'text': '\n'.join(lines)}
    if expenses[0][1] > 0:
        total = fsum(value for _, value in expenses)
        show_share = total > 0 and all(value >= 0 for _, value in expenses)
        table = [('Gider kalemi', 'Tutar', 'Toplam giderde pay')]
        table.extend((label, _amount(value, unit), f'%{_number(value / total * 100)}' if show_share else '—')
                     for label, value in expenses)
        return offer_details(answer, f'{month} gider dağılımını göstereyim mi?',
                             '\n'.join([f'{month} gider dağılımı.',
                                        'Dayanak: Önceki hesaptaki ürün maliyeti, komisyon ve kargo toplamları.',
                                        *_aligned_table(table)]),
                             'Gider dağılımını göster', 'Giderleri göster', kind='expense_breakdown')
    return answer
