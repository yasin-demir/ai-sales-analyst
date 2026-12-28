"""Sentetik büyük veri ve varyantlı ürün listesi.

1. On binlerce hareketlik bir yıl: eline geçen para hesabı hızlı mı, kargo ekstreyle tutarlı mı?
2. Excel'den okuma hızı (yavaş, isteğe bağlı): TRENDYOL_BIG_EXCEL=1 ile çalışır.
3. Boyut/Ebat varyantlı ürün listesi: maliyet sorusunun varsayılanı (D11).
"""
import os
import random
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
from openpyxl import Workbook

from src.trendyol_money import product_money, store_money
from src.trendyol_products import cost_question_defaults, read_products
from src.trendyol_statement import COLUMNS, read_statement, row_type
from tests.test_trendyol_products import product, write_xlsx as write_products
from tests.test_trendyol_statement import HEADER, row


SALES = 40_000
BARCODES = 3_000
FIRST_ORDER_MONTH = 6          # sipariş dosyası Haziran'dan başlar (paneldeki ~6 ay sınırı gibi)


def synthetic_year(sales=SALES, seed=7):
    """Bir yıllık hareketler + Haziran–Aralık sipariş satırları. Her satış bir sipariş, %15'i iade edilir."""
    rnd = random.Random(seed)
    moves, lines = [], []
    commission, shipping = {}, {}

    def add(day, label, amount, order=None, code=None):
        kind, fee_type, _ = row_type(label)
        moves.append((pd.Timestamp(day.date()), 'trendyol', kind, fee_type, round(amount, 2), order, code, pd.NaT,
                      label, pd.NaT, None))

    start = datetime(2026, 1, 1)
    for number in range(sales):
        day = start + timedelta(days=rnd.randrange(365))
        order, code = str(10 ** 10 + number), f'BRK-{rnd.randrange(BARCODES)}'
        price = round(rnd.uniform(100, 2000), 2)
        fee, cargo = round(price * rnd.choice((0.15, 0.2, 0.215)), 2), round(rnd.choice((60.0, 93.05, 129.58)), 2)
        add(day, 'Satış', price, order, code)
        commission[day.month] = commission.get(day.month, 0.0) - fee
        shipping[day.month] = shipping.get(day.month, 0.0) - cargo
        if day.month >= FIRST_ORDER_MONTH:
            billed = rnd.random() > 0.05                     # %5'inin kargosu henüz faturalanmamış
            lines.append({'order_id': order, 'product_code': code, 'billed_amount': price, 'commission': fee,
                          'shipping': cargo if billed else float('nan')})
        if rnd.random() < 0.15:
            back = min(day + timedelta(days=rnd.randrange(3, 20)), datetime(2026, 12, 31))
            add(back, 'İade', -price, order, code)
            commission[back.month] = commission.get(back.month, 0.0) + fee
            shipping[back.month] = shipping.get(back.month, 0.0) - cargo
        if rnd.random() < 0.05:
            add(day, 'Kupon', -round(price * 0.1, 2), order, code)
    for month in range(1, 13):
        last = datetime(2026, month, 28)
        add(last, 'Komisyon Faturası', commission.get(month, 0.0))
        add(last, 'Kargo Fatura', shipping.get(month, 0.0) * 1.03)   # %3'ü siparişlere bağlanamayan kargo
        add(last, 'Platform Hizmet Bedeli', -500)
        add(last, 'E-ticaret Stopajı', -250)
        add(last, 'Ödeme', -50_000)
    return pd.DataFrame(moves, columns=list(COLUMNS)), pd.DataFrame(lines)


class LargeYearTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.movements, cls.order_lines = synthetic_year()
        started = time.perf_counter()
        cls.store = store_money(cls.movements)
        cls.products = product_money(cls.movements, cls.order_lines)
        cls.seconds = time.perf_counter() - started

    def test_size_is_tens_of_thousands(self):
        self.assertGreater(len(self.movements), 45_000)

    def test_both_calculations_are_fast(self):
        self.assertLess(self.seconds, 10, f'{self.seconds:.1f} sn')

    def test_store_net_is_every_movement_except_payouts(self):
        expected = self.movements.loc[self.movements['kind'] != 'payout', 'amount'].sum()
        self.assertAlmostEqual(self.store.total['net'], expected, delta=0.05)
        self.assertEqual(self.store.payouts, -600_000.0)

    def test_shipping_on_products_plus_unassigned_equals_the_statement(self):
        table = self.products.products
        assigned = table['shipping'].sum() + table['return_shipping'].sum()
        self.assertAlmostEqual(assigned + self.products.unassigned_shipping, self.store.total['shipping'],
                               delta=len(table) * 0.01 + 1)

    def test_unassigned_shipping_is_close_to_the_planted_three_percent(self):
        planted = self.store.months.loc['2026-06':, 'shipping'].sum() * 0.03 / 1.03
        self.assertAlmostEqual(self.products.unassigned_shipping, planted, delta=abs(planted) * 0.15)

    def test_months_before_the_order_file_split_the_whole_commission(self):
        lines = self.products.lines
        early = lines[(lines['item'] == 'commission') & (lines['date'] < '2026-06-01')]
        self.assertTrue(early['estimated'].all())
        ledger = self.store.months.loc[:'2026-05', 'commission'].sum()
        self.assertAlmostEqual(early['amount'].sum(), ledger, delta=len(early) * 0.01 + 1)

    def test_every_barcode_has_one_row(self):
        self.assertEqual(len(self.products.products), BARCODES)


