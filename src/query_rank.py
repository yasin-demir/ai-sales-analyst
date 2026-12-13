"""Bir ölçüyü ürün, kategori veya bölge bazında gruplayıp sıralar (query aracının group_by kolu).

Rakamlar dosyadan pandas ile hesaplanır. Kurallar:
- Farklı para birimleri tek sıralamada toplanmaz; her birim ayrı sıralanır.
- Etiketi boş satırlara uydurma etiket verilmez; dışarıda kalırlar ve sayıları cevapta söylenir.
- Pay, gösterilen satırların değil bütün grupların toplamına göre hesaplanır.
"""
from dataclasses import replace
from pathlib import Path

from .importing import prepare, read_input
from .questions import apply_filters
from .returns import returns_note
from .sales_assistant import _amount, _number

# Ölçü → (dosyadaki ortak alan, Türkçe ad, para mı?)
RANK_METRICS = {
    'sales': ('sales', 'Satış tutarı', True),
    'profit': ('profit', 'Kâr', True),
    'units': ('quantity', 'Satılan adet', False),
    'orders': ('order_id', 'Sipariş sayısı', False),
}
# Grup → (aranan ortak alanlar sırasıyla, Türkçe ad)
GROUPS = {
    'product': (('product', 'product_id'), 'Ürün'),
    'category': (('category',), 'Kategori'),
    'region': (('region',), 'Bölge'),
}
# only argümanı: listeyi işarete göre süzer ('yalnızca zarar eden ürünler').
SIGNS = ('negative', 'positive')


def sign_word(metric, only, *, change=False):
    """'zararda olan', 'kârda olan', 'düşen', 'artan'… Başlıkta ve 'hiç yok' cümlesinde kullanılır."""
    negative = only == 'negative'
    if change:
        return 'düşen' if negative else 'artan'
    if metric in ('profit', 'margin'):
        return 'zararda olan' if negative else 'kârda olan'
    return 'değeri sıfırın altında olan' if negative else 'değeri sıfırın üstünde olan'


def keep_sign(values, only):
    """Seçilen işaretteki değerler için True. Sıfır (başabaş) iki tarafa da girmez."""
    return values < 0 if only == 'negative' else values > 0


def _period_label(period):
    return period['start'] if period['start'] == period['end'] else f"{period['start']} – {period['end']}"


def _count(value, unit):
    return f'{_number(value).removesuffix(",00")} {unit}'


def _formatter(metric, unit):
    if metric == 'units':
        return lambda value: _count(value, 'adet')
    if metric == 'orders':
        return lambda value: _count(value, 'sipariş')
    return lambda value: _amount(value, unit)


def _table(header, rows):
    """Sıra sağa, etiket sola, rakamlar sağa hizalı düz metin tablo."""
    table = [header, *rows]
    widths = [max(len(row[i]) for row in table) for i in range(len(header))]
    lines = ['  '.join(cell.ljust(width) if i == 1 else cell.rjust(width)
                       for i, (cell, width) in enumerate(zip(row, widths))) for row in table]
    return [lines[0], '─' * len(lines[0]), *lines[1:]]


def load_period_frame(path, config, period, metric, extra_fields=(), *, purpose):
    """(dönemdeki satırlar, None) veya (None, kullanıcıya gösterilecek neden). Sıralama ve trend ortak kullanır."""
    field, metric_label, monetary = RANK_METRICS[metric]
    mapping = config.mapping
    if not config.mapping_reviewed or 'date' not in mapping:
        return None, 'Bu hesap için tarih sütununu eşleyip onayla.'
    if field not in mapping:
        return None, f'{metric_label} için gereken sütun dosya ayarlarında eşlenmemiş; {purpose} yapamıyorum.'
    fields = {'date', field, *extra_fields} | ({'currency'} if monetary and 'currency' in mapping else set())
    scoped = replace(config, mapping={key: value for key, value in mapping.items() if key in fields})
    raw = read_input(path, scoped)
    missing = set(scoped.mapping.values()) - set(raw.columns)
    if missing:
        return None, 'Eşlenen sütunlar dosyada bulunamadı: ' + ', '.join(sorted(missing))
    if raw.empty:  # filtre bütün satırları dışarıda bıraktı
        return None, f'{_period_label(period)} aralığı için dosyada kayıt yok.'
    quality = prepare(raw, scoped, require_sales=False)
    if quality['status'] != 'ready':
        return None, 'Dosyadaki tarih veya rakamlar doğrulanamadı. Eşlemeyi ve dosyayı kontrol et.'
    frame = apply_filters(quality['frame'], {'start': period['start'], 'end': period['end']})
    if frame.empty:
        return None, f'{_period_label(period)} aralığı için dosyada kayıt yok.'
    return frame, None


