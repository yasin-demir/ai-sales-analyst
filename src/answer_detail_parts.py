"""Cevabın "Ayrıntı" bölümü (18 Aralık 2026 kararı): üç parça.

  Tam liste  cevaptaki listenin uzun hâli, en fazla 10 satır (fazlası "Diğer N ürün" satırında toplanır)
  Notlar     cevaba sığmayan notlar (seçilmeyen notlar, para rakamlarının tarih dayanağı)
  Hesap      cevaptaki rakamın nasıl bulunduğu, rakamlarıyla

Eski ayrıntı (şablonun tamamı, % paylar, "Analiz", "Şunu da sorabilirsin") burada yok: ana cevapla çelişiyordu.
Model yok; rakamlar seçimin kullandığı satırlardan aynı yardımcılarla hesaplanır.
"""
import pandas as pd

from .answer_package import fmt
from .answer_selection import (_change_table, _group_totals, _group_values, _in, _margin_table, _product_table, _profit_table,
                               _rate_rows, _returned_rows, _return_table, _sold)
from .money_selection import _product_table as _money_product_table
from .query_money import ITEM_LABELS, SPECS, _rows
from .query_trend import MONTH_NAMES

DETAIL_ROWS = 10
MONEY_NOTE = ('Para rakamları Trendyol ekstresinden, işlem tarihine göre. Satış soruları sipariş tarihine göre '
              'sayıldığı için aynı ayın satış rakamı bundan farklı görünebilir.')
PROFIT_NOTE = 'Kâr dosyanızdaki kâr sütunundan; kira, maaş gibi giderler buna dahil olmayabilir.'


def _tl(value, unit, decimals=False):
    text = fmt('sales', abs(value), unit) if not decimals else (
        f'{abs(value):,.2f}'.replace(',', 'X').replace('.', ',').replace('X', '.') + f' {unit}')
    return ('−' if value < 0 else '') + text


def _count(value):
    return f'{int(value):,}'.replace(',', '.')


def _returned_of(row):
    sold = f"{_count(row['sold_units'])} satılandan " if row['sold_units'] is not None else ''
    return f"{sold}{_count(row['returned_units'])} iade"


def _month(key):
    return MONTH_NAMES[int(key[5:7]) - 1]


def _name(row, noun='ürün'):
    products = row.get('products', 1)
    return f'Diğer {products} {noun}' if products > 1 else row['label']


def _percent(value):
    return ('−' if value < 0 else '') + '%' + f'{abs(value):.1f}'.replace('.', ',').removesuffix(',0')


# --- tam liste ---------------------------------------------------------------------------------------------------

def _rest(table, build, limit):
    """Kartın "Diğer" satırına giren satırlar (en fazla 10, fazlası yine "Diğer"de). Kartta Diğer yoksa None:
    kartta görünen satırlar ayrıntıda tekrar edilmez (18 Aralık)."""
    if table.rows[-1].products <= 1:
        return None
    shown = len(table.rows) - 1
    full = build(shown + limit)
    return full['rows'][shown:] if full else None


def _price(sales, units, unit):
    return f'tanesi {_tl(sales / units, unit)}' if units else None


def _product_line(r, unit):
    """'Vazo · 22 satıldı, tanesi 260 TL · 3 iade · kalan 4.940 TL' (kalan: iadeler düşülmüş tutar)."""
    parts = [_name(r), f"{_count(r['units'])} satıldı"]
    if r.get('products', 1) == 1 and r['units']:
        parts[-1] += ', ' + _price(r['sales'], r['units'], unit)
    if r['returned_units']:
        parts.append(f"{_count(r['returned_units'])} iade")
    parts.append(_tl(r['sales'] - r.get('returned_sales', 0), unit))
    return ' · '.join(parts)


