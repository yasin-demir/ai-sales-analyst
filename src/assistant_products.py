"""Doğrulanmış satış kayıtlarından sohbet için ürün kârı ve gider cevapları üretir."""
from dataclasses import replace
from math import fsum, isclose
from pathlib import Path

from .contribution import compare_product_contribution, prepare_contribution, summarize_product_contribution
from .importing import prepare, read_input
from .questions import AnalysisFilters, apply_filters
from .sales_assistant import _aligned_table, _amount, _month_label, _number, _signed_number


def product_profit_answer(path, config, comparison):
    """Ürün kâr farkını para birimi başına ayrı hesapla ve cevap dayanağını hazırla."""
    quality = prepare(read_input(path, config), config)
    frame = quality['frame'].drop(columns=quality['blocked_fields'], errors='ignore')
    notes = [issue['message'] for issue in quality['issues']]
    result = {'status': 'unavailable', 'periods': comparison, 'results': [],
              'warnings': notes, 'next_analysis': None}
    if quality['status'] != 'ready':
        return {**result, 'text': 'Veri doğrulaması tamamlanamadı.\n' + '\n'.join(notes)}
    product_key = 'product_id' if 'product_id' in frame else 'product'
    if not {'date', 'profit', product_key}.issubset(frame):
        return {**result, 'text': 'Bu karşılaştırma için tarih, kâr ve ürün kimliği veya ürün adı gerekli.'}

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
        'her dönem için ürün bazında toplandı.',
    ]
    for unit, part in sections:
        counts = [int(part.index.isin(period.index).sum()) for period in (baseline, current)]
        analysis = compare_product_contribution(part, comparison, profit_config,
                                                group_by=[product_key], include_orders=False)
        if analysis['status'] != 'ok':
            result['results'].append({'unit': unit, 'status': 'insufficient_data', 'records': counts})
            lines.append(f'{unit}: Her iki dönemde de kayıt bulunmalı. Kayıt sayıları: {counts[0]} → {counts[1]}.')
            continue

        rows = analysis['products']
        total_change = analysis['change']
        if not isclose(fsum(row['change'] for row in rows), total_change, rel_tol=1e-9, abs_tol=.005):
            raise RuntimeError('Ürün kâr farkları dönem toplamıyla uzlaşmadı.')
        if product_key == 'product_id' and 'product' in part:
            # Aynı barkodda ad değişirse hesabı bölme. Adı yalnızca tek anlamlıysa göster.
            names = part.groupby(product_key)['product'].unique()
            for row in rows[:5] + rows[-5:]:
                labels = names[row['product']]
                if len(labels) == 1:
                    row['label'] = f"{labels[0]} ({row['product']})"

        declining = [row for row in rows[:5] if row['change'] < -.005]
        displayed = declining or [row for row in rows[-5:][::-1] if row['change'] > .005]
        result['results'].append({'unit': unit, 'status': 'ok', 'records': counts,
                                  'baseline': analysis['baseline']['result'],
                                  'current': analysis['current']['result'],
                                  'change': total_change, 'products': displayed,
                                  'remaining_change': total_change - fsum(row['change'] for row in displayed)})
        lines.append(f"{unit} | Kayıt: {counts[0]} → {counts[1]}. "
                     f"Net kâr: {_number(analysis['baseline']['result'])} → "
                     f"{_number(analysis['current']['result'])}. Fark: {_signed_number(total_change)}.")
        if any(row['status'] in ('new', 'absent') for row in displayed):
            lines.append('Bir dönemde görünmeyen ürünün katkısı, dosyadaki dönem toplamında sıfırdır.')
        if not declining:
            lines.append('Kârı düşen ürün bulunmadı.' if not displayed else
                         'Kârı düşen ürün bulunmadı. En yüksek artışlar:')
        for row in displayed:
            lines.append(f"• {row.get('label', row['product'])}: {_number(row['baseline']['result'])} → "
                         f"{_number(row['current']['result'])} {unit}; fark {_signed_number(row['change'])} {unit}.")
        if displayed:
            lines.append(f"Diğer ürünlerin toplam farkı: "
                         f"{_signed_number(result['results'][-1]['remaining_change'])} {unit}.")
    completed = [entry for entry in result['results'] if entry['status'] == 'ok']
    if completed:
        result['status'] = 'ok' if len(completed) == len(result['results']) else 'partial'
    if len(result['results']) == 1 and completed and completed[0]['products']:
        first = completed[0]['products'][0]
        if first['change'] < -.005 and 'quantity' in first['baseline'] and 'quantity' in first['current']:
            result['next_analysis'] = 'product_quantity'
    if scope.empty:
        lines.append('Seçilen dönemlerde kayıt bulunamadı.')
    elif not completed:
        result['status'] = 'insufficient_data'
    lines.extend(f'Uyarı: {note}' for note in notes if note)
    if result['next_analysis'] == 'product_quantity':
        lines.append('Kârı en çok düşen ürünün net satış adedi nasıl değişti, bakalım mı?')
    result['text'] = '\n'.join(lines)
    return result


def product_quantity_answer(previous):
    """Öneri kabul edilince en çok düşen ürünün aynı dönemlerdeki net adedini göster."""
    row = previous['results'][0]['products'][0]
    before, after = row['baseline']['quantity'], row['current']['quantity']
    periods = previous['periods']
    label = row.get('label', row['product'])
    return {
        'status': 'ok', 'periods': periods, 'product': row['product'],
        'baseline_quantity': before, 'current_quantity': after, 'change': after - before,
        'next_analysis': None,
        'text': (f"{label} için net satış adedi {before} → {after}. Fark: {after - before:+d} adet.\n"
                 f"Dayanak: {periods['baseline_start']} – {periods['baseline_end']} ve "
                 f"{periods['current_start']} – {periods['current_end']} arasındaki adet toplamları."),
    }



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
    return {**result, 'status': 'ok', 'unit': unit, 'products': rows, 'text': '\n'.join(lines)}
