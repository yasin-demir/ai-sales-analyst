"""Trendyol Ürün Listesi okuyucusu ve ekstreyle barkod eşleşmesi. Dosyalar sentetik."""
import tempfile
import unittest
from pathlib import Path

import pandas as pd
from openpyxl import Workbook

from src.excel_sheets import text
from src.trendyol_products import PRODUCT_COLUMNS, ProductListError, attach_products, read_products


HEADER = ['Partner ID', 'Barkod', 'Komisyon Oranı', 'Model Kodu', 'Ürün Rengi', 'Beden', 'Boyut/Ebat', 'Cinsiyet',
          'Marka', 'Kategori İsmi', 'Tedarikçi Stok Kodu', 'Ürün Adı', 'Ürün Açıklaması', 'KDV Oranı', 'Durum']


def product(code, model, name, color='Siyah', size='38', dimension=None, vat='10', commission='21.5', status=None,
            supplier='STK-1'):
    return ['1', code, commission, model, color, size, dimension, 'Kadın', 'Örnek', 'Ayakkabı', supplier, name,
            'açıklama', vat, status]


def plain(column):
    """Sütun → liste; boş hücre (pandas'ta NaN) → None."""
    return [None if pd.isna(value) else value for value in column]


ROWS = [
    product('A-38', 'MOD-A', 'Sandalet A, 38'),
    product('A-39', 'MOD-A', 'Sandalet A, 39', size='39'),
    product('B-1', 'MOD-B', 'Nevresim tek kişilik', size=None, dimension='Tek Kişilik', vat='20', commission='%18,5'),
    product('B-2', 'MOD-B', 'Nevresim çift kişilik', size=None, dimension='Çift Kişilik', vat='20',
            status='Ürün arşivlendi'),
]


def write_xlsx(folder, rows, header=HEADER, sheet='Ürünler', extra_sheet=True):
    workbook = Workbook()
    first = workbook.active
    first.title = sheet
    first.append(header)
    for values in rows:
        first.append(values)
    if extra_sheet:
        workbook.create_sheet('Termin Süresi Bilgileri').append(['Termin', 'Açıklama'])
    path = Path(folder) / 'urunler.xlsx'
    workbook.save(path)
    return path


class ProductListTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)

    def read(self, rows=ROWS, **options):
        return read_products(write_xlsx(self.folder.name, rows, **options))

    def test_one_row_per_barcode_in_the_common_format(self):
        result = self.read()
        self.assertEqual(list(result.products.columns), list(PRODUCT_COLUMNS))
        self.assertEqual(list(result.products['product_code']), ['A-38', 'A-39', 'B-1', 'B-2'])
        self.assertEqual(result.sheet, 'Ürünler')

    def test_variants_share_the_model_code(self):
        products = self.read().products
        self.assertEqual(products.groupby('model_code').size().to_dict(), {'MOD-A': 2, 'MOD-B': 2})
        self.assertEqual(plain(products['dimension']), [None, None, 'Tek Kişilik', 'Çift Kişilik'])
        self.assertEqual(plain(products['size']), ['38', '39', None, None])

    def test_rates_are_percent_numbers(self):
        products = self.read().products
        self.assertEqual(list(products['vat_rate']), [10.0, 10.0, 20.0, 20.0])
        self.assertEqual(list(products['commission_rate']), [21.5, 21.5, 18.5, 21.5])

    def test_status_and_supplier_code_kept_as_text(self):
        products = self.read().products
        self.assertEqual(products.loc[3, 'status'], 'Ürün arşivlendi')
        self.assertTrue(pd.isna(products.loc[0, 'status']))
        self.assertEqual(products.loc[0, 'supplier_code'], 'STK-1')

    def test_optional_columns_may_be_missing(self):
        header = ['Barkod', 'Model Kodu', 'Ürün Adı']
        products = self.read([['X-1', 'M-1', 'Kupa']], header=header).products
        self.assertEqual(products.loc[0, 'name'], 'Kupa')
        self.assertTrue(pd.isna(products.loc[0, 'category']))
        self.assertTrue(pd.isna(products.loc[0, 'vat_rate']))

    def test_numeric_barcode_cell_has_no_decimal(self):
        products = self.read([product(8690000000017.0, 'M', 'Kupa')]).products
        self.assertEqual(products.loc[0, 'product_code'], '8690000000017')

    def test_duplicate_barcode_keeps_first_row_and_is_reported(self):
        result = self.read(ROWS + [product('A-38', 'MOD-Z', 'Başka ürün')])
        self.assertEqual(len(result.products), 4)
        self.assertEqual(result.products.loc[0, 'model_code'], 'MOD-A')
        self.assertEqual(result.duplicate_codes, ['A-38'])

    def test_blank_rows_skipped(self):
        self.assertEqual(len(self.read(ROWS[:1] + [[None] * len(HEADER)] + ROWS[1:2]).products), 2)

    def test_other_sheet_name(self):
        self.assertEqual(self.read(sheet='Sayfa1', extra_sheet=False).sheet, 'Sayfa1')


class WrongProductFileTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)

    def check(self, rows, pattern, header=HEADER):
        with self.assertRaisesRegex(ProductListError, pattern):
            read_products(write_xlsx(self.folder.name, rows, header=header))

    def test_statement_is_not_a_product_list(self):
        self.check([['01.01.2026', 'Satış']], 'Ürün Listesi gibi görünmüyor', header=['İşlem Tarihi', 'Fiş Türü'])

    def test_empty_list(self):
        self.check([], 'hiç ürün')

    def test_missing_barcode_on_a_filled_row(self):
        self.check([product(None, 'M', 'Kupa')], "2. satırda 'Barkod' boş")

    def test_missing_model_code(self):
        self.check([product('X', None, 'Kupa')], "'Model Kodu' boş")

    def test_bad_rate(self):
        self.check([product('X', 'M', 'Kupa', vat='yüzde on')], "'KDV Oranı' değeri oran değil")

    def test_rate_out_of_range(self):
        self.check([product('X', 'M', 'Kupa', commission='215')], '0–100 arasında değil')


class AttachTests(unittest.TestCase):
    def setUp(self):
        products = pd.DataFrame([['A-38', 'MOD-A', 'Sandalet A, 38', 'Ayakkabı'],
                                 ['B-1', 'MOD-B', 'Nevresim tek', 'Ev']],
                                columns=['product_code', 'model_code', 'name', 'category'])
        movements = pd.DataFrame([
            [pd.Timestamp('2026-01-05'), 'sale', 300.0, 'A-38'],
            [pd.Timestamp('2026-01-06'), 'sale', 100.0, 'GONE-1'],
            [pd.Timestamp('2026-01-09'), 'return', -100.0, 'GONE-1'],
            [pd.Timestamp('2026-01-07'), 'sale', 100.0, 'B-1'],
            [pd.Timestamp('2026-01-08'), 'fee', -40.0, None],
        ], columns=['date', 'kind', 'amount', 'product_code'])
        self.result = attach_products(movements, products)

    def test_product_columns_added_and_rows_kept(self):
        joined = self.result.movements
        self.assertEqual(len(joined), 5)
        self.assertEqual(joined.loc[0, 'model_code'], 'MOD-A')
        self.assertEqual(joined.loc[3, 'category'], 'Ev')
        self.assertTrue(pd.isna(joined.loc[4, 'model_code']))  # kesinti: barkod yok, eşleşme dışı

    def test_unmatched_barcodes_reported_with_sales(self):
        unmatched = self.result.unmatched
        self.assertEqual(list(unmatched['product_code']), ['GONE-1'])
        self.assertEqual(unmatched.loc[0, 'rows'], 2)
        self.assertEqual(unmatched.loc[0, 'sales'], 100.0)
        self.assertEqual(unmatched.loc[0, 'last_day'], pd.Timestamp('2026-01-09'))

    def test_matched_sales_share(self):
        self.assertAlmostEqual(self.result.matched_sales_share, 0.8)  # 400 / 500


class SharedHelperTests(unittest.TestCase):
    def test_text_cell(self):
        self.assertIsNone(text('-'))
        self.assertIsNone(text(' '))
        self.assertIsNone(text(float('nan')))
        self.assertEqual(text(12.0), '12')
        self.assertEqual(text(' ab '), 'ab')


if __name__ == '__main__':
    unittest.main()
