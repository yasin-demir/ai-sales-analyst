"""Yerel dosya raporları için onaylı gider dağıtımı ve toplamla uyumlu ürün değişimi hesapları."""

from math import isclose

import numpy as np
import pandas as pd

from .importing import EXPENSE_FIELDS
from .questions import AnalysisFilters, apply_filters


# Ürün katkısı için gerekli kimlik, dönem, satış, miktar ve gider alanları.
REQUIRED_FIELDS = ('date', 'order_id', 'product_id', 'quantity', 'sales', *EXPENSE_FIELDS)
# Dağıtılmış giderleri kaynak değerlerinden ayıran çıktı sütun adları.
ALLOCATED = {name: f'allocated_{name}' for name in EXPENSE_FIELDS}


# Ortak tutarı ağırlıklara göre böl. Kuruş hassasiyetinde payların toplamını koru.
def _allocate(total, weights):
    shares = weights / weights.sum() if weights.sum() else np.full(len(weights), 1 / len(weights))
    # Kaynak tutar kuruş cinsindeyse kalan kuruşları en büyük kesirli paylardan başlayarak dağıt.
    cents = round(abs(total) * 100)
    if isclose(abs(total), cents / 100, rel_tol=0, abs_tol=1e-9):
        exact = shares * cents
        whole = np.floor(exact)
        remainder = cents - int(whole.sum())
        whole[np.argsort(-(exact - whole), kind='stable')[:remainder]] += 1
        return np.copysign(whole / 100, total)
    amounts = shares * total
    amounts[np.argmax(shares)] += total - amounts.sum()
    return amounts


# Siparişe yazılan ortak gideri, seçilen kayıt biçimine göre ürün satırlarına dağıt.
def _shared_fee(frame, field, mode):
    allocated = pd.Series(np.nan, index=frame.index, dtype=float)
    for _, order in frame.groupby('order_id', sort=False, dropna=True):
        present = order[field].dropna()
        if present.empty or not np.isfinite(present).all():
            continue
        if mode == 'order_single' and len(present) != 1:
            continue
        if mode == 'order_repeated' and (len(present) != len(order) or present.nunique() != 1):
            continue
        # Tek bir ortak tutarla satışın ve iadenin payları belirlenemez.
        if order.date.dt.to_period('M').nunique() != 1 or (
            order.quantity.lt(0).any() or order.sales.lt(0).any()
        ) and (order.quantity.gt(0).any() or order.sales.gt(0).any()):
            continue
        allocated.loc[order.index] = _allocate(float(present.iloc[0]), order.sales.abs().to_numpy())
    return allocated


def prepare_contribution(frame, config, quality, *, for_period_total=False):
    """Rapor filtresi siparişi bölmeden önce giderleri tüm dosya üzerinden dağıt."""
    if config.contribution is None:
        return frame, None
    required = REQUIRED_FIELDS
    if for_period_total:
        required = ('date', 'sales', *EXPENSE_FIELDS)
        if config.contribution['product_cost'] == 'unit':
            required += ('quantity',)
        if any(config.contribution[field].startswith('order_') for field in EXPENSE_FIELDS):
            required += tuple(field for field in ('order_id', 'quantity') if field not in required)
    missing = [field for field in required
               if field not in frame or field in quality['blocked_fields']]
    if missing:
        return frame, 'Eksik veya geçersiz alanlar: ' + ', '.join(missing)
    if ('currency' in frame and frame.currency.nunique() != 1) or (
        'currency' not in frame and not config.currency
    ):
        return frame, 'Giderli pilot için tek bir para birimi doğrulanmalıdır.'
    if quality['excluded_records']:
        return frame, 'Dışlanan kayıtlar sipariş giderlerini etkileyebilir. Kaynak hatalarını düzeltin.'
    if quality['duplicate_records_retained']:
        return frame, 'Tamamen tekrarlı kayıtları gider hesabından önce kaynakta doğrulayın.'
    # Dağıtılmış giderleri oluştururken başka raporların kullandığı kaynak tabloyu koru.
    frame = frame.copy()
    for field, column in ALLOCATED.items():
        mode = config.contribution[field]
        if mode.startswith('order_'):
            frame[column] = _shared_fee(frame, field, mode)
        else:
            amount = frame[field]
            if mode == 'unit':
                amount = amount * frame.quantity
            frame[column] = amount.where(np.isfinite(amount))
        if not config.allow_returns:
            frame[column] = frame[column].where(frame[column].ge(0))
    # min_count, bilinmeyen giderlerin sıfır sayılmasını engeller.
    frame['contribution'] = frame.sales - frame[list(ALLOCATED.values())].sum(
        axis=1, min_count=len(ALLOCATED)
    )
    frame['contribution'] = frame.contribution.where(np.isfinite(frame.contribution))
    return frame, None


