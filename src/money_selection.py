"""Para ölçülerinin yuvaları (17 Aralık 2026 kalıbı, eval/ALTIN_CEVAPLAR_TASLAK_16ARALIK.md #12, #13).

Girdi: run_tool_calls'ın bir para ölçüsü sonucu, onun v2 sonucu ve Trendyol ekstresinin para tablosu
(trendyol_money_table.read_money_table). Rakamlar aracın kendi hesabıyla (query_money) aynı satırlardan toplanır.

  hakediş     tek rakam + fiş: satış, iade, komisyon, kargo, diğer kesintiler (adlarıyla), sonu hakediş. Kıyas yok:
              soru "ne geçti", cevabın ikinci satırı "kâr değil" uyarısıdır.
  kesintiler  komisyon, kargo, kupon, stopaj, mağaza kesintileri: tutar + önceki eşit dönem; komisyonda satışa
              oranı iki dönem için; ürüne bağlanabilenlerde ürün tablosu (ilk 5 + Diğer).

Kapsam: tek dönem toplamı, iki dönem kıyası (önceki dönem yerine sorulan dönemle), ay ay seyir ve ürünlere göre
sıralama (ürüne bağlanabilen kalemlerde) — 18 Aralık. Ürün ya da kategori süzgeçli toplam ve kıyas (ürüne
bağlanabilen kalemlerde, 19 Aralık): yalnız o ürünlerin satırları; komisyon oranı yazılmaz.
"""
from .answer_selection import _aligned, _extremes, _full_months, _month_end, _previous, _span
from .contracts_v2 import MAX_TABLE_ROWS, Selection, UnknownRows
from .query_money import FILTER_COLUMNS, ITEM_LABELS, SPECS, _in, _rows, _value, unknown_rows

OTHER = 'Diğer'
RECEIPT = ('sales', 'returns', 'commission', 'shipping')  # fişte ayrı satır; gerisi "Diğer kesintiler"
PRODUCT_LINKED = ('commission', 'shipping', 'discounts')


def _number(value):
    value = round(float(value), 2)
    return int(value) if value.is_integer() else value


def _receipt(rows, old=None):
    """Hakediş fişinin satırları: kalem → işaretli tutar (gelir artı, kesinti eksi), 'other' diğer kalemlerin
    toplamı; other_items diğer kalemlerin adları. old: kıyasta önceki dönemin satırları; her satıra 'before' girer,
    yalnız bir dönemde olan kalem öbüründe 0 yazılır."""
    items = rows.groupby('item')['amount'].sum().round(2)
    past = old.groupby('item')['amount'].sum().round(2) if old is not None else None
    seen = lambda item: items.get(item, 0) != 0 or (past is not None and past.get(item, 0) != 0)  # noqa: E731
    def row(label, now, then):
        return {'label': label, 'amount': _number(now), **({'before': _number(then)} if past is not None else {})}
    table = [row(item, items.get(item, 0), past.get(item, 0) if past is not None else 0)
             for item in RECEIPT if seen(item)]
    known = set(items.index) | (set(past.index) if past is not None else set())
    order = [*ITEM_LABELS, *sorted(known - set(ITEM_LABELS))]  # fişin bilinen sırası
    rest = [item for item in order if item in known and item not in RECEIPT and seen(item)]
    if rest:
        table.append(row('other', sum(items.get(item, 0) for item in rest),
                         sum(past.get(item, 0) for item in rest) if past is not None else 0))
    return table, rest


def _product_table(rows, spec, limit=MAX_TABLE_ROWS):
    by = rows.groupby('product')['amount'].sum().map(lambda amount: -amount if spec.cost else amount).round(2)
    by = by[by != 0].sort_values(ascending=False, kind='stable')
    if by.empty:
        return None
    line = lambda label, value, products=1: {'label': str(label), 'amount': _number(value),  # noqa: E731
                                             'products': products}
    if len(by) <= limit:
        return {'type': 'money_products', 'rows': [line(label, value) for label, value in by.items()]}
    top, rest = by.iloc[:limit - 1], by.iloc[limit - 1:]
    return {'type': 'money_products', 'rows': [line(label, value) for label, value in top.items()]
            + [line(OTHER, rest.sum(), len(rest))]}