def _list(sel, item, frame, unit, money):
    """(başlık, satırlar) ya da None: kartta görünmeyen satırlar (Diğer'in içi, sıranın devamı) ve kartın tek
    rakamla gösterdiği ayların ayrıntısı."""
    table, period = sel.table, sel.period.model_dump()
    if table is None:
        return None
    kind = table.type
    other = table.rows[-1].products if kind in ('products', 'profits', 'margins', 'returns', 'money_products') \
        else 0
    title = f'Diğer {other} ürün'
    if kind in ('return_months', 'return_changes'):
        return None  # kart hepsini gösteriyor
    if kind == 'products':
        rest = _rest(table, lambda n: _product_table(frame, period, n), DETAIL_ROWS)
        return rest and (title, [_product_line(r, unit) for r in rest])
    if kind == 'ranking':
        group = item['request']['group_by']
        if item['metric'] == 'avg_order_value':  # sıra ortalamaya göre, satışa göre değil
            by = _rate_rows(_in(frame, period['start'], period['end']), 'avg_order_value', group).rename_axis('label').reset_index()
            ascending, shown = item['request'].get('order') == 'asc', len(table.rows)
            by = by.sort_values(['rate', 'label'], ascending=[ascending, True]).iloc[shown:shown + DETAIL_ROWS]
            return (not by.empty) and ('Sıranın devamı', [
                f"{i}. {r['label']} · {_tl(r['rate'], unit)} · {_count(r['orders'])} sipariş"
                for i, (_, r) in enumerate(by.iterrows(), shown + 1)])
        metric = 'units' if item['metric'] == 'units' else 'sales'
        totals = _group_totals(frame, period, group)
        ascending = item['request'].get('order', 'desc') == 'asc'
        shown = len(table.rows)
        totals = totals.sort_values([metric, 'label'], ascending=[ascending, True]).iloc[shown:shown + DETAIL_ROWS]
        return (not totals.empty) and ('Sıranın devamı', [
            f"{i}. " + _product_line({'label': r['label'], 'units': r['units'], 'sales': r['sales'],
                                      'returned_units': r['returned'], 'returned_sales': r['returned_sales']}, unit)
            for i, (_, r) in enumerate(totals.iterrows(), shown + 1)])
    if kind == 'profits' and sel.kind == 'ranking':
        shown = len(table.rows) - 1 if table.rows[-1].products > 1 else len(table.rows)
        rest = [f for f in sel.answer[shown:shown + DETAIL_ROWS]] if table.rows[-1].products > 1 else []
        return bool(rest) and (title, [f'{f.label} · {_tl(f.value, unit)}' for f in rest])
    if kind == 'returns' and item['metric'] == 'returns':  # iadeye göre sıralama (19 Aralık): Diğer'in içi
        group = item['request']['group_by']
        known = table.rows[0].sold_units is not None
        rest = _rest(table, lambda n: _return_table(frame, period, n, group=group, by='units', sold_known=known),
                     DETAIL_ROWS)
        noun = {'product': 'ürün', 'category': 'kategori', 'region': 'şehir'}[group]
        return rest and (f'Diğer {other} {noun}', [
            f"{_name(r)} · {_returned_of(r)}"
            f" · {_tl(r['returned_sales'], unit)}" for r in rest])
    if kind in ('margins', 'returns') and sel.kind == 'ranking':  # oran sıralaması (18 Aralık): sıranın devamı
        by = _rate_rows(_in(frame, period['start'], period['end']), item['metric'])
        visible = {row.label for row in table.rows if row.products == 1}
        rest = [f for f in sel.answer if f.label not in visible and f.label in by.index][:DETAIL_ROWS]
        def basis(label):
            r = by.loc[label]
            if kind == 'margins':
                return (f"{_tl(r['sales'], unit)} satıştan {_tl(abs(r['profit']), unit)} "
                        f"{'zarar' if r['profit'] < 0 else 'kâr'}")
            back = int(r['units'])
            return f"{_count(int(r['sold']))} satılandan " + (f'{_count(back)} iade' if back else 'iade yok')
        return bool(rest) and ('Sıranın devamı', [f'{f.label} · {_percent(f.value)} · {basis(f.label)}'
                                                  for f in rest])
    if kind == 'profits':
        rest = _rest(table, lambda n: _profit_table(frame, period, n), DETAIL_ROWS)
        return rest and (title, [f"{_name(r)} · {_count(r['units'])} satıldı · {_tl(r['profit'], unit)}"
                                 for r in rest])
    if kind == 'margins':
        rest = _rest(table, lambda n: _margin_table(frame, period, n), DETAIL_ROWS)
        return rest and (title, [
            f"{_name(r)} · {_percent(r['profit'] * 100 / r['sales']) if r['sales'] else '—'} · "
            f"{_tl(r['sales'], unit)} satıştan {_tl(abs(r['profit']), unit)} {'zarar' if r['profit'] < 0 else 'kâr'}"
            for r in rest])
    if kind == 'returns':
        known = table.rows[0].sold_units is not None
        rest = _rest(table, lambda n: _return_table(frame, period, n, sold_known=known), DETAIL_ROWS)
        return rest and (title, [
            f"{_name(r)} · {_returned_of(r)}"
            + (f", {_price(r['returned_sales'], r['returned_units'], unit)}" if r.get('products', 1) == 1 else '')
            + f" · {_tl(r['returned_sales'], unit)}" for r in rest])
    if kind == 'product_changes' and sel.group in (None, 'product') and sel.comparison is not None:
        change = sel.comparison.model_dump()
        shown, before, after = {row.label for row in table.rows}, _span_name(change['before_period']), _span_name(
            change['after_period'])
        if item['metric'] == 'orders':  # sıra ve rakam siparişle (28 Aralık)
            both = _group_values(frame, change['before_period'], 'product')[['orders']].join(
                _group_values(frame, change['after_period'], 'product')[['orders']], how='outer',
                lsuffix='_before', rsuffix='_after').fillna(0).astype(int).rename_axis('label').reset_index()
            both = both.assign(size=(both.orders_after - both.orders_before).abs())
            both = both.loc[(both['size'] > 0) & ~both.label.isin(shown)].sort_values(
                ['size', 'label'], ascending=[False, True]).head(DETAIL_ROWS)
            return (not both.empty) and ('Diğer değişen ürünler', [
                f'{r.label} · {before}: {_count(r.orders_before)} sipariş → {after}: {_count(r.orders_after)} sipariş'
                for r in both.itertuples()])
        rows = (_change_table(frame, change, len(shown) + DETAIL_ROWS + 1) or {'rows': []})['rows']
        rest = [row for row in rows if row['label'] not in shown][:DETAIL_ROWS]
        return bool(rest) and ('Diğer değişen ürünler', [
            f"{r['label']} · {before}: {_count(r['before_units'])} tane, {_tl(r['before_sales'], unit)} → "
            f"{after}: {_count(r['after_units'])} tane, {_tl(r['after_sales'], unit)}" for r in rest])
    if kind == 'months':
        return 'Ay ay', [_month_line(row.label, frame, unit) for row in table.rows]
    if kind == 'breakdown':
        def value(v, n):
            if v is None:
                return 'kayıt yok'
            if table.metric == 'margin':  # "%18,5" (19 Aralık)
                text = fmt('return_rate', v, unit).removesuffix(',0').replace('-', '−')
            else:
                text = _tl(v, unit) if table.metric in ('sales', 'profit') else _count(v)
            return text + (f' ({_count(n)} adet)' if n is not None else '')
        return 'Ay ay', [f"{row.label} · " + ' · '.join(
            f'{_month(m)[:3]} {value(v, n)}' for m, v, n in zip(table.months, row.values,
                                                               row.units or [None] * len(row.values)))
            for row in table.rows[:DETAIL_ROWS]]
    if kind == 'receipt' and money is not None and table.other_items:
        filters = {scope.field: scope.labels for scope in sel.scope}
        rows = _in(_rows(money, SPECS['payout'], bool(filters), filters), period['start'], period['end'])
        items = rows.groupby('item')['amount'].sum()
        return 'Diğer kesintiler', [f"{ITEM_LABELS.get(name, name)} · {_tl(items[name], unit, True)}"
                                    for name in table.other_items if name in items.index]
    if kind == 'money_products' and money is not None and item['metric'] in SPECS:
        spec = SPECS[item['metric']]
        rows = _in(_rows(money, spec, True), period['start'], period['end'])
        column = 'category' if item['request'].get('group_by') == 'category' else 'product'
        rest = _rest(table, lambda n: _money_product_table(rows, spec, n, column), DETAIL_ROWS)
        return rest and (title if column == 'product' else f'Diğer {other} kategori', [f"{_name(r)} · {_tl(r['amount'], unit, True)}" for r in rest])
    return None