# Bir dönemin ürün satış ve katkı ölçülerini aynı hesap kurallarıyla özetle.
def _period_metrics(frame, result_field, calculated):
    sales = float(frame.sales.sum())
    value = float(frame[result_field].sum())
    result = {'sales': sales, 'result': value, 'margin_percent': value / sales * 100 if sales > 0 else None}
    if 'quantity' in frame:
        quantity = int(frame.quantity.sum())
        result['quantity'] = quantity
        result['net_unit_price'] = sales / quantity if quantity > 0 and sales >= 0 else None
    if calculated:
        for field, column in ALLOCATED.items():
            result[field] = float(frame[column].sum())
    if 'profit_difference' in frame:
        result['reported_profit'] = float(frame.profit.sum())
        result['profit_difference'] = float(frame.profit_difference.sum())
    return result


def summarize_product_contribution(frame):
    """Giderleri dağıtılmış dönem verisini ürün kimliğine göre topla."""
    return [{'product': str(key), **_period_metrics(product, 'contribution', True)}
            for key, product in frame.groupby('product_id', sort=False)]


# Liste fiyatı ve indirim alanları uygunsa gerçekleşen satışla ilişkilerini hesapla.
def _price_breakdown(frame):
    if not {'list_price', 'discount_amount'}.issubset(frame):
        return None
    amounts = frame[['list_price', 'discount_amount']].to_numpy()
    if not np.isfinite(amounts).all() or frame.list_price.lt(0).any():
        return None
    list_sales = frame.list_price * frame.quantity
    if not np.allclose(list_sales - frame.discount_amount, frame.sales, rtol=0, atol=.01000001):
        return None
    return {'list_price': float(list_sales.sum()), 'discount_amount': float(frame.discount_amount.sum())}


# Bir ürünün iki dönem arasındaki farkını ölçülebilen bileşenlere ayır.
def _product_change(key, before, after, result_field, calculated, *, include_orders=True):
    a, b = (_period_metrics(part, result_field, calculated) for part in (before, after))
    delta = b['result'] - a['result']
    row = {'product': ' | '.join(key), 'baseline': a, 'current': b, 'change': delta}
    components = {'sales': b['sales'] - a['sales']}
    if calculated:
        components.update({field: a[field] - b[field] for field in EXPENSE_FIELDS})
        row['components'] = components
    if before.empty or after.empty:
        row['status'] = 'new' if before.empty else 'absent'
        row['effects'] = {row['status']: delta}
        if calculated and not after.empty and after.quantity.gt(0).all() and after.sales.ge(0).all():
            row['scenario'] = _scenario(a, b, _price_breakdown(after))
    elif ('quantity' not in before or min(a['quantity'], b['quantity']) <= 0
          or before.quantity.le(0).any() or after.quantity.le(0).any()
          or before.sales.lt(0).any() or after.sales.lt(0).any()):
        row['status'] = 'unseparated'
        row['effects'] = {'unseparated': delta}
    else:
        row['status'] = 'comparable'
        q0, q1 = a['quantity'], b['quantity']
        average_quantity = (q0 + q1) / 2
        row['effects'] = {'volume': (q1 - q0) * (a['result'] / q0 + b['result'] / q1) / 2}
        if calculated:
            p0, p1 = _price_breakdown(before), _price_breakdown(after)
            if p0 is not None and p1 is not None:
                list_effect = (p1['list_price'] / q1 - p0['list_price'] / q0) * average_quantity
                discount_effect = (p0['discount_amount'] / q0 - p1['discount_amount'] / q1) * average_quantity
                sales_effect = (b['sales'] / q1 - a['sales'] / q0) * average_quantity
                row['effects'].update(list_price=list_effect, discount=discount_effect)
                residual = sales_effect - list_effect - discount_effect
                if not isclose(residual, 0, rel_tol=0, abs_tol=1e-9):
                    row['effects']['sales_adjustment'] = residual
            else:
                row['effects']['net_unit_price'] = (b['sales'] / q1 - a['sales'] / q0) * average_quantity
            row['effects'].update({field: (a[field] / q0 - b[field] / q1) * average_quantity
                                   for field in EXPENSE_FIELDS})
            row['scenario'] = _scenario(a, b, p1)
        else:
            row['effects']['unit_result'] = (b['result'] / q1 - a['result'] / q0) * average_quantity
    # Sohbet cevabı için dönem toplamları yeterli. HTML raporu sipariş ayrıntısını da kullanır.
    if not include_orders:
        return row
    columns = [name for name in ('date', 'order_id', 'quantity', 'sales') if name in before]
    if calculated:
        columns.extend(ALLOCATED.values())
        if 'profit' in before:
            columns.append('profit')
        if 'profit_difference' in before:
            columns.append('profit_difference')
    columns.append(result_field)
    lines = pd.concat([before.assign(period='Önceki'), after.assign(period='Güncel')])
    row['orders'] = lines[['period', *columns]].copy()
    return row