@unittest.skipUnless(os.environ.get('TRENDYOL_BIG_EXCEL'), 'yavaş: TRENDYOL_BIG_EXCEL=1 ile çalışır')
class LargeExcelTests(unittest.TestCase):
    """40.000 satırlık ekstreyi Excel'den okur. Ölçüm (14 Aralık): yazma ~9 sn, okuma ~13 sn (openpyxl)."""

    def test_reading_a_large_statement(self):
        rnd = random.Random(3)
        with tempfile.TemporaryDirectory() as folder:
            workbook = Workbook(write_only=True)
            sheet = workbook.create_sheet('Detay')
            sheet.append(HEADER)
            total = 0.0
            for number in range(SALES):
                day = datetime(2026, 1, 1) + timedelta(minutes=rnd.randrange(365 * 24 * 60))
                amount = round(rnd.uniform(100, 2000), 2)
                total += amount
                sheet.append(row(day, 'Satış', credit=amount, order=str(10 ** 9 + number),
                                 barcode=f'B{rnd.randrange(BARCODES)}', order_day=day))
            path = Path(folder) / 'ekstre.xlsx'
            workbook.save(path)
            started = time.perf_counter()
            statement = read_statement(path)
            seconds = time.perf_counter() - started
        self.assertEqual(len(statement.movements), SALES)
        self.assertAlmostEqual(store_money(statement.movements).total['sales'], total, delta=0.05)
        self.assertLess(seconds, 60, f'{seconds:.1f} sn')
        print(f'\n{SALES} satırlık ekstre {seconds:.1f} sn içinde okundu.')


class VariantCostDefaultTests(unittest.TestCase):
    """Maliyet giriş ekranında "Bütün çeşitleri aynı fiyata alıyorum" kutusunun varsayılanı (D11)."""

    ROWS = [
        # Ayakkabı: yalnızca beden ayrı → aynı fiyat.
        *[product(f'S-{size}', 'SHOE', f'Sandalet {size}', size=str(size)) for size in range(36, 41)],
        # Tişört: renk ve beden ayrı → aynı fiyat.
        product('T-1', 'TEE', 'Tişört siyah S', color='Siyah', size='S'),
        product('T-2', 'TEE', 'Tişört beyaz M', color='Beyaz', size='M'),
        # Nevresim: Boyut/Ebat ayrı → ayrı fiyat.
        product('N-1', 'BED', 'Nevresim tek', size=None, dimension='Tek Kişilik'),
        product('N-2', 'BED', 'Nevresim çift', size=None, dimension='Çift Kişilik'),
        # Krem: hacim ve renk ayrı → ayrı fiyat.
        product('K-50', 'CREAM', 'Krem 50 ml', color='Beyaz', size=None, dimension='50 ml'),
        product('K-100', 'CREAM', 'Krem 100 ml', color='Krem', size=None, dimension='100 ml'),
        # Paket: bir çeşitte Boyut/Ebat boş, ötekinde '3'lü' → ayrı fiyat.
        product('P-1', 'PACK', 'Çorap tek', size=None),
        product('P-3', 'PACK', "Çorap 3'lü", size=None, dimension="3'lü"),
        # Tek çeşitli model.
        product('Y-1', 'SOLO', 'Yazma'),
    ]

    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as folder:
            products = read_products(write_products(folder, cls.ROWS)).products
        cls.table = cost_question_defaults(products)

    def test_one_row_per_model_with_variant_count(self):
        self.assertEqual(list(self.table.index), ['SHOE', 'TEE', 'BED', 'CREAM', 'PACK', 'SOLO'])
        self.assertEqual(list(self.table['variants']), [5, 2, 2, 2, 2, 1])

    def test_size_and_colour_variants_default_to_the_same_price(self):
        self.assertEqual(self.table.loc['SHOE', 'varies'], ('size',))
        self.assertEqual(self.table.loc['TEE', 'varies'], ('color', 'size'))
        self.assertTrue(self.table.loc['SHOE', 'same_price'])
        self.assertTrue(self.table.loc['TEE', 'same_price'])

    def test_dimension_variants_default_to_separate_prices(self):
        self.assertEqual(self.table.loc['BED', 'varies'], ('dimension',))
        self.assertEqual(self.table.loc['CREAM', 'varies'], ('color', 'dimension'))
        for model in ('BED', 'CREAM', 'PACK'):
            self.assertFalse(self.table.loc[model, 'same_price'], model)

    def test_single_variant_model(self):
        self.assertEqual(self.table.loc['SOLO', 'varies'], ())
        self.assertTrue(self.table.loc['SOLO', 'same_price'])


if __name__ == '__main__':
    unittest.main()
