"""Trendyol sipariş dosyası okuyucusu. Dosyalar sentetik; kişisel bilgi sütunları uydurma değerlerle dolu ve
çıktıda hiçbirinin görünmediği denetlenir."""
import tempfile
import unittest
from pathlib import Path

import pandas as pd
from openpyxl import Workbook

from src.excel_sheets import day, number
from src.trendyol_orders import LINE_COLUMNS, PERSONAL_HEADERS, OrderFileError, read_orders


NOTICE = 'Excel üzerinden yapılan işlemlerde kişisel verilerin korunması...'
HEADER = ['Barkod', 'Paket No', 'Kargo Firması', 'Sipariş Tarihi', 'Kargo Kodu', 'Sipariş Numarası', 'Alıcı',
          'Teslimat Adresi', 'İl', 'İlçe', 'Ürün Adı', 'Sipariş Statüsü', 'E-Posta', 'Komisyon Oranı', 'Adet',
          'Birim Fiyatı', 'Satış Tutarı', 'İndirim Tutarı', 'Trendyol İndirim Tutarı', 'Faturalanacak Tutar',
          'Teslim Tarihi', 'Kargodan alınan desi', 'Faturalanan Kargo Tutarı', 'Vergi Kimlik Numarası', 'Ülke',
          'Müşteri Telefon No', 'Mikro İhracat']
PERSONAL_VALUES = ('Ayşe Örnekkişi', 'Gizli Sokak No:1', 'ayse@ornek.test', '05550000000', '11111111111', 'KRG-SECRET')


def line(order, package, barcode, ordered='01.06.2026 10:15', quantity='1', price='1000.00', discount='0.00',
         rate='20.0', shipping='93.05', status='Teslim Edildi', country='Türkiye', city='İstanbul'):
    count = int(quantity) if str(quantity).isdigit() else 1  # bozuk adet testinde tutar yine hesaplanabilsin
    billed = f'{float(price) * count - float(discount):.2f}'
    values = {
        'Barkod': barcode, 'Paket No': package, 'Kargo Firması': 'Örnek Kargo', 'Sipariş Tarihi': ordered,
        'Kargo Kodu': 'KRG-SECRET', 'Sipariş Numarası': order, 'Alıcı': 'Ayşe Örnekkişi',
        'Teslimat Adresi': 'Gizli Sokak No:1', 'İl': city, 'İlçe': 'Kadıköy', 'Ürün Adı': 'Sandalet',
        'Sipariş Statüsü': status, 'E-Posta': 'ayse@ornek.test', 'Komisyon Oranı': rate, 'Adet': quantity,
        'Birim Fiyatı': price, 'Satış Tutarı': f'{float(price) * count:.2f}', 'İndirim Tutarı': discount,
        'Trendyol İndirim Tutarı': '0.00', 'Faturalanacak Tutar': billed, 'Teslim Tarihi': '04.06.2026 12:00',
        'Kargodan alınan desi': '2.0', 'Faturalanan Kargo Tutarı': shipping, 'Vergi Kimlik Numarası': '11111111111',
        'Ülke': country, 'Müşteri Telefon No': '05550000000', 'Mikro İhracat': 'Hayır',
    }
    return [values[header] for header in HEADER]


ROWS = [
    line('100', 'P1', 'A-38'),
    # İki ürünlü paket: kargo (120 TL) her iki satırda da yazılı; satırlara faturalanacak tutar payıyla bölünür.
    line('200', 'P2', 'A-39', ordered='02.06.2026 09:00', price='300.00', shipping='120.00'),
    line('200', 'P2', 'B-1', ordered='02.06.2026 09:00', price='100.00', shipping='120.00', rate='10.0'),
    line('300', 'P3', 'C-1', ordered='03.06.2026 18:30', quantity='2', price='250.00', discount='50.00',
         shipping='Henüz fatura kesilmemiştir.', status='Kargolandı', country='Azerbaycan', city='Bakü'),
]


def write_xlsx(folder, rows, name='siparisler.xlsx', header=HEADER, notice=NOTICE):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = 'Tedarikci_Siparisleri'
    if notice:
        sheet.append([notice])
    sheet.append(header)
    for values in rows:
        sheet.append(values)
    path = Path(folder) / name
    workbook.save(path)
    return path


class OrderReaderTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)

    def read(self, rows=ROWS, **options):
        return read_orders(write_xlsx(self.folder.name, rows, **options))

    def test_one_row_per_order_line_in_the_common_format(self):
        lines = self.read().lines
        self.assertEqual(list(lines.columns), list(LINE_COLUMNS))
        self.assertEqual(list(lines['product_code']), ['A-38', 'A-39', 'B-1', 'C-1'])

    def test_personal_data_never_leaves_the_reader(self):
        result = self.read()
        cells = {str(value) for value in result.lines.astype(str).to_numpy().ravel()}
        for secret in PERSONAL_VALUES:
            self.assertFalse(any(secret in cell for cell in cells), secret)
        self.assertFalse(set(result.lines.columns) & set(PERSONAL_HEADERS))
        self.assertEqual(set(result.skipped_personal),
                         {'Alıcı', 'Teslimat Adresi', 'E-Posta', 'Kargo Kodu', 'Vergi Kimlik Numarası',
                          'Müşteri Telefon No'})

    def test_quantity_amounts_and_dates(self):
        last = self.read().lines.iloc[3]
        self.assertEqual(last['quantity'], 2)
        self.assertEqual((last['sales_amount'], last['discount'], last['billed_amount']), (500.0, 50.0, 450.0))
        self.assertEqual(last['order_date'], pd.Timestamp('2026-06-03'))
        self.assertEqual(last['delivered_date'], pd.Timestamp('2026-06-04'))

    def test_commission_is_billed_amount_times_rate_before_returns(self):
        lines = self.read().lines
        self.assertEqual(list(lines['commission']), [200.0, 60.0, 10.0, 90.0])

    def test_package_shipping_is_split_by_billed_share_and_counted_once(self):
        lines = self.read().lines
        self.assertEqual(lines.loc[0, 'shipping'], 93.05)
        self.assertEqual((lines.loc[1, 'shipping'], lines.loc[2, 'shipping']), (90.0, 30.0))  # 300:100 of 120
        self.assertAlmostEqual(lines['shipping'].sum(), 213.05)

    def test_unbilled_shipping_is_missing_and_counted(self):
        result = self.read()
        self.assertTrue(pd.isna(result.lines.loc[3, 'shipping']))
        self.assertEqual(result.unbilled_packages, 1)

    def test_region_and_export_fields(self):
        last = self.read().lines.iloc[3]
        self.assertEqual((last['country'], last['city'], last['micro_export']), ('Azerbaycan', 'Bakü', False))
        self.assertEqual(last['status'], 'Kargolandı')

    def test_header_on_first_row_also_works(self):
        self.assertEqual(len(self.read(notice=None).lines), 4)

    def test_optional_columns_may_be_missing(self):
        header = ['Sipariş Numarası', 'Paket No', 'Barkod', 'Sipariş Tarihi', 'Adet', 'Faturalanacak Tutar']
        lines = self.read([['1', 'P', 'X', '05.06.2026', '1', '99.90']], header=header).lines
        self.assertEqual(lines.loc[0, 'billed_amount'], 99.9)
        self.assertTrue(pd.isna(lines.loc[0, 'shipping']))
        self.assertTrue(pd.isna(lines.loc[0, 'commission']))


class SeveralFilesTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)

    def test_overlapping_exports_count_a_line_once_and_prefer_billed_shipping(self):
        old = write_xlsx(self.folder.name, [line('300', 'P3', 'C-1', shipping='Henüz fatura kesilmemiştir.')],
                         name='kasim_ilk.xlsx')
        new = write_xlsx(self.folder.name, [line('300', 'P3', 'C-1', shipping='98.34'), line('400', 'P4', 'D-1')],
                         name='kasim_yeniden.xlsx')
        result = read_orders([old, new])
        self.assertEqual(result.files, 2)
        self.assertEqual(len(result.lines), 2)
        self.assertEqual(result.duplicate_lines, 1)
        self.assertEqual(result.lines.loc[0, 'shipping'], 98.34)
        self.assertEqual(result.unbilled_packages, 0)


class WrongOrderFileTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)

    def check(self, rows, pattern, header=HEADER):
        with self.assertRaisesRegex(OrderFileError, pattern):
            read_orders(write_xlsx(self.folder.name, rows, header=header))

    def test_product_list_is_not_an_order_file(self):
        self.check([['X', 'M', 'Kupa']], 'sipariş dosyası gibi görünmüyor', header=['Barkod', 'Model Kodu', 'Ürün Adı'])

    def test_empty(self):
        self.check([], 'hiç sipariş')

    def test_bad_quantity(self):
        self.check([line('1', 'P', 'X', quantity='iki')], "'Adet' pozitif tam sayı değil")

    def test_bad_date(self):
        self.check([line('1', 'P', 'X', ordered='dün')], "'Sipariş Tarihi' tarih değil")

    def test_bad_amount(self):
        self.check([line('1', 'P', 'X', rate='yirmi')], "'Komisyon Oranı' değeri sayı değil")

    def test_missing_order_number(self):
        self.check([line(None, 'P', 'X')], "3. satırda 'Sipariş Numarası' boş")


class SharedParsingTests(unittest.TestCase):
    def test_number_formats(self):
        for value in ('1234.56', '1234,56', '1.234,56', '1,234.56', ' 1.234,56 TL', 1234.56):
            self.assertEqual(number(value), 1234.56, value)
        self.assertIsNone(number('-'))
        with self.assertRaises(ValueError):
            number('on beş')

    def test_day_formats(self):
        self.assertEqual(day('14.03.2026 12:34'), pd.Timestamp('2026-03-14'))
        self.assertTrue(pd.isna(day(None)))
        with self.assertRaises(ValueError):
            day('dün')


if __name__ == '__main__':
    unittest.main()
