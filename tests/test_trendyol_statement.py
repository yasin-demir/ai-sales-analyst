"""Trendyol Cari Hesap Ekstresi okuyucusu. Dosyalar sentetik: gerçek ekstrenin sütunları, uydurma satırlar."""
import tempfile
import unittest
import unittest.mock
from datetime import datetime
from pathlib import Path

import pandas as pd
from openpyxl import Workbook

from src.trendyol_statement import COLUMNS, StatementError, read_statement, row_type, totals, unknown_types


HEADER = ['İşlem Tarihi', 'Kalem No/Fatura No', 'Ülke', 'Barkod', 'Fiş Türü', 'Dekont NO', 'Açıklama', 'Borç',
          'Alacak', 'Sipariş No', 'Ödeme Numarası', 'Vade Tarihi',
          'Komisyon/Yurt Dışı Stok Destek Bedeli Faturası No', 'Sipariş Tarihi', 'Şirket']


def row(day, label, debit=0, credit=0, order='-', barcode=None, order_day=None):
    """Gerçek ekstredeki gibi: sipariş dışı satırlarda Sipariş No '-', Barkod ve Sipariş Tarihi boş."""
    return [day, '-', 'Türkiye', barcode, label, '-', 'açıklama', debit, credit, order, '-', '01.01.2026 00:00',
            '-', order_day, 'Örnek Şirket']


# Elle hesaplanan küçük bir yıl: 2 satış, 1 iade, kupon + iptali, her kesinti türü, stopaj, ödeme, seyrek türler.
ROWS = [
    row(datetime(2026, 1, 5, 10, 30), 'Satış', credit=1000, order='111', barcode='BRK-1', order_day=datetime(2026, 1, 4)),
    row(datetime(2026, 1, 6, 9), 'Satış', credit=500.5, order='222', barcode='BRK-2', order_day=datetime(2026, 1, 6)),
    row(datetime(2026, 2, 3), 'İade', debit=500.5, order='222', barcode='BRK-2', order_day=datetime(2026, 1, 6)),
    row(datetime(2026, 1, 5), 'Kupon', debit=50, order='111', barcode='BRK-1', order_day=datetime(2026, 1, 4)),
    row(datetime(2026, 1, 7), 'Kupon İptal', credit=20, order='111', barcode='BRK-1', order_day=datetime(2026, 1, 4)),
    row(datetime(2026, 1, 12), 'Komisyon Faturası', debit=150),
    row(datetime(2026, 1, 12), 'Kargo Fatura', debit=80.25),
    row(datetime(2026, 1, 12), 'Platform Hizmet Bedeli', debit=10),
    row(datetime(2026, 1, 12), 'Reklam Bedeli', debit=100),
    row(datetime(2026, 1, 13), 'Tedarik Edememe', debit=30),
    row(datetime(2026, 1, 13), 'AZ-Uluslararası Hizmet Bedeli', debit=5),
    row(datetime(2026, 1, 13), 'E-ticaret Stopajı', debit=10),
    row(datetime(2026, 1, 20), 'Ödeme', debit=400),
    row(datetime(2026, 1, 21), 'Virman Ödemesi', debit=25),
    row(datetime(2026, 1, 21), 'Virman Ödemesi', credit=25),
    row(datetime(2026, 1, 22), 'Tedarikçi Faturası', credit=60),
]


def write_xlsx(folder, rows, header=HEADER, sheet='Detay', notice=None):
    workbook = Workbook()
    sheet_obj = workbook.active
    sheet_obj.title = sheet
    if notice:
        sheet_obj.append([notice])
    sheet_obj.append(header)
    for values in rows:
        sheet_obj.append(values)
    path = Path(folder) / 'ekstre.xlsx'
    workbook.save(path)
    return path