def _span_name(span):
    start, end = pd.Timestamp(span['start']), pd.Timestamp(span['end'])
    if start.day == 1 and end.is_month_end:
        if (start.year, start.month) == (end.year, end.month):
            return MONTH_NAMES[start.month - 1]
        return f'{MONTH_NAMES[start.month - 1]}–{MONTH_NAMES[end.month - 1]}'
    return f'{start.day} {MONTH_NAMES[start.month - 1]} – {end.day} {MONTH_NAMES[end.month - 1]}'


def _month_line(month, frame, unit):
    """'Kasım · 188 satıldı · 11 iade · 84.570 TL · kalan 80.070 TL'; kaydı olmayan ay 'kayıt yok'."""
    start = f'{month}-01'
    end = str((pd.Timestamp(start) + pd.offsets.MonthEnd(0)).date())
    rows = _in(frame, start, end)
    sold = _sold(rows)
    if sold.empty:
        return f'{_month(month)} · kayıt yok'
    back = _returned_rows(rows)
    units, sales = sold.quantity.sum(), sold.sales.sum()
    line = f'{_month(month)} · {_count(units)} satıldı'
    if not back.empty:
        line += f' · {_count(abs(back.quantity.sum()))} iade'
    line += f' · {_tl(sales, unit)}'
    if not back.empty:
        line += f' · kalan {_tl(sales + back.sales.sum(), unit)}'
    return line


