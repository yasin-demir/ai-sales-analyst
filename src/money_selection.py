"""Para ölçülerinin yuvaları (17 Aralık 2026 kalıbı, eval/ALTIN_CEVAPLAR_TASLAK_16ARALIK.md #12, #13).

Girdi: run_tool_calls'ın bir para ölçüsü sonucu, onun v2 sonucu ve Trendyol ekstresinin para tablosu
(trendyol_money_table.read_money_table). Rakamlar aracın kendi hesabıyla (query_money) aynı satırlardan toplanır.

  hakediş     tek rakam + fiş: satış, iade, komisyon, kargo, diğer kesintiler (adlarıyla), sonu hakediş. Kıyas yok:
              soru "ne geçti", cevabın ikinci satırı "kâr değil" uyarısıdır.
  kesintiler  komisyon, kargo, kupon, stopaj, mağaza kesintileri: tutar + önceki eşit dönem; komisyonda satışa
              oranı iki dönem için; ürüne bağlanabilenlerde ürün tablosu (ilk 5 + Diğer).

Kapsam: tek dönem toplamı, süzgeçsiz. Kıyas, aylık seyir ve ürün sıralaması eski yolda.
"""
from .answer_selection import _previous, _span
from .contracts_v2 import MAX_TABLE_ROWS, Selection
from .query_money import ITEM_LABELS, SPECS, _in, _rows, _value

OTHER = 'Diğer'
RECEIPT = ('sales', 'returns', 'commission', 'shipping')  # fişte ayrı satır; gerisi "Diğer kesintiler"
PRODUCT_LINKED = ('commission', 'shipping', 'discounts')


def _number(value):
    value = round(float(value), 2)
    return int(value) if value.is_integer() else value


def _receipt(rows):
    """Hakediş fişinin satırları: kalem → işaretli tutar (gelir artı, kesinti eksi), 'other' diğer kalemlerin
    toplamı; other_items diğer kalemlerin adları."""
    items = rows.groupby('item')['amount'].sum().round(2)
    table = [{'label': item, 'amount': _number(items[item])} for item in RECEIPT if items.get(item, 0) != 0]
    order = [*ITEM_LABELS, *sorted(set(items.index) - set(ITEM_LABELS))]  # fişin bilinen sırası
    rest = items[[item for item in order if item in items.index and item not in RECEIPT and items[item] != 0]]
    if not rest.empty:
        table.append({'label': 'other', 'amount': _number(rest.sum())})
    return table, list(rest.index)


def _product_table(rows, spec):
    by = rows.groupby('product')['amount'].sum().map(lambda amount: -amount if spec.cost else amount).round(2)
    by = by[by != 0].sort_values(ascending=False, kind='stable')
    if by.empty:
        return None
    line = lambda label, value, products=1: {'label': str(label), 'amount': _number(value),  # noqa: E731
                                             'products': products}
    if len(by) <= MAX_TABLE_ROWS:
        return {'type': 'money_products', 'rows': [line(label, value) for label, value in by.items()]}
    top, rest = by.iloc[:MAX_TABLE_ROWS - 1], by.iloc[MAX_TABLE_ROWS - 1:]
    return {'type': 'money_products', 'rows': [line(label, value) for label, value in top.items()]
            + [line(OTHER, rest.sum(), len(rest))]}


def _sales(frame, span):
    sold = _in(_rows(frame, SPECS['payout'], False), span['start'], span['end'])
    return float(sold.loc[sold['item'] == 'sales', 'amount'].sum())


def select_money(item, v2_result, frame):
    """Bir para sonucunun yuvaları ya da kapsam dışıysa None. frame: para tablosu."""
    request, metric = item['request'], item['metric']
    if (v2_result is None or v2_result['coverage'] is None or v2_result['state'] != 'ok' or metric not in SPECS
            or request.get('group_by') or request.get('breakdown') or request.get('filters')
            or 'compare_to' in request or item['answer'].get('status') != 'ok' or frame is None):
        return None
    spec = SPECS[metric]
    file = v2_result['coverage']['file']
    period = _span(max(item['period']['start'], file['start']), min(item['period']['end'], file['end']))
    store = _in(_rows(frame, spec, False), period['start'], period['end'])
    if store.empty:
        return None
    value = _value(store, spec)
    fields = {'kind': 'total', 'state': 'ok', 'period': period, 'file': _span(file['start'], file['end']),
              'answer': [{'metric': metric, 'value': _number(value)}]}
    if metric == 'payout':
        rows, other = _receipt(_in(_rows(frame, SPECS['payout'], False), period['start'], period['end']))
        fields['table'] = {'type': 'receipt', 'rows': rows, 'other_items': other}
        fields['buttons'] = [{'action': 'show_products'}]
        return Selection.model_validate(fields)
    before = _previous(period, file)
    if before is not None:
        old = _in(_rows(frame, spec, False), before['start'], before['end'])
        if not old.empty:
            fields['comparison'] = {'type': 'change', 'metric': metric, 'before': _number(_value(old, spec)),
                                    'after': _number(value), 'before_period': before, 'after_period': period}
            if metric == 'commission':
                now_sales, old_sales = _sales(frame, period), _sales(frame, before)
                if now_sales > 0 and old_sales > 0:
                    fields['commission_rate'] = {'before': round(_value(old, spec) * 100 / old_sales, 1),
                                                 'after': round(value * 100 / now_sales, 1)}
    if metric in PRODUCT_LINKED:
        table = _product_table(_in(_rows(frame, spec, True), period['start'], period['end']), spec)
        if table:
            fields['table'] = table
    fields['buttons'] = [{'action': 'show_products'}] if metric in PRODUCT_LINKED else [{'action': 'pick_month'}]
    return Selection.model_validate(fields)