def _sales(frame, span):
    sold = _in(_rows(frame, SPECS['payout'], False), span['start'], span['end'])
    return float(sold.loc[sold['item'] == 'sales', 'amount'].sum())


def _trend(item, frame, spec, period, file):
    """Ay ay para kalemi: tam aylar; ekstrede hiç satırı olmayan ay boş (not), satırı olup kalemi olmayan ay 0."""
    full = _full_months(period['start'], period['end'])
    if len(full) < 2:
        return None
    period = _span(f'{full[0]}-01', _month_end(full[-1]).isoformat())
    every, store = _rows(frame, SPECS['payout'], False), _rows(frame, spec, False)
    figures, gaps = [], []
    for month in full:
        start, end = f'{month}-01', _month_end(month).isoformat()
        if _in(every, start, end).empty:
            gaps.append(month)
            figures.append({'metric': item['metric'], 'label': month, 'value': None})
            continue
        rows = _in(store, start, end)
        figures.append({'metric': item['metric'], 'label': month,
                        'value': _number(_value(rows, spec)) if not rows.empty else 0})
    if sum(f['value'] is not None for f in figures) < 2:
        return None
    return Selection.model_validate({
        'kind': 'trend', 'state': 'ok', 'period': period, 'file': _span(file['start'], file['end']),
        'answer': figures, 'comparison': _extremes(figures), 'chart': {'type': 'line', 'figures': figures},
        'note': {'type': 'missing_months', 'months': gaps, 'outside_file': []} if gaps else None,
        'buttons': [{'action': 'pick_month'}]})


def _ranking(item, frame, spec, period, file):
    """Ürünlere göre para kalemi: en büyük önce (ya da istenirse en küçük); tablo sorulan kadar, fazlası Diğer."""
    request = item['request']
    rows = _in(_rows(frame, spec, True), period['start'], period['end'])
    by = rows.groupby('product')['amount'].sum().map(lambda amount: -amount if spec.cost else amount).round(2)
    by = by[by != 0]
    if by.empty:
        return None
    ascending = request.get('order') == 'asc'
    by = by.rename_axis('product').reset_index().sort_values(['amount', 'product'], ascending=[ascending, True])
    labels = list(by['product'][:request.get('limit') or len(by)])
    figures = [{'metric': item['metric'], 'label': str(label), 'value': _number(value)}
               for label, value in zip(by['product'], by['amount']) if label in labels]
    table = _product_table(rows.loc[rows['product'].isin(labels)], spec)
    if table is not None and ascending:
        table['rows'] = sorted(table['rows'], key=lambda row: (row['products'] > 1, row['amount']))
    return Selection.model_validate({
        'kind': 'ranking', 'state': 'ok', 'period': period, 'file': _span(file['start'], file['end']),
        'answer': figures, 'table': table, 'chart': {'type': 'hbar', 'figures': figures},
        'buttons': [{'action': 'pick_month'}]})


def _filters(item):
    """query_filters'ın uyguladığı süzgeçler → {alan: etiketler}; ekstrede karşılığı olmayan alan (bölge) varsa None."""
    found = {}
    for applied in item.get('filters') or []:
        if applied['field'] not in FILTER_COLUMNS:
            return None
        found.setdefault(applied['field'], []).extend(applied['labels'])
    return found


