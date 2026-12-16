"""Eline geçen para: mağaza toplamı ve ürün hesabı. Hareketler elle kurulur, sonuçlar elle hesaplanmıştır."""
import unittest

import pandas as pd

from src.trendyol_money import PRODUCT_ITEMS, STORE_ITEMS, product_money, store_money
from src.trendyol_statement import COLUMNS, row_type


def move(day, label, amount, order=None, code=None):
    kind, fee_type, _ = row_type(label)
    return {'date': pd.Timestamp(day), 'platform': 'trendyol', 'kind': kind, 'fee_type': fee_type,
            'amount': float(amount), 'order_id': order, 'product_code': code, 'order_date': pd.NaT,
            'source_label': label}


def frame(rows):
    return pd.DataFrame(rows, columns=list(COLUMNS))


# Ocak: A ve B satıldı, B iade edildi, A'ya kupon; aylık komisyon ve kargo faturası; mağaza geneli kesintiler,
# stopaj, ödeme, net 0 virman, tedarikçi faturası. Şubat: yalnızca A satışı ve o ayın faturaları.
MOVES = [
    move('2026-01-05', 'Satış', 1000, '1', 'A'),
    move('2026-01-06', 'Satış', 500, '2', 'B'),
    move('2026-01-20', 'İade', -500, '2', 'B'),
    move('2026-01-05', 'Kupon', -20, '1', 'A'),
    move('2026-01-31', 'Komisyon Faturası', -300),
    move('2026-01-31', 'Kargo Fatura', -150),
    move('2026-01-31', 'Platform Hizmet Bedeli', -10),
    move('2026-01-31', 'Reklam Bedeli', -5),
    move('2026-01-31', 'E-ticaret Stopajı', -8),
    move('2026-01-25', 'Ödeme', -400),
    move('2026-01-26', 'Virman Ödemesi', -25),
    move('2026-01-26', 'Virman Ödemesi', 25),
    move('2026-01-27', 'Tedarikçi Faturası', 6),
    move('2026-02-03', 'Satış', 200, '3', 'A'),
    move('2026-02-28', 'Komisyon Faturası', -40),
    move('2026-02-28', 'Kargo Fatura', -20),
]

# Sipariş dosyası yalnızca Ocak siparişlerini kapsıyor (Şubat tahmini kalır).
ORDER_LINES = pd.DataFrame([
    {'order_id': '1', 'product_code': 'A', 'billed_amount': 1000.0, 'commission': 200.0, 'shipping': 60.0},
    {'order_id': '2', 'product_code': 'B', 'billed_amount': 500.0, 'commission': 100.0, 'shipping': 40.0},
])


class StoreMoneyTests(unittest.TestCase):
    def test_total_item_by_item_with_tax_on_its_own_line(self):
        money = store_money(frame(MOVES))
        self.assertEqual(money.total, {
            'sales': 1700.0, 'returns': -500.0, 'discounts': -20.0, 'commission': -340.0, 'shipping': -170.0,
            'service': -10.0, 'advertising': -5.0, 'penalty': 0.0, 'international': 0.0, 'other': 6.0,
            'before_tax': 661.0, 'tax': -8.0, 'net': 653.0})

    def test_month_by_month(self):
        months = store_money(frame(MOVES)).months
        self.assertEqual(list(months.index.astype(str)), ['2026-01', '2026-02'])
        self.assertEqual(list(months.columns), [*STORE_ITEMS, 'before_tax', 'tax', 'net'])
        self.assertEqual(months.loc['2026-01', 'net'], 513.0)
        self.assertEqual(months.loc['2026-02', 'net'], 140.0)

    def test_payouts_are_not_counted_but_reported(self):
        money = store_money(frame(MOVES))
        self.assertEqual(money.payouts, -400.0)
        self.assertNotIn('payout', money.months.columns)

    def test_other_lists_labels_and_hides_net_zero(self):
        self.assertEqual(store_money(frame(MOVES)).other_items, {'Tedarikçi Faturası': 6.0})

    def test_unknown_label_is_other(self):
        money = store_money(frame(MOVES + [move('2026-02-10', 'Yeni Bir Bedel', -7)]))
        self.assertEqual(money.total['other'], -1.0)
        self.assertEqual(money.other_items, {'Yeni Bir Bedel': -7.0, 'Tedarikçi Faturası': 6.0})

    def test_period_uses_transaction_day(self):
        money = store_money(frame(MOVES), start='2026-02-01', end='2026-02-28')
        self.assertEqual(money.total['net'], 140.0)
        self.assertEqual(money.payouts, 0.0)