# --- hesap -------------------------------------------------------------------------------------------------------

def _calculation(sel, item, unit):
    """Cevaptaki rakamın hesabı, rakamlarıyla; bilinmeyen türde None."""
    metric = sel.answer[0].metric if sel.answer else item['metric']
    value = sel.answer[0].value if sel.answer else None
    if sel.state != 'ok' or value is None and sel.kind != 'trend':
        return None
    table = sel.table
    if sel.kind == 'comparison' and sel.comparison is not None and sel.comparison.type == 'change':
        c = sel.comparison
        diff = c.after - c.before
        if metric in ('margin', 'return_rate'):  # oran farkı puan (19 Aralık)
            pct = lambda v: fmt('return_rate', v, unit).removesuffix(',0')  # noqa: E731
            points = f'{abs(diff):.1f}'.replace('.', ',').removesuffix(',0')
            return (f'Fark: {pct(c.after)} ({_span_name(c.after_period.model_dump())}) − {pct(c.before)} '
                    f'({_span_name(c.before_period.model_dump())}) = {"+" if diff > 0 else "−" if diff < 0 else ""}'
                    f'{points} puan.')
        money = metric in ('sales', 'profit')
        if metric == 'returns':  # iade adedi, tutar değil
            return (f'Fark: {_count(c.after)} iade ({_span_name(c.after_period.model_dump())}) − {_count(c.before)} iade '
                    f'({_span_name(c.before_period.model_dump())}) = {"+" if diff > 0 else "−" if diff < 0 else ""}'
                    f'{_count(abs(diff))}.')
        show = (lambda v: _tl(v, unit)) if money else (lambda v: fmt(metric, v, unit))
        return (f'Fark: {show(c.after)} ({_span_name(c.after_period.model_dump())}) − {show(c.before)} '
                f'({_span_name(c.before_period.model_dump())}) = {"+" if diff > 0 else ""}{show(diff)}.')
    if table is not None and table.type == 'receipt':
        parts = ' '.join(f"{'−' if r.amount < 0 else ''} {_tl(abs(r.amount), unit, True)}" if i else
                         _tl(r.amount, unit, True) for i, r in enumerate(table.rows))
        total = sum(r.amount for r in table.rows)
        return (f'Satış − iadeler − kesintiler = hesabınıza geçen: {parts} = {_tl(total, unit, True)}.')
    if table is not None and table.type == 'payout_products':
        group = 'Kategori' if item['request'].get('group_by') == 'category' else 'Ürün'
        assigned = round(sum(row.amount for row in table.rows), 2)
        gap = table.unassigned
        if abs(gap) < 0.5:
            return f'{group}lerin toplamı hesabınıza geçen tutara eşit: {_tl(table.total, unit, True)}.'
        names = [ITEM_LABELS.get(name, name) for name in table.other_items]
        return (f'{group}lerin toplamı {_tl(assigned, unit, True)}, hesabınıza geçen {_tl(table.total, unit, True)}. '
                f'Aradaki {_tl(gap, unit, True)} tek bir ürüne bağlanamadı'
                + (f' (ör. {", ".join(names)}).' if names else '.'))
    if metric == 'margin' and sel.basis is not None and sel.basis.profit is not None:
        return (f'Kâr marjı = kâr ÷ iadelerden sonra kalan satış: {_tl(sel.basis.profit, unit)} ÷ '
                f'{_tl(sel.basis.sales, unit)} = {_percent(value)}. Satış burada iadeler düşülmüş olduğu için '
                f'"ne kadar sattım" cevabındaki rakamdan düşüktür.')
    if metric == 'avg_order_value' and sel.basis is not None and sel.basis.orders:
        return (f'Sipariş başına ortalama = satış ÷ sipariş sayısı: {_tl(sel.basis.sales, unit)} ÷ '
                f'{_count(sel.basis.orders)} sipariş = {_tl(value, unit)} (iadeler düşülmeden).')
    if metric == 'return_rate' and len(sel.answer) > 1 and sel.returned is not None:
        return (f'İade oranı = iade edilen adet ÷ satılan adet: {_count(sel.returned.units)} ÷ '
                f'{_count(sel.answer[1].value)} = {_percent(value)}.')
    group = {'category': 'kategori', 'region': 'şehir'}.get(item['request'].get('group_by'), 'ürün')
    if sel.kind == 'ranking' and metric == 'avg_order_value':
        return (f'Sipariş başına ortalama = satış ÷ sipariş sayısı, iadeler düşülmeden; her {group} kendi '
                f'siparişlerine göre.')
    if sel.kind == 'trend' and metric == 'returns':
        return 'Her ayın iadesi o ay geri gelen ürünlerdir; satışı önceki bir ayda olabilir.'
    if sel.kind == 'trend' and metric == 'avg_order_value':
        return 'Sipariş başına ortalama = o ayın satışı ÷ sipariş sayısı, iadeler düşülmeden.'
    if sel.kind in ('ranking', 'trend') and metric in ('margin', 'return_rate'):
        each = f'her {group} kendi satışına göre' if sel.kind == 'ranking' else 'her ay kendi satışına göre'
        if metric == 'margin':
            return f'Kâr marjı = kâr ÷ iadelerden sonra kalan satış; {each}.'
        return (f'İade oranı = iade edilen adet ÷ satılan adet (iadeler düşülmeden); {each}. Bir satışın iadesi '
                f'sonraki ayda gelmiş olabilir.')
    if sel.kind == 'trend':
        return ('Aylık rakamlar iadeler düşülmeden: geç gelen bir iade geçmiş bir ayın rakamını sonradan '
                'değiştirmesin diye. Her ayın iadesi ve kalanı yukarıdaki listede.') if metric in (
            'sales', 'units', 'orders') else None
    if sel.kind == 'ranking' and metric in ('sales', 'units', 'orders', 'profit'):
        return ('Kâr iadeler düşülerek hesaplandı.' if metric == 'profit'
                else 'Sıralama iadeler düşülmeden yapıldı.')
    if metric == 'sales' and sel.returned is not None:
        return (f'Satış iadeler düşülmeden {_tl(value, unit)}; iade edilen {_tl(sel.returned.sales, unit)} '
                f'düşülünce {_tl(value - sel.returned.sales, unit)}.')
    if metric == 'orders':
        return 'Sipariş sayısı dosyadaki farklı sipariş numaraları; iade edilen siparişler de sayıldı.'
    return None