class ControlTests(unittest.TestCase):
    def read(self, rows):
        with tempfile.TemporaryDirectory() as folder:
            return read_statement(write_xlsx(folder, rows))

    def test_the_control_totals_come_from_the_cells(self):
        self.assertEqual(self.read(ROWS).totals, {'rows': 16, 'sales': 1500.5, 'returns': -500.5, 'balance': 644.75})

    def test_the_control_does_not_repeat_a_wrong_row_type(self):
        with unittest.mock.patch('src.trendyol_statement.row_type', lambda label: ('other', None, False)):
            statement = self.read(ROWS)
        self.assertEqual(totals(statement.movements).get('sale'), None)
        self.assertEqual(statement.totals['sales'], 1500.5)

    def test_the_types_found_in_the_2025_statement_have_a_group(self):
        groups = {'Eksik Ürün Faturası': ('fee', 'penalty'), 'Termin Gecikme Bedeli': ('fee', 'penalty'),
                  'Müşteri Duyuruları Faturası': ('fee', 'advertising'),
                  'Kurumsal Fatura - Trendyol Kupon': ('discount', None),
                  'Kurumsal Fatura - Trendyol Kupon İptali': ('discount', None),
                  'Hakediş Negatif Düzeltme': ('other', None), 'Komisyon Pozitif Düzeltme': ('other', None),
                  'İşlem Düzeltme Kaydı - Alacak': ('other', None), 'İşlem Düzeltme Kaydı - Borç': ('other', None),
                  'Kurumsal Yanlış KDV- İade- %10': ('other', None)}
        for label, group in groups.items():
            with self.subTest(label=label):
                self.assertEqual(row_type(label), (*group, True))

    def test_unknown_types_are_counted_and_rare_known_ones_are_not(self):
        rows = [*ROWS, row(datetime(2026, 1, 23), 'Yeni Bedel', debit=40), row(datetime(2026, 1, 24), 'Yeni Bedel', credit=10)]
        self.assertEqual(unknown_types(self.read(rows).movements), [{'label': 'Yeni Bedel', 'rows': 2, 'amount': 50.0}])
        self.assertEqual(unknown_types(self.read(ROWS).movements), [])


class StatementTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)

    def read(self, rows=ROWS, **options):
        return read_statement(write_xlsx(self.folder.name, rows, **options))

    def test_every_row_becomes_one_movement_in_the_common_format(self):
        statement = self.read()
        self.assertEqual(list(statement.movements.columns), list(COLUMNS))
        self.assertEqual(len(statement.movements), len(ROWS))
        self.assertEqual(statement.sheet, 'Detay')
        self.assertEqual(set(statement.movements['platform']), {'trendyol'})

    def test_totals_by_kind_match_hand_calculation(self):
        self.assertEqual(totals(self.read().movements), {
            'sale': 1500.5, 'return': -500.5, 'discount': -30.0,
            'fee:commission': -150.0, 'fee:shipping': -80.25, 'fee:service': -10.0, 'fee:advertising': -100.0,
            'fee:penalty': -30.0, 'fee:international': -5.0, 'tax': -10.0, 'payout': -400.0, 'other': 60.0})

    def test_amount_is_credit_minus_debit(self):
        movements = self.read().movements
        self.assertEqual(movements.loc[0, 'amount'], 1000.0)   # Satış: Alacak
        self.assertEqual(movements.loc[2, 'amount'], -500.5)   # İade: Borç

    def test_dash_and_blank_cells_are_missing(self):
        fee = self.read().movements.iloc[5]
        self.assertEqual(fee['kind'], 'fee')
        self.assertTrue(pd.isna(fee['order_id']))
        self.assertTrue(pd.isna(fee['product_code']))
        self.assertTrue(pd.isna(fee['order_date']))

    def test_sale_keeps_order_barcode_and_days_without_time(self):
        sale = self.read().movements.iloc[0]
        self.assertEqual((sale['order_id'], sale['product_code']), ('111', 'BRK-1'))
        self.assertEqual(sale['date'], pd.Timestamp('2026-01-05'))
        self.assertEqual(sale['order_date'], pd.Timestamp('2026-01-04'))

    def test_due_date_is_kept_for_every_row_without_time(self):
        self.assertEqual(set(self.read().movements['due_date']), {pd.Timestamp('2026-01-01')})

    def test_description_is_kept_except_for_sales_and_returns(self):
        movements = self.read().movements
        products = movements['kind'].isin(['sale', 'return'])
        self.assertTrue(movements.loc[products, 'description'].isna().all())
        self.assertEqual(set(movements.loc[~products, 'description']), {'açıklama'})

    def test_unknown_row_keeps_its_description(self):
        rows = ROWS + [row(datetime(2026, 3, 1), 'Yeni Bir Bedel', debit=7)]
        self.assertEqual(self.read(rows).movements.iloc[-1]['description'], 'açıklama')

    def test_statement_without_the_optional_columns_reads_the_same(self):
        drop = [HEADER.index('Açıklama'), HEADER.index('Vade Tarihi')]
        cut = lambda values: [value for index, value in enumerate(values) if index not in drop]  # noqa: E731
        full, short = self.read(), self.read([cut(values) for values in ROWS], header=cut(HEADER))
        added = ['due_date', 'description']
        self.assertTrue(short.movements[added].isna().all().all())
        pd.testing.assert_frame_equal(short.movements.drop(columns=added), full.movements.drop(columns=added))
        self.assertEqual(short.totals, full.totals)

    def test_unreadable_due_date_is_left_empty_and_the_file_is_accepted(self):
        broken = list(ROWS[0])
        broken[HEADER.index('Vade Tarihi')] = 'belirsiz'
        movements = self.read([broken, *ROWS[1:]]).movements
        self.assertTrue(pd.isna(movements.iloc[0]['due_date']))
        self.assertEqual(len(movements), len(ROWS))

    def test_return_keeps_the_sale_day_for_return_rate_by_sale_month(self):
        refund = self.read().movements.iloc[2]
        self.assertEqual(refund['date'].month, 2)
        self.assertEqual(refund['order_date'].month, 1)

    def test_rare_known_labels_are_other_but_not_unknown(self):
        statement = self.read()
        virman = statement.movements[statement.movements['source_label'] == 'Virman Ödemesi']
        self.assertEqual(set(virman['kind']), {'other'})
        self.assertEqual(virman['amount'].sum(), 0)
        self.assertEqual(statement.unknown_labels, [])

    def test_new_label_falls_into_other_and_is_reported_once(self):
        rows = ROWS + [row(datetime(2026, 3, 1), 'Yeni Bir Bedel', debit=7),
                       row(datetime(2026, 3, 2), 'Yeni Bir Bedel', debit=3)]
        statement = self.read(rows)
        self.assertEqual(statement.unknown_labels, ['Yeni Bir Bedel'])
        self.assertEqual(totals(statement.movements)['other'], 50.0)

    def test_labels_match_without_case_or_turkish_letters(self):
        self.assertEqual(row_type('SATIŞ')[:2], ('sale', None))
        self.assertEqual(row_type('satis')[:2], ('sale', None))
        self.assertEqual(row_type('e-ticaret stopaji')[:2], ('tax', None))
        self.assertEqual(row_type(' Komisyon Faturası ')[:2], ('fee', 'commission'))
        self.assertEqual(row_type('TEX Tazmin - İade- %0'), ('other', None, True))

    def test_header_below_a_notice_row_and_other_sheet_name(self):
        statement = self.read(notice='KVKK uyarısı: kişisel veriler...', sheet='Sayfa1')
        self.assertEqual(len(statement.movements), len(ROWS))
        self.assertEqual(statement.sheet, 'Sayfa1')

    def test_text_amounts_and_text_dates_in_turkish_format(self):
        rows = [row('14.03.2026 12:34', 'Satış', credit='1.234,56', order='9', barcode='B', order_day='13.03.2026')]
        sale = self.read(rows).movements.iloc[0]
        self.assertEqual(sale['amount'], 1234.56)
        self.assertEqual(sale['date'], pd.Timestamp('2026-03-14'))
        self.assertEqual(sale['order_date'], pd.Timestamp('2026-03-13'))

    def test_order_number_stored_as_excel_number_has_no_decimal(self):
        rows = [row(datetime(2026, 1, 5), 'Satış', credit=10, order=12345678901.0, barcode='B')]
        self.assertEqual(self.read(rows).movements.iloc[0]['order_id'], '12345678901')

    def test_blank_rows_are_skipped(self):
        rows = ROWS[:2] + [[None] * len(HEADER)] + ROWS[2:3]
        self.assertEqual(len(self.read(rows).movements), 3)

    def test_first_and_last_day(self):
        statement = self.read()
        self.assertEqual((statement.first_day, statement.last_day),
                         (pd.Timestamp('2026-01-05'), pd.Timestamp('2026-02-03')))


class WrongFileTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)

    def test_order_export_is_not_a_statement(self):
        path = write_xlsx(self.folder.name, [['1', 'Ayakkabı', 3]], header=['Sipariş No', 'Ürün Adı', 'Adet'])
        with self.assertRaisesRegex(StatementError, 'Cari Hesap Ekstresi gibi görünmüyor'):
            read_statement(path)

    def test_not_an_excel_file(self):
        path = Path(self.folder.name) / 'ekstre.xlsx'
        path.write_text('bu bir excel değil', encoding='utf-8')
        with self.assertRaisesRegex(StatementError, 'Excel olarak açılamadı'):
            read_statement(path)

    def test_no_movement_rows(self):
        with self.assertRaisesRegex(StatementError, 'hiç hareket'):
            read_statement(write_xlsx(self.folder.name, []))

    def test_bad_amount_names_the_excel_row(self):
        rows = ROWS[:1] + [row(datetime(2026, 1, 6), 'Satış', credit='on beş', order='3', barcode='B')]
        with self.assertRaisesRegex(StatementError, "3. satırdaki 'Alacak'"):
            read_statement(write_xlsx(self.folder.name, rows))

    def test_missing_label_on_a_filled_row(self):
        rows = [row(datetime(2026, 1, 6), None, credit=5)]
        with self.assertRaisesRegex(StatementError, "2. satırda 'Fiş Türü' boş"):
            read_statement(write_xlsx(self.folder.name, rows))

    def test_bad_date(self):
        rows = [row('dün', 'Satış', credit=5, order='3', barcode='B')]
        with self.assertRaisesRegex(StatementError, "'İşlem Tarihi' tarih değil"):
            read_statement(write_xlsx(self.folder.name, rows))


if __name__ == '__main__':
    unittest.main()