class ProductMoneyWithoutOrdersTests(unittest.TestCase):
    """Sipariş dosyası yok: komisyon ve kargo ayın ekstre toplamından bölünür, hepsi tahmini."""

    def setUp(self):
        self.money = product_money(frame(MOVES))
        self.table = self.money.products

    def test_commission_split_by_net_sales_share(self):
        # Ocak net satış: A 1000, B 0 → komisyonun tamamı A'ya. Şubat: yalnızca A.
        self.assertEqual(self.table.loc['A', 'commission'], -340.0)
        self.assertEqual(self.table.loc['B', 'commission'], 0.0)

    def test_shipping_split_by_sale_and_return_amounts(self):
        # Ocak ağırlıkları: A satış 1000, B satış 500, B iade 500 → 150 TL'nin 75 / 37,5 / 37,5'i.
        self.assertEqual(self.table.loc['A', 'shipping'], -95.0)      # 75 + Şubat 20
        self.assertEqual(self.table.loc['B', 'shipping'], -37.5)
        self.assertEqual(self.table.loc['B', 'return_shipping'], -37.5)

    def test_net_and_estimated_part(self):
        self.assertEqual(list(self.table.columns), [*PRODUCT_ITEMS, 'net', 'estimated'])
        self.assertEqual(self.table.loc['A', 'net'], 745.0)           # 1200 − 20 − 340 − 95
        self.assertEqual(self.table.loc['A', 'estimated'], -435.0)
        self.assertEqual(self.table.loc['B', 'net'], -75.0)
        self.assertEqual(list(self.table.index), ['A', 'B'])          # en çok kazandıran önce

    def test_whole_ledger_is_assigned_when_no_month_has_order_lines(self):
        self.assertEqual(self.money.unassigned_shipping, 0.0)
        self.assertEqual(self.table['commission'].sum(), -340.0)
        self.assertEqual(self.table[['shipping', 'return_shipping']].sum().sum(), -170.0)

    def test_store_level_items_are_not_spread(self):
        self.assertEqual(self.money.store_only, {'service': -10.0, 'advertising': -5.0, 'penalty': 0.0,
                                                 'international': 0.0, 'other': 6.0, 'tax': -8.0,
                                                 'discounts': 0.0})


class ProductMoneyWithOrdersTests(unittest.TestCase):
    """Ocak sipariş dosyasından kesin; iade kargosu tahmini; Şubat tahmini."""

    def setUp(self):
        self.money = product_money(frame(MOVES), ORDER_LINES)
        self.table = self.money.products

    def test_exact_commission_is_refunded_on_return(self):
        self.assertEqual(self.table.loc['A', 'commission'], -240.0)   # Ocak 200 kesin + Şubat 40 tahmini
        self.assertEqual(self.table.loc['B', 'commission'], 0.0)      # −100 satışta, +100 iadede

    def test_return_shipping_is_the_package_outbound_and_estimated(self):
        self.assertEqual(self.table.loc['B', 'shipping'], -40.0)
        self.assertEqual(self.table.loc['B', 'return_shipping'], -40.0)
        self.assertEqual(self.table.loc['B', 'estimated'], -40.0)

    def test_estimated_only_where_no_order_line(self):
        self.assertEqual(self.table.loc['A', 'estimated'], -60.0)     # Şubat komisyon 40 + kargo 20
        self.assertEqual(self.table.loc['A', 'net'], 860.0)

    def test_refund_lands_in_the_return_month(self):
        lines = self.money.lines
        refund = lines[(lines['group'] == 'B') & (lines['item'] == 'commission') & (lines['amount'] > 0)]
        self.assertEqual(list(refund['date']), [pd.Timestamp('2026-01-20')])

    def test_unexplained_shipping_stays_in_store_total(self):
        # Ocak kargo 150 − (gidiş 60 + 40 + iade 40) = 10 TL siparişlere bağlanamadı.
        self.assertEqual(self.money.unassigned_shipping, -10.0)

    def test_estimated_rows_in_an_exact_month_use_that_months_rates(self):
        # C'nin sipariş satırı yok. Ocak kesin oranları: komisyon 400/2000 = %20, kargo 140/2000 = %7.
        money = product_money(frame(MOVES + [move('2026-01-10', 'Satış', 400, '9', 'C')]), ORDER_LINES)
        self.assertEqual(money.products.loc['C', 'commission'], -80.0)
        self.assertEqual(money.products.loc['C', 'shipping'], -28.0)
        self.assertEqual(money.products.loc['C', 'estimated'], -108.0)
        self.assertEqual(money.unassigned_shipping, 18.0)             # −150 + 140 + 28

    def test_unbilled_package_shipping_is_estimated(self):
        lines = ORDER_LINES.copy()
        lines.loc[0, 'shipping'] = float('nan')                       # A'nın paketi henüz faturalanmadı
        table = product_money(frame(MOVES), lines).products
        # Ocak kesin kargo satırları: B satış 40 + B iade 40 → 80/1000 = %8 → A 1000 × %8.
        self.assertEqual(table.loc['A', 'shipping'], -100.0)          # 80 + Şubat 20
        self.assertEqual(table.loc['A', 'commission'], -240.0)        # komisyon yine kesin


class ProductMoneyOptionsTests(unittest.TestCase):
    def test_period_filter_keeps_pools_of_the_whole_month(self):
        money = product_money(frame(MOVES), ORDER_LINES, start='2026-02-01', end='2026-02-28')
        self.assertEqual(list(money.products.index), ['A'])
        self.assertEqual(money.products.loc['A', 'net'], 140.0)
        self.assertEqual(money.unassigned_shipping, 0.0)
        self.assertEqual(money.store_only['tax'], 0.0)

    def test_by_model_with_an_unlisted_barcode_on_its_own_row(self):
        movements = frame(MOVES + [move('2026-01-10', 'Satış', 400, '9', 'C')])
        movements['model_code'] = movements['product_code'].map({'A': 'M1', 'B': 'M1'})
        table = product_money(movements, by='model_code').products
        self.assertEqual(sorted(table.index), ['C', 'M1'])
        self.assertEqual(table.loc['M1', 'sales'] + table.loc['C', 'sales'], 2100.0)
        self.assertEqual(table['commission'].sum(), -340.0)

    def test_grouping_column_must_exist(self):
        with self.assertRaisesRegex(ValueError, 'model_code'):
            product_money(frame(MOVES), by='model_code')

    def test_barcodeless_discount_stays_in_store_total(self):
        money = product_money(frame(MOVES + [move('2026-01-08', 'İndirim', -12)]))
        self.assertEqual(money.store_only['discounts'], -12.0)
        self.assertEqual(money.products['discounts'].sum(), -20.0)


if __name__ == '__main__':
    unittest.main()