# --- birleştirme -------------------------------------------------------------------------------------------------

RETURNS_RANK_NOTE = ('İade, dosyada eksi adetle yazılan satırlardan sayıldı; satılan adet aynı dönemin satışı. '
                     'Bir satışın iadesi sonraki ayda gelmiş olabilir.')


def write_details(sel, item, frame, unit, hidden=(), money=None):
    """Ayrıntı metni: tam liste, notlar, hesap (boş parça yazılmaz). Hiç parça yoksa None."""
    parts = []
    listed = _list(sel, item, frame, unit, money) if frame is not None or money is not None else None
    if listed and listed[1]:
        title, rows = listed
        parts.append(f'{title}:\n' + '\n'.join(f'- {row}' for row in rows))
    notes = list(hidden)
    said = ' '.join(notes)
    if item['metric'] in SPECS and 'işlem tarihine' not in said:
        notes.append(MONEY_NOTE)
    elif item['metric'] in ('profit', 'margin') and 'kâr sütunundan' not in said:
        notes.append(PROFIT_NOTE)
    elif item['metric'] == 'returns' and sel.kind == 'ranking' and sel.table.rows[0].sold_units is not None:
        notes.append(RETURNS_RANK_NOTE)
    if notes:
        parts.append('Notlar:\n' + '\n'.join(f'- {note}' for note in notes))
    calculation = _calculation(sel, item, unit)
    if calculation:
        parts.append(f'Hesap:\n{calculation}')
    return '\n\n'.join(parts) or None
