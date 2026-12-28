"""İki Trendyol dosyasının API'den yüklenmesi: tanıma, uyarılar, soruya hazır tablolar. Dosyalar sentetik."""
from datetime import datetime, timezone
from pathlib import Path
import json
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from openpyxl import Workbook
import pandas as pd

from src.api import create_app
from src.sales_tools import answer_with_tools
from src.sessions import SessionContext
from src.trendyol_files import FileRefused, read_upload, recognize
from src.trendyol_money_table import build_money_table
from src.trendyol_products import read_products
from src.trendyol_sales_table import build_sales_table
from src.trendyol_statement import read_statement
from src.trendyol_store import StoreEmpty, TrendyolStore, _log_label, _read_frame, build_tables
from tests.test_trendyol_products import HEADER as PRODUCT_HEADER, product
from tests.test_trendyol_statement import HEADER as STATEMENT_HEADER, ROWS, row

NOW = datetime(2026, 3, 1, 12, tzinfo=timezone.utc)
LIMITS = (2048, 100 * 1024**2)
MARCH = row(datetime(2026, 2, 20), 'Satış', credit=300, order='333', barcode='0099', order_day=datetime(2026, 2, 20))
STATEMENT_ROWS = [*ROWS, MARCH]
PRODUCT_ROWS = [product('BRK-1', 'MOD-A', 'Lamba'), product('BRK-2', 'MOD-B', 'Vazo'), product('0099', 'MOD-C', 'Saat')]
ORDER_HEADER = ['Barkod', 'Paket No', 'Sipariş Numarası', 'Alıcı', 'Teslimat Adresi', 'Ürün Adı', 'Adet']
REPORT_HEADER = ['Barkod', 'Ürün Adı', 'Model Kodu', 'Kategori', 'Brüt Satış Adedi', 'Net Ciro']
CITY_HEADER = ['İl', 'İlçe', 'Sipariş Adedi', 'Sipariş Dağılım%', 'Müşteri Adedi', 'Müşteri Dağılım%']


def workbook(folder, name, header, rows, notice=None):
    book = Workbook()
    if notice:
        book.active.append([notice])
    book.active.append(header)
    for values in rows:
        book.active.append(values)
    path = Path(folder) / f'{name}.xlsx'
    book.save(path)
    return path