def _filtered(item, frame, spec, file, filters):
    """Süzgeçli para kalemi: yalnız o ürünlerin (kategorinin) satırları; önceki eşit dönemle ya da sorulan dönemle.
    Birden çok ürün varsa ürün tablosu."""
    metric = item['metric']
    period = _span(max(item['period']['start'], file['start']), min(item['period']['end'], file['end']))
    linked = _rows(frame, spec, True, filters)
    rows = _in(linked, period['start'], period['end'])
    if rows.empty:
        return None
    value = _value(rows, spec)
    fields = {'kind': 'total', 'state': 'ok', 'period': period, 'file': _span(file['start'], file['end']),
              'answer': [{'metric': metric, 'value': _number(value)}],
              'scope': [{'field': field, 'labels': labels} for field, labels in filters.items()],
              'buttons': [{'action': 'pick_month'}]}
    if 'compare_to' in item:
        before = _span(item['compare_to']['start'], item['compare_to']['end'])
    else:
        before = _previous(period, file)
    if before is not None:
        old = _in(linked, before['start'], before['end'])
        if not old.empty:
            fields['comparison'] = {'type': 'change', 'metric': metric, 'before': _number(_value(old, spec)),
                                    'after': _number(value), 'before_period': before, 'after_period': period}
        elif 'compare_to' in item:
            return None  # sorulan önceki dönemde bu ürünlerde kalem yok: eski yol söyler
    if rows['product'].nunique() > 1:
        table = _product_table(rows, spec)
        if table:
            fields['table'] = table
    return Selection.model_validate(fields)


def _month_end_items(now, head, whole):
    """Sorulan dönemin başında (head) olmayan ama tamamında (whole) olan, şimdiki dönemde de görünen kalem var mı:
    ekstre o kalemi ay sonunda tek satır yazmış, baş kıyası haksız olur. Baş boşsa da True."""
    if head.empty:
        return True
    seen = lambda rows: set(rows.loc[rows['amount'] != 0, 'item'])  # noqa: E731
    return bool((seen(now) & seen(whole)) - seen(head))


def _payout_comparison(item, frame, fields, period):
    """Hakediş kıyası (19 Aralık): tek fiş, her kalemin yanında önceki dönemin tutarı. Gün sayısı farklıysa sorulan
    dönemin aynı uzunluktaki başıyla (kalemi ay sonunda tek satır yazılmışsa sorulan dönemin tamamıyla)."""
    every = _rows(frame, SPECS['payout'], False)
    asked = _span(item['compare_to']['start'], item['compare_to']['end'])
    before = _aligned(period, asked)
    if before is None:
        return None  # şimdiki dönem daha uzun: eski yol söyler
    now = _in(every, period['start'], period['end'])
    if before == asked or _month_end_items(now, _in(every, before['start'], before['end']),
                                           _in(every, asked['start'], asked['end'])):
        before, asked = asked, None
    old = _in(every, before['start'], before['end'])
    if old.empty:
        return None  # sorulan önceki dönemde ekstre satırı yok: eski yol söyler
    rows, other = _receipt(_in(every, period['start'], period['end']), old)
    fields['comparison'] = {'type': 'change', 'metric': 'payout', 'before': _number(_value(old, SPECS['payout'])),
                            'after': fields['answer'][0]['value'], 'before_period': before, 'after_period': period,
                            **({'asked_period': asked} if asked else {})}
    fields['table'] = {'type': 'receipt', 'rows': rows, 'other_items': other}
    fields['buttons'] = [{'action': 'show_products'}]
    return Selection.model_validate(fields)


def select_money(item, v2_result, frame):
    """Bir para sonucunun yuvaları ve güvenilirliği (tahmini mi, tanınmayan satır var mı); kapsam dışıysa None."""
    selection = _select_money(item, v2_result, frame)
    if selection is None:
        return None
    spans = [selection.period.model_dump()]
    if selection.comparison is not None and selection.comparison.type == 'change':
        spans.append(selection.comparison.before_period.model_dump())
    unknown = unknown_rows(frame, *spans)
    return selection.model_copy(update={
        'estimated': _estimated(selection, item, frame, spans),
        'unknown_rows': UnknownRows(rows=unknown['rows'], amount=_number(unknown['amount'])) if unknown else None})


def _estimated(selection, item, frame, spans):
    """'answer': gösterilen rakam ürün satırlarından ve tahmini; 'table': toplam ekstreden, yalnız dağılım tahmini."""
    spec, ranking = SPECS[item['metric']], selection.kind == 'ranking'
    if item['metric'] not in PRODUCT_LINKED or not (ranking or selection.scope or selection.table):
        return None
    filters = {scope.field: scope.labels for scope in selection.scope} or None
    rows = _rows(frame, spec, True, filters)
    guessed = sum(_in(rows[rows['estimated']], span['start'], span['end'])['amount'].abs().sum()
                  for span in (spans if selection.scope else spans[:1]))
    if guessed < 0.5:
        return None
    return 'answer' if ranking or selection.scope else 'table'


