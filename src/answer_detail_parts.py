"""Cevabın "Ayrıntı" bölümü (18 Aralık 2026 kararı, learning/GORSEL_ENVANTERI.md): üç parça.

  Tam liste  cevaptaki listenin uzun hâli, en fazla 10 satır (fazlası "Diğer N ürün" satırında toplanır)
  Notlar     cevaba sığmayan notlar (seçilmeyen notlar, para rakamlarının tarih dayanağı)
  Hesap      cevaptaki rakamın nasıl bulunduğu, rakamlarıyla

Eski ayrıntı (şablonun tamamı, % paylar, "Analiz", "Şunu da sorabilirsin") burada yok: ana cevapla çelişiyordu.
Model yok; rakamlar seçimin kullandığı satırlardan aynı yardımcılarla hesaplanır.
"""
import pandas as pd

from .answer_package import fmt
from .answer_selection import (_change_table, _group_totals, _in, _margin_table, _product_table, _profit_table,
                               _returned_rows, _return_table, _sold)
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


def _month(key):
    return MONTH_NAMES[int(key[5:7]) - 1]


def _name(row, noun='ürün'):
    products = row.get('products', 1)
    return f'Diğer {products} {noun}' if products > 1 else row['label']


def _percent(value):
    return ('−' if value < 0 else '') + '%' + f'{abs(value):.1f}'.replace('.', ',')


# --- tam liste ---------------------------------------------------------------------------------------------------