def ranked_answer(path, config, period, metric, group_by, *, order='desc', limit=10, returns_rule=None,
                  whole_file=False, only=None):
    """{'status', 'period', 'rankings': [...], 'text'} döndür. Hesaplanamazsa status 'unavailable' ve nedeni."""
    result = {'status': 'unavailable', 'period': period, 'rankings': []}
    if metric not in RANK_METRICS or group_by not in GROUPS:
        return {**result, 'text': 'Bu ölçü veya grup için sıralama desteklenmiyor.'}
    field, metric_label, monetary = RANK_METRICS[metric]
    candidates, group_label = GROUPS[group_by]
    mapping = config.mapping
    group_field = next((name for name in candidates if name in mapping), None)
    if field in mapping and group_field is None:
        return {**result, 'text': f'Dosya ayarlarında {group_label.lower()} sütunu eşlenmemiş; '
                                  f'{group_label.lower()} bazında sıralama yapamıyorum.'}
    frame, error = load_period_frame(path, config, period, metric, {group_field} - {None},
                                     purpose=f'{group_label.lower()} bazında {metric_label.lower()} sıralaması')
    if error:
        return {**result, 'text': error}

    notes = []
    unlabeled = int(frame[group_field].isna().sum())
    if unlabeled:
        notes.append(f'{unlabeled} kaydın {group_label.lower()} bilgisi boş; bu kayıtlar sıralamaya katılmadı.')
        frame = frame.loc[frame[group_field].notna()]
    if metric == 'orders':
        empty_ids = int(frame.order_id.isna().sum())
        if empty_ids:
            notes.append(f'{empty_ids} kaydın sipariş numarası boş; bu kayıtlar sayılmadı.')
    returns_text = returns_note(path, config, period, returns_rule, [field])
    if returns_text:
        notes.append(returns_text)

    default_unit = config.currency or 'dosya birimi'
    if monetary and 'currency' in frame:
        parts = list(frame.groupby('currency', sort=True))
    else:
        parts = [(default_unit, frame)]

    rankings, blocks = [], []
    for unit_code, part in parts:
        unit = 'TL' if unit_code == 'TRY' else str(unit_code)
        grouped = part.groupby(group_field, sort=False)[field]
        values = grouped.nunique() if metric == 'orders' else grouped.sum()
        total = part[field].nunique() if metric == 'orders' else part[field].sum()
        table = values.rename('value').reset_index().rename(columns={group_field: 'label'})
        table['label'] = table['label'].astype(str)
        table = table.sort_values('label', kind='stable').sort_values('value', ascending=order == 'asc',
                                                                       kind='stable')
        all_groups = len(table)
        if only:
            table = table.loc[keep_sign(table.value, only)]
        shown = table.head(limit)
        share = metric != 'profit' and total > 0
        rows = [{'rank': rank, 'label': row.label, 'value': float(row.value),
                 'share_percent': float(row.value / total * 100) if share else None}
                for rank, row in enumerate(shown.itertuples(index=False), 1)]
        rankings.append({'metric': metric, 'group_by': group_by, 'order': order, 'limit': limit,
                         'unit': unit, 'total': float(total), 'total_groups': all_groups, 'records': len(part),
                         'rows': rows, **({'only': only, 'matching_groups': len(table)} if only else {})})

        fmt = _formatter(metric, unit)
        direction = 'en yüksekten' if order == 'desc' else 'en düşükten'
        shown_text = (f'{len(table)} {group_label.lower()}ün tamamı' if group_by == 'product' else
                      f'{len(table)} {group_label.lower()}nin tamamı') if len(rows) == len(table) else \
            f'{len(table)} {group_label.lower()} içinden ilk {len(rows)}'
        if only:
            word = sign_word(metric, only)
            shown_text = f'{all_groups} {group_label.lower()} içinden {word} {len(table)}' + (
                f'; ilk {len(rows)} gösteriliyor' if len(rows) < len(table) else '')
        span = (f'Dosyadaki tüm dönem ({_period_label(period)}; soruda dönem belirtilmediği için)'
                if whole_file else _period_label(period))
        heading = f'{span} · {group_label} sıralaması ({metric_label}, {direction}): {shown_text}.'
        if len(parts) > 1:
            heading += f' Para birimi: {unit}.'
        header = ['Sıra', group_label, metric_label] + (['Pay'] if share else [])
        body = [[str(row['rank']), row['label'], fmt(row['value'])]
                + ([f"%{_number(row['share_percent'])}"] if share else []) for row in rows]
        if rows:
            lines = [heading, '', *_table(header, body)]
        else:
            lines = [heading, f'Bu dönemde {sign_word(metric, only)} {group_label.lower()} yok.']
        if share and len(table) > len(rows):
            covered = sum(row['value'] for row in rows) / total * 100
            lines.append(f'Listelenen {len(rows)} {group_label.lower()}, toplamın %{_number(covered)} payını '
                         f'oluşturuyor (toplam: {fmt(total)}).')
        if metric == 'profit' and not only:
            losing = int((table.value < 0).sum())
            if losing:
                lines.append(f'{losing} {group_label.lower()} bu dönemde zararda (kârı sıfırın altında).')
        if metric == 'orders' and group_by != 'region':
            lines.append('Bir sipariş birden fazla gruptaki ürünü içerebilir; paylar toplanınca %100\'ü geçebilir.')
        blocks.append('\n'.join(lines))

    verb = 'benzersiz sipariş numaralarını saydım' if metric == 'orders' else 'topladım'
    source = (f'Dayanak: {Path(path).name} dosyasındaki “{mapping[field]}” sütununu “{mapping[group_field]}” '
              f'sütununa göre gruplayıp {verb}; {sum(r["records"] for r in rankings)} kayıt.')
    text = '\n\n'.join(blocks + [source] + notes)
    return {**result, 'status': 'ok', 'rankings': rankings, 'text': text}