# İkinci dönem için seçilen fiyat senaryosunun sonuçlarını hesapla.
def _scenario(a, b, price):
    quantity = b['quantity']
    use_list_price = price is not None and price['list_price'] > 0 and isclose(
        price['list_price'] - price['discount_amount'], b['sales'], rel_tol=0, abs_tol=1e-8
    )
    discount = price['discount_amount'] / price['list_price'] if use_list_price else 0
    if not 0 <= discount <= 1:
        use_list_price = False
        discount = 0
    return {'price': (price['list_price'] if use_list_price else b['sales']) / quantity,
            'discount_percent': discount * 100, 'quantity': quantity,
            'product_cost': b['product_cost'] / quantity, 'commission': b['commission'] / quantity,
            'shipping_cost': b['shipping_cost'] / quantity, 'target': a['result']}


# İki dönem için ürün katkısını karşılaştırıp erişilebilir sonuçları raporla.
def compare_product_contribution(frame, comparison, config, issue=None, *, group_by=None, include_orders=True):
    calculated = config.contribution is not None
    result_field = 'contribution' if calculated else 'profit'
    basis = 'calculated_contribution' if calculated else 'supplied_profit'
    if issue:
        return {'status': 'unavailable', 'basis': basis, 'message': issue}
    keys = group_by if group_by is not None else (['product_id'] if calculated else
            [key for key in ('category', 'product_id', 'product') if key in frame])
    if not keys or any(key not in frame for key in ('date', result_field)):
        return None
    before, after = (
        apply_filters(frame, AnalysisFilters(start=comparison[f'{period}_start'], end=comparison[f'{period}_end']))
        for period in ('baseline', 'current')
    )
    if before.empty or after.empty:
        return {'status': 'unavailable', 'basis': basis, 'message': 'Her iki dönemde de veri bulunmalıdır.'}
    invalid = pd.concat([before, after]).loc[lambda rows: rows[result_field].isna()]
    if len(invalid):
        return {'status': 'unavailable', 'basis': basis,
                'message': (f'{len(invalid)} satırda kâr veya gider doğrulanamadı. Boş tutarlar sıfır sayılmadı. '
                            'Örnek siparişler: ' + ', '.join(invalid.get('order_id', pd.Series(dtype=str)).drop_duplicates()
                                                          .dropna().astype(str).head(10)))}
    warnings = []
    if calculated and config.contribution.get('compare_reported_profit'):
        if 'profit' in frame:
            before = before.assign(profit_difference=before.contribution - before.profit)
            after = after.assign(profit_difference=after.contribution - after.profit)
        else:
            warnings.append('Dosyadaki kâr sütunu kullanılamıyor. Gider katkısı hesaplandı.')
    group_before, group_after = (part.groupby(keys, sort=False, dropna=False).indices for part in (before, after))
    rows = []
    for key in group_before.keys() | group_after.keys():
        rows.append(_product_change(
            tuple(str(value) for value in (key if isinstance(key, tuple) else (key,))),
            before.iloc[group_before.get(key, [])], after.iloc[group_after.get(key, [])], result_field, calculated,
            include_orders=include_orders
        ))
    a, b = (_period_metrics(part, result_field, calculated) for part in (before, after))
    rows.sort(key=lambda row: (row['change'], row['product']))
    return {'status': 'ok', 'basis': basis, 'periods': comparison,
            'baseline': a, 'current': b, 'change': b['result'] - a['result'], 'products': rows,
            'warnings': warnings}