def _list(sel, item, frame, unit, money):
    """(başlık, satırlar) ya da None. Satırlar cevaptaki listenin en fazla 10 satırlık hâli."""
    table, period = sel.table, sel.period.model_dump()
    if table is None:
        return None
    kind = table.type
    if kind == 'products':
        full = _product_table(frame, period, DETAIL_ROWS)
        return 'Bütün ürünler', [
            f"{_name(r)} · {_count(r['units'])} satıldı" + (f" · {_count(r['returned_units'])} iade"
                                                            if r['returned_units'] else '')
            + f" · {_tl(r['sales'], unit)}" for r in full['rows']]
    if kind == 'ranking':
        group = item['request']['group_by']
        metric = 'units' if item['metric'] == 'units' else 'sales'
        totals = _group_totals(frame, period, group)
        ascending = item['request'].get('order', 'desc') == 'asc'
        totals = totals.sort_values([metric, 'label'], ascending=[ascending, True]).head(DETAIL_ROWS)
        return 'Sıranın devamı', [
            f"{i}. {r['label']} · {_count(r['units'])} satıldı · {_tl(r['sales'], unit)}"
            for i, (_, r) in enumerate(totals.iterrows(), 1)]
    if kind == 'profits':
        full = _profit_table(frame, period, DETAIL_ROWS)
        return 'Bütün ürünlerin kârı', [
            f"{_name(r)} · {_count(r['units'])} satıldı · {_tl(r['profit'], unit)}" for r in full['rows']]
    if kind == 'margins':
        full = _margin_table(frame, period, DETAIL_ROWS)
        return 'Bütün ürünlerin kâr marjı', [
            f"{_name(r)} · {_percent(r['profit'] * 100 / r['sales']) if r['sales'] else '—'} · "
            f"{_tl(r['sales'], unit)} satıştan {_tl(abs(r['profit']), unit)} {'zarar' if r['profit'] < 0 else 'kâr'}"
            for r in full['rows']]
    if kind == 'returns':
        full = _return_table(frame, period, DETAIL_ROWS)
        return 'İade gelen bütün ürünler', [
            f"{_name(r)} · {_count(r['sold_units'])} satılandan {_count(r['returned_units'])} iade · "
            f"{_tl(r['returned_sales'], unit)}" for r in full['rows']]
    if kind == 'product_changes' and sel.group in (None, 'product') and sel.comparison is not None:
        change = sel.comparison.model_dump()
        full = _change_table(frame, change, DETAIL_ROWS + 1)
        before, after = _span_name(change['before_period']), _span_name(change['after_period'])
        return f'Ürün ürün fark ({before} → {after})', [
            f"{r['label']} · {_count(r['before_units'])} tane, {_tl(r['before_sales'], unit)} → "
            f"{_count(r['after_units'])} tane, {_tl(r['after_sales'], unit)}" for r in full['rows']]
    if kind == 'product_changes':
        return 'Fark', [
            f"{r.label} · {_count(r.before_units)} tane, {_tl(r.before_sales, unit)} → "
            f"{_count(r.after_units)} tane, {_tl(r.after_sales, unit)}" for r in table.rows]
    if kind == 'months':
        return 'Ay ay', [_month_line(row.label, frame, unit) for row in table.rows]
    if kind == 'breakdown':
        def value(v):
            if v is None:
                return 'kayıt yok'
            return _tl(v, unit) if table.metric in ('sales', 'profit') else _count(v)
        return 'Ay ay', [f"{row.label} · " + ' · '.join(f'{_month(m)[:3]} {value(v)}'
                                                        for m, v in zip(table.months, row.values))
                         for row in table.rows[:DETAIL_ROWS]]
    if kind == 'receipt' and money is not None and table.other_items:
        rows = _in(_rows(money, SPECS['payout'], False), period['start'], period['end'])
        items = rows.groupby('item')['amount'].sum()
        return 'Diğer kesintiler', [f"{ITEM_LABELS.get(name, name)} · {_tl(items[name], unit, True)}"
                                    for name in table.other_items if name in items.index]
    if kind == 'money_products' and money is not None and item['metric'] in SPECS:
        spec = SPECS[item['metric']]
        rows = _in(_rows(money, spec, True), period['start'], period['end'])
        full = _money_product_table(rows, spec, DETAIL_ROWS)
        if full:
            return 'Bütün ürünler', [f"{_name(r)} · {_tl(r['amount'], unit, True)}" for r in full['rows']]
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
        money = metric in ('sales', 'profit')
        show = (lambda v: _tl(v, unit)) if money else (lambda v: fmt(metric, v, unit))
        return (f'Fark: {show(c.after)} ({_span_name(c.after_period.model_dump())}) − {show(c.before)} '
                f'({_span_name(c.before_period.model_dump())}) = {"+" if diff > 0 else ""}{show(diff)}.')
    if table is not None and table.type == 'receipt':
        parts = ' '.join(f"{'−' if r.amount < 0 else ''} {_tl(abs(r.amount), unit, True)}" if i else
                         _tl(r.amount, unit, True) for i, r in enumerate(table.rows))
        total = sum(r.amount for r in table.rows)
        return (f'Satış − iadeler − kesintiler = hesabınıza geçen: {parts} = {_tl(total, unit, True)}.')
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
    if sel.kind == 'trend':
        return ('Aylık rakamlar iadeler düşülmeden: geç gelen bir iade geçmiş bir ayın rakamını sonradan '
                'değiştirmesin diye. Her ayın iadesi ve kalanı yukarıdaki listede.') if metric in (
            'sales', 'units', 'orders') else None
    if sel.kind == 'ranking':
        return 'Sıralama iadeler düşülmeden yapıldı.'
    if metric == 'sales' and sel.returned is not None:
        return (f'Satış iadeler düşülmeden {_tl(value, unit)}; iade edilen {_tl(sel.returned.sales, unit)} '
                f'düşülünce {_tl(value - sel.returned.sales, unit)}.')
    if metric == 'orders':
        return 'Sipariş sayısı dosyadaki farklı sipariş numaraları; iade edilen siparişler de sayıldı.'
    return None


# --- birleştirme -------------------------------------------------------------------------------------------------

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
    if notes:
        parts.append('Notlar:\n' + '\n'.join(f'- {note}' for note in notes))
    calculation = _calculation(sel, item, unit)
    if calculation:
        parts.append(f'Hesap:\n{calculation}')
    return '\n\n'.join(parts) or None