def _select_money(item, v2_result, frame):
    """Bir para sonucunun yuvaları ya da kapsam dışıysa None. frame: para tablosu."""
    request, metric = item['request'], item['metric']
    group = request.get('group_by')
    filters = _filters(item)
    if (v2_result is None or v2_result['coverage'] is None or v2_result['state'] != 'ok' or metric not in SPECS
            or group not in (None, 'month', 'product') or request.get('breakdown')
            or (request.get('filters') and (filters is None or group or metric not in PRODUCT_LINKED))
            or ('compare_to' in request and group) or item['answer'].get('status') != 'ok' or frame is None):
        return None
    spec = SPECS[metric]
    if filters:
        return _filtered(item, frame, spec, v2_result['coverage']['file'], filters)
    file = v2_result['coverage']['file']
    period = _span(max(item['period']['start'], file['start']), min(item['period']['end'], file['end']))
    if group == 'month':
        return _trend(item, frame, spec, period, file)
    if group == 'product':
        return _ranking(item, frame, spec, period, file) if metric in PRODUCT_LINKED else None
    store = _in(_rows(frame, spec, False), period['start'], period['end'])
    if store.empty:
        return None
    value = _value(store, spec)
    fields = {'kind': 'total', 'state': 'ok', 'period': period, 'file': _span(file['start'], file['end']),
              'answer': [{'metric': metric, 'value': _number(value)}]}
    if metric == 'payout' and 'compare_to' in request:
        return _payout_comparison(item, frame, fields, period)
    if metric == 'payout':
        rows, other = _receipt(_in(_rows(frame, SPECS['payout'], False), period['start'], period['end']))
        fields['table'] = {'type': 'receipt', 'rows': rows, 'other_items': other}
        fields['buttons'] = [{'action': 'show_products'}]
        return Selection.model_validate(fields)
    asked = None
    if 'compare_to' in request:
        # Gün sayısı farklıysa sorulan dönemin aynı uzunluktaki başıyla (8 günlük Aralık → 1–8 Kasım), satıştaki gibi.
        # Ekstre o kalemi ayda tek satır yazdıysa (ay sonu toplamı) başı hesaplanamaz: sorulan dönemin tamamıyla
        # kıyaslanır, yazıcı gün sayısının farklı olduğunu ayrıca söyler.
        asked = _span(item['compare_to']['start'], item['compare_to']['end'])
        before = _aligned(period, asked)
        if before is None:
            return None  # şimdiki dönem daha uzun: eski yol söyler
        if before == asked or _in(_rows(frame, spec, False), before['start'], before['end']).empty:
            before, asked = asked, None
    else:
        before = _previous(period, file)
    if before is not None:
        old = _in(_rows(frame, spec, False), before['start'], before['end'])
        if not old.empty:
            fields['comparison'] = {'type': 'change', 'metric': metric, 'before': _number(_value(old, spec)),
                                    'after': _number(value), 'before_period': before, 'after_period': period,
                                    **({'asked_period': asked} if asked else {})}
        elif 'compare_to' in request:
            return None  # sorulan önceki dönemde bu kalem yok: eski yol söyler
        if 'comparison' in fields:
            if metric == 'commission':
                now_sales, old_sales = _sales(frame, period), _sales(frame, before)
                if now_sales > 0 and old_sales > 0:
                    fields['commission_rate'] = {'before': round(_value(old, spec) * 100 / old_sales, 1),
                                                 'after': round(value * 100 / now_sales, 1)}
    if metric in PRODUCT_LINKED:
        table = _product_table(_in(_rows(frame, spec, True), period['start'], period['end']), spec)
        if table:
            fields['table'] = table
    fields['buttons'] = [{'action': 'pick_month'}]  # ürün listesi cevapta çizildi (18 Aralık)
    return Selection.model_validate(fields)