class FolderCase(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.statement = workbook(self.folder, 'a', STATEMENT_HEADER, STATEMENT_ROWS)
        self.products = workbook(self.folder, 'b', PRODUCT_HEADER, PRODUCT_ROWS)


class RecognizeTests(FolderCase):
    def refused(self, path):
        with self.assertRaises(FileRefused) as caught:
            read_upload(path, *LIMITS)
        return caught.exception

    def test_the_two_files_are_told_apart_by_their_headers(self):
        self.assertEqual(recognize(self.statement), 'statement')
        self.assertEqual(recognize(self.products), 'products')
        noticed = workbook(self.folder, 'n', STATEMENT_HEADER, ROWS, notice='KVKK uyarısı')
        self.assertEqual(recognize(noticed), 'statement')

    def test_other_trendyol_files_are_named_and_refused(self):
        cases = [('orders', ORDER_HEADER, 'sipariş dosyası'), ('sales_report', REPORT_HEADER, 'satış raporu'),
                 ('distribution', CITY_HEADER, 'dağılım')]
        for code, header, name in cases:
            with self.subTest(code=code):
                error = self.refused(workbook(self.folder, code, header, [['x'] * len(header)]))
                self.assertEqual(error.code, code)
                self.assertIn(name, error.text)
                self.assertIn('ürün listesi', error.text)

    def test_the_sales_report_is_not_taken_for_the_product_list(self):
        path = workbook(self.folder, 'r', REPORT_HEADER, [['BRK-1', 'Lamba', 'MOD-A', 'Ev', 3, 100]])
        self.assertEqual(len(read_products(path).products), 1)   # okuyucu tek başına kabul ederdi
        self.assertEqual(self.refused(path).code, 'sales_report')

    def test_broken_unknown_and_empty_files(self):
        text = self.folder / 't.xlsx'
        text.write_text('merhaba', encoding='utf-8')
        self.assertEqual(self.refused(text).code, 'not_excel')
        text.write_bytes(b'\xd0\xcf\x11\xe0 eski')
        self.assertEqual(self.refused(text).code, 'old_excel')
        self.assertEqual(self.refused(workbook(self.folder, 'u', ['a', 'b'], [[1, 2]])).code, 'unknown_file')
        self.assertEqual(self.refused(workbook(self.folder, 'e', [], [])).code, 'empty')
        with self.assertRaises(FileRefused) as caught:
            read_upload(self.statement, 2048, 10)
        self.assertEqual(caught.exception.code, 'too_big')

    def test_a_statement_without_a_column_says_which(self):
        header = [name for name in STATEMENT_HEADER if name != 'Sipariş Tarihi']
        error = self.refused(workbook(self.folder, 'm', header, []))
        self.assertEqual(error.code, 'missing_columns')
        self.assertIn('Sipariş Tarihi', error.text)

    def test_a_statement_without_sales_and_an_unreadable_row(self):
        fee = row(datetime(2026, 1, 12), 'Komisyon Faturası', debit=150)
        self.assertEqual(self.refused(workbook(self.folder, 's', STATEMENT_HEADER, [fee])).code, 'no_sales')
        bad = row(datetime(2026, 1, 12), 'Satış', credit='çok')
        error = self.refused(workbook(self.folder, 'x', STATEMENT_HEADER, [bad]))
        self.assertEqual(error.code, 'unreadable')
        self.assertIn('2. satır', error.text)


class ApiTests(FolderCase):
    def setUp(self):
        super().setUp()
        self.now = NOW
        self.root = self.folder / 'store'
        self.app = create_app(self.root, clock=lambda: self.now)
        self.client = TestClient(self.app, base_url='http://localhost')
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        self.headers = self.session()

    def session(self):
        token = self.client.post('/v1/sessions', json={}).json()['access_token']
        return {'Authorization': 'Bearer ' + token}

    def send(self, path, headers=None):
        content = path if isinstance(path, bytes) else path.read_bytes()
        return self.client.post('/v1/trendyol/files', headers=headers or self.headers, content=content)

    def upload(self, path, headers=None):
        response = self.send(path, headers)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def status(self, headers=None):
        return self.client.get('/v1/trendyol', headers=headers or self.headers).json()

    def context(self):
        return self.app.state.datasets.sessions.authenticate(self.headers['Authorization'].split()[1])

    def stored(self):
        return sorted(path.name for path in (self.root / 'trendyol').rglob('*') if path.is_file())

    def test_two_files_in_either_order_make_a_store_ready_for_questions(self):
        self.assertEqual(self.status()['status'], 'empty')
        first = self.upload(self.products)
        self.assertEqual((first['status'], first['outcome']), ('incomplete', 'added'))
        self.assertEqual([item['kind'] for item in first['missing']], ['statement'])
        self.assertIn('Yıllık', first['message'])
        with self.assertRaises(StoreEmpty):
            self.app.state.datasets.trendyol.tables(self.context())

        second = self.upload(self.statement)
        self.assertEqual((second['status'], second['missing'], second['warnings']), ('ready', [], []))
        self.assertIn('soru sorabilirsiniz', second['message'])
        self.assertEqual(second['files'][0]['first_day'], '2026-01-05')
        self.assertEqual(second['files'][0]['last_day'], '2026-02-20')
        self.assertEqual(self.status()['files'], second['files'])

        tables = self.app.state.datasets.trendyol.tables(self.context())
        reply = {'choices': [{'finish_reason': 'tool_calls', 'message': {'content': '', 'tool_calls': [
            {'id': 'c', 'type': 'function', 'function': {'name': 'query', 'arguments': json.dumps(
                {'metric': 'sales', 'period': {'type': 'month', 'month': 1}, 'group_by': 'product'})}}]}}]}
        answer = answer_with_tools('Ocakta en çok satan ürünler', tables.path, tables.config, self.now.date(),
                                   returns_rule=tables.returns_rule, money_path=tables.money_path, present=True,
                                   transport=lambda payload: reply)
        self.assertEqual(answer['status'], 'ok', answer['text'])
        self.assertIn('Lamba', answer['text'])

    def test_stored_tables_equal_the_ones_built_straight_from_the_files(self):
        self.upload(self.statement)
        self.upload(self.products)
        tables = self.app.state.datasets.trendyol.tables(self.context())
        movements, products = read_statement(self.statement).movements, read_products(self.products).products
        for frame, path in ((build_sales_table(movements, products).frame, tables.path),
                            (build_money_table(movements, products), tables.money_path)):
            direct = self.folder / 'direct.csv'
            frame.to_csv(direct, index=False, encoding='utf-8-sig')
            self.assertEqual(path.read_bytes(), direct.read_bytes())
        saved = _read_frame(tables.path.with_name('statement.csv'))
        self.assertIn('0099', saved['product_code'].tolist())
        self.assertTrue(saved['due_date'].notna().all())
        self.assertIn('açıklama', saved['description'].tolist())

    def test_the_excel_itself_is_not_kept(self):
        self.upload(self.statement)
        self.send(workbook(self.folder, 'o', ORDER_HEADER, [['x'] * 7]))
        self.assertEqual(self.stored(), ['state.json', 'statement.csv'])

    def test_a_refused_file_changes_nothing(self):
        before = self.upload(self.statement)
        response = self.send(workbook(self.folder, 'o', ORDER_HEADER, [['x'] * 7]))
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()['code'], 'orders')
        self.assertIn('kaydetmedik', response.json()['detail'])
        self.assertEqual(self.send(b'').json()['code'], 'not_excel')
        self.assertEqual(self.status()['files'], before['files'])

    def test_the_same_file_twice_and_a_newer_statement(self):
        self.upload(self.products)
        self.upload(self.statement)
        again = self.upload(self.statement)
        self.assertEqual((again['outcome'], again['status']), ('duplicate', 'ready'))
        self.assertIn('zaten yüklediniz', again['message'])
        newer = workbook(self.folder, 'y', STATEMENT_HEADER, [*STATEMENT_ROWS, row(
            datetime(2026, 2, 28), 'Satış', credit=700, order='444', barcode='BRK-1', order_day=datetime(2026, 2, 28))])
        replaced = self.upload(newer)
        self.assertEqual((replaced['outcome'], replaced['status']), ('replaced', 'ready'))
        self.assertIn('28 Şubat 2026', replaced['message'])
        self.assertIn('20 Şubat 2026', replaced['message'])
        sales = pd.read_csv(self.app.state.datasets.trendyol.tables(self.context()).path)
        self.assertIn(700, sales['Satış'].tolist())

    def test_warnings_do_not_stop_the_seller(self):
        self.now = datetime(2026, 6, 1, tzinfo=timezone.utc)
        self.headers = self.session()
        self.upload(self.statement)
        other = self.upload(workbook(self.folder, 'p', PRODUCT_HEADER, [product('ZZZ', 'M', 'Başka')]))
        self.assertEqual(other['status'], 'ready')
        self.assertEqual({item['code'] for item in other['warnings']},
                         {'short_period', 'old_statement', 'different_store'})
        partial = self.upload(workbook(self.folder, 'q', PRODUCT_HEADER, PRODUCT_ROWS[:2]))
        texts = {item['code']: item['text'] for item in partial['warnings']}
        self.assertIn('1 ürün', texts['unlisted_products'])
        self.assertNotIn('different_store', texts)

    def ask(self, **arguments):
        tables = self.app.state.datasets.trendyol.tables(self.context())
        reply = {'choices': [{'finish_reason': 'tool_calls', 'message': {'content': '', 'tool_calls': [
            {'id': 'c', 'type': 'function', 'function': {'name': 'query', 'arguments': json.dumps(arguments)}}]}}]}
        return answer_with_tools('q', tables.path, tables.config, self.now.date(), returns_rule=tables.returns_rule,
                                 money_path=tables.money_path, present=True, transport=lambda payload: reply)

    def test_the_seller_sees_that_the_totals_match_the_file(self):
        self.assertIsNone(self.upload(self.statement)['check'])      # tablolar henüz kurulmadı
        check = self.upload(self.products)['check']
        self.assertTrue(check['matches'])
        self.assertIn('1.800,50 TL satış ve 500,50 TL iade', check['text'])
        self.assertEqual(self.status()['check'], check)

    def test_a_difference_is_shown_and_logged_but_does_not_stop_the_seller(self):
        def lossy(folder, target):
            percent, unlisted, totals = build_tables(folder, target)
            return percent, unlisted, {**totals, 'sales': totals['sales'] - 12.5}

        self.upload(self.products)
        with (patch('src.trendyol_store.execute', lambda job, *args: lossy(*args) if job is build_tables else job(*args)),
              self.assertLogs('src.trendyol_store', 'ERROR')):
            status = self.upload(self.statement)
        self.assertEqual((status['status'], status['check']['matches']), ('ready', False))
        self.assertEqual([item['code'] for item in status['warnings']], ['totals_differ'])
        self.assertIn('satışlarda 12,50 TL', status['warnings'][0]['text'])

    def test_unknown_rows_warn_at_upload_and_in_the_money_answer_of_that_period_only(self):
        rows = [*STATEMENT_ROWS, row(datetime(2026, 1, 25), 'Yeni Bedel 123456', debit=40),
                row(datetime(2026, 1, 26), 'Yeni Bedel 123456', credit=10),
                row(datetime(2026, 2, 21), 'Sıfır Düzeltme')]
        self.upload(self.products)
        with self.assertLogs('src.trendyol_store', 'WARNING') as logs:
            status = self.upload(workbook(self.folder, 'z', STATEMENT_HEADER, rows))
        self.assertEqual(logs.output[0], 'WARNING:src.trendyol_store:Unknown statement row type: Yeni Bedel #, rows=2, '
                                         'amount=50.00')
        self.assertEqual(len(logs.output), 2)
        self.assertTrue(status['check']['matches'])
        warning = {item['code']: item['text'] for item in status['warnings']}['unknown_rows']
        self.assertIn('2 satır var, toplam 50', warning)
        self.assertIn('Yeni Bedel', warning)
        january = self.ask(metric='payout', period={'type': 'month', 'month': 1})['text']
        self.assertIn('tanımadığımız 2 satır var, toplam 50,00 TL; bu rakam kesin olmayabilir', january)
        self.assertNotIn('Sıfır', warning)
        commission = self.ask(metric='commission', period={'type': 'month', 'month': 1})['text']
        self.assertNotIn('Toplam kesin', commission)
        self.assertIn('Ürünlere dağılımı tahmini', commission)
        february = self.ask(metric='payout', period={'type': 'month', 'month': 2})['text']
        self.assertNotIn('tanımadığımız', february)
        sales = self.ask(metric='sales', period={'type': 'month', 'month': 1})
        self.assertNotIn('tanımadığımız', sales['text'])
        self.assertIn('tanımadığımız 2 satır', sales['details'])
        self.assertIn('sipariş tarihine göre', sales['details'])

    def test_a_log_label_is_one_short_line_without_long_numbers(self):
        self.assertEqual(_log_label('Bedel\n12345 ' + 'x' * 90), ('Bedel # ' + 'x' * 90)[:60])

    def test_sellers_never_see_each_other(self):
        self.upload(self.statement)
        other = self.session()
        self.assertEqual(self.status(other)['status'], 'empty')
        self.upload(self.products, other)
        self.assertEqual([item['kind'] for item in self.status()['files']], ['statement'])
        self.assertEqual(self.client.get('/v1/trendyol').status_code, 401)
        self.assertEqual(self.client.post('/v1/trendyol/files', content=b'x').status_code, 401)

    def test_delete_logout_and_expiry_remove_the_data(self):
        self.upload(self.statement)
        self.assertEqual(self.client.delete('/v1/trendyol', headers=self.headers).status_code, 204)
        self.assertEqual((self.status()['status'], self.stored()), ('empty', []))
        self.assertEqual(self.client.delete('/v1/trendyol', headers=self.headers).status_code, 204)
        self.upload(self.statement)
        self.client.delete('/v1/session', headers=self.headers)
        self.assertEqual(self.stored(), [])
        self.headers = self.session()
        self.upload(self.statement)
        self.now = datetime(2026, 3, 3, tzinfo=timezone.utc)
        self.app.state.datasets.cleanup()
        self.assertEqual(self.stored(), [])

    def test_a_forged_context_is_refused_and_leftovers_are_removed_at_start(self):
        store = self.app.state.datasets.trendyol
        with self.assertRaises(PermissionError):
            store.status(SessionContext('0' * 32, 'x', object()))
        left = self.root / 'trendyol' / '.work-abc'
        left.mkdir(parents=True)
        (left / 'upload.xlsx').write_bytes(b'x')
        store.discard_unfinished()
        self.assertFalse(left.exists())


if __name__ == '__main__':
    unittest.main()
