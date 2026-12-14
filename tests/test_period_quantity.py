"""Satış adedinin aynı kayıtlarla özetlenmesini ve takip edilmesini doğrular."""
from contextlib import redirect_stdout
from datetime import date
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from src.cli import main
from src.importing import ImportConfig
from src.intent_ollama import CURRENT_SALES_QUANTITY, PREVIOUS_SALES_QUANTITY, answer_natural_language
from src.period_quantity import period_quantity_answer


PERIOD = {'start': '2026-11-01', 'end': '2026-11-29'}
BASE = {'date': 'Date', 'quantity': 'Units'}


class PeriodQuantityTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'sales.csv'

    def config(self, **mapping):
        return ImportConfig(mapping={**BASE, **mapping}, mapping_reviewed=True, allow_returns=True)

    def test_cli_offers_both_tables_and_follows_without_model_or_new_date(self):
        self.path.write_text(
            'Date,Units,Name\n2026-10-31,9,Urun A\n2026-11-29,3,Urun B\n'
            '2026-11-01,2,Urun A\n2026-11-01,4,Urun A\n2026-11-01,1,Urun B\n'
            '2026-11-30,9,Urun B\n', encoding='utf-8')
        mapping = self.path.with_name('mapping.json')
        self.config(product='Name').save(mapping)
        response = {'done': True, 'done_reason': 'stop',
                    'message': {'content': json.dumps({'decision': CURRENT_SALES_QUANTITY})}}
        output = self.path.with_name('answer.json')
        with (
            patch('src.intent_ollama._send', return_value=response) as model,
            patch('builtins.input', side_effect=['yardım', 'günlük', 'Hangi gün ne sattım?',
                                                'Hangi ürünlerden kaçar tane?', '']),
            redirect_stdout(StringIO()) as stdout,
        ):
            code = main(['ask-ai', str(self.path), '--config', str(mapping), '--reference-date', PERIOD['end'],
                         '--provider', 'ollama', '--question', 'Bu ay kaç ürün sattım?', '--interactive',
                         '--output', str(output)])
        self.assertEqual(code, 0)
        model.assert_called_once()
        answer = json.loads(output.read_text(encoding='utf-8'))
        self.assertEqual(answer['period'], PERIOD)
        self.assertEqual(answer['sales_quantity'], 10)
        self.assertEqual([row['gross_quantity'] for row in answer['sales_units_by_day']], [7, 3])
        self.assertEqual(
            [(row['date'], row['label'], row['gross_quantity']) for row in answer['sales_units_by_day_and_product']],
            [('2026-11-01', 'Urun A', 6), ('2026-11-01', 'Urun B', 1), ('2026-11-29', 'Urun B', 3)],
        )
        self.assertTrue(answer['followed_suggestion'])
        self.assertIn('ürünlere göre satış adedi', answer['text'])
        self.assertIn('Bu ay hangi üründen kaç adet sattığını görmek için “ürünler”', stdout.getvalue())
        self.assertIn('Bu cevapta kullanılabilen takip: günlük, ürünler', stdout.getvalue())
        self.assertNotIn('previous_month_comparison', answer)
        self.assertEqual(stdout.getvalue().count('günlere göre satış adedi'), 2)
        self.assertRegex(stdout.getvalue(), r'01\.11\.2026\s+Urun A\s+6\b')
        self.assertRegex(stdout.getvalue(), r'01\.11\.2026\s+Urun B\s+1\b')
        self.assertRegex(stdout.getvalue(), r'29\.11\.2026\s+Urun B\s+3\b')
        self.assertIn('Gün toplamları', stdout.getvalue())

    def test_cancelled_rows_and_returns_are_attributed_to_original_sale_date(self):
        self.path.write_text(
            'Date,Units,Order,SKU,Name,Status\n2026-10-30,7,old,A,Gömlek,sale\n'
            '2026-11-01,8,o1,A,Gömlek,sale\n2026-11-02,5,o2,B,Çorap,sale\n'
            '2026-11-03,9,o3,B,Çorap,cancelled\n2026-11-05,-2,o1,A,Gömlek,return\n'
            '2026-11-06,-3,old,A,Gömlek,return\n2026-11-30,-4,o1,A,Gömlek,return\n', encoding='utf-8')
        config = self.config(order_id='Order', product_id='SKU', product='Name')
        rule = {'event': 'cancellation', 'method': 'status', 'column': 'Status', 'values': ['cancelled']}
        answer = period_quantity_answer(self.path, config, PERIOD, returns_rule=rule)
        self.assertEqual((answer['gross_quantity'], answer['returned_quantity'], answer['net_quantity']), (13, 2, 11))
        self.assertEqual(answer['cancelled_records'], 1)
        self.assertIn('Bunların 2 adedi iade edildi, geriye 11 adet kaldı.', answer['text'])
        self.assertEqual([row['returned_quantity'] for row in answer['sales_units_by_day']], [2, 0])
        daily = answer_natural_language(self.path, config, 'günlük', date(2026, 12, 7), previous=answer)
        self.assertRegex(daily['text'], r'01\.11\.2026\s+Gömlek \(A\)\s+8\s+2\s+6\b')
        product = answer_natural_language(self.path, config, 'ürünler', date(2026, 12, 7), previous=answer)
        self.assertEqual(product['period'], PERIOD)
        self.assertIn('Gömlek (A)', product['text'])

    def test_unmatched_returns_are_not_subtracted_and_unavailable_products_are_not_offered(self):
        self.path.write_text('Date,Units\n2026-11-01,5\n2026-11-02,-2\n', encoding='utf-8')
        answer = period_quantity_answer(self.path, self.config(), PERIOD)
        self.assertEqual(answer['sales_quantity'], 5)
        self.assertIsNone(answer['net_quantity'])
        self.assertIn('gösterilen adet brüt satıştır', answer['text'].lower())
        self.assertIn('“günlük”', answer['text'])
        self.assertNotIn('“ürünler”', answer['text'])
        daily = answer_natural_language(self.path, self.config(), 'günlük', date(2026, 11, 29), previous=answer)
        self.assertIn('ürün kodu veya ürün adı eşlenmiş olmalı', daily['text'])

    def test_month_summary_compares_the_same_dates_and_interprets_product_share(self):
        self.path.write_text(
            'Date,Units,Order,Name,Status\n2026-10-01,1100,o1,Gömlek,sale\n'
            '2026-10-30,500,o2,Gömlek,sale\n2026-11-01,344,o3,Siyah tişört,sale\n'
            '2026-11-04,275,o4,Gömlek,sale\n2026-11-07,250,o5,Çorap,sale\n'
            '2026-11-18,211,o6,Kazak,sale\n2026-11-20,32,o3,Siyah tişört,return\n'
            '2026-11-29,200,o7,Mont,sale\n', encoding='utf-8')
        config = self.config(order_id='Order', product='Name')
        rule = {'method': 'status', 'column': 'Status', 'values': ['return']}
        answer = period_quantity_answer(self.path, config, PERIOD, returns_rule=rule)
        self.assertEqual(answer['net_quantity'], 1248)
        comparison = answer['previous_month_comparison']
        self.assertEqual(comparison['previous_period'], {'start': '2026-10-01', 'end': '2026-10-29'})
        self.assertEqual(comparison['basis'], 'net')
        self.assertEqual((comparison['previous_quantity'], comparison['change_quantity']), (1100, 148))
        self.assertEqual(answer['leading_product'], {'label': 'Siyah tişört', 'quantity': 312, 'share_percent': 25})
        self.assertIn('1.280 adet ürün sattın. Bunların 32 adedi iade edildi, geriye 1.248 adet kaldı.', answer['text'])
        self.assertIn('148 adet daha fazla sattın (%13,5 artış)', answer['text'])
        self.assertIn('satış adedinin dörtte birini', answer['text'])

    def test_shorter_previous_month_limits_only_the_comparison(self):
        self.path.write_text('Date,Units\n2026-02-01,100\n2026-03-01,110\n2026-03-31,70\n', encoding='utf-8')
        period = {'start': '2026-03-01', 'end': '2026-03-31'}
        answer = period_quantity_answer(self.path, self.config(), period)
        comparison = answer['previous_month_comparison']
        self.assertEqual(answer['sales_quantity'], 180)
        self.assertEqual(comparison['current_period'], {'start': '2026-03-01', 'end': '2026-03-28'})
        self.assertEqual(comparison['previous_period']['end'], '2026-02-28')
        self.assertEqual(comparison['current_quantity'], 110)
        self.assertIn('1–28 Mart döneminde brüt 110 adet', answer['text'])

    def test_previous_month_compares_two_full_months_and_keeps_product_details_in_scope(self):
        self.path.write_text(
            'Date,Units,Name\n2024-01-01,100,A\n2024-01-31,60,B\n2024-02-01,100,A\n'
            '2024-02-29,100,B\n2024-03-01,900,C\n', encoding='utf-8')
        config = self.config(product='Name')
        model_response = {'done': True, 'done_reason': 'stop',
                          'message': {'content': json.dumps({'decision': PREVIOUS_SALES_QUANTITY})}}

        answer = answer_natural_language(self.path, config, 'Geçen ay ne kadar ürün sattım?', date(2024, 3, 5),
                                         transport=lambda _: model_response)
        comparison = answer['previous_month_comparison']
        self.assertEqual(answer['period'], {'start': '2024-02-01', 'end': '2024-02-29'})
        self.assertEqual(answer['sales_quantity'], 200)
        self.assertEqual(comparison['previous_period'], {'start': '2024-01-01', 'end': '2024-01-31'})
        self.assertEqual(comparison['previous_quantity'], 160)
        self.assertEqual(comparison['change_percent'], 25)
        self.assertIn('40 adet daha fazla sattın (%25 artış)', answer['text'])
        self.assertIn('Satış adedi iki ürüne eşit dağıldı.', answer['text'])
        self.assertIn('Geçen ay hangi üründen kaç adet sattığını', answer['text'])

        detail = answer_natural_language(self.path, config, 'ürünler', date(2024, 4, 5), previous=answer)
        self.assertEqual(detail['period'], answer['period'])
        self.assertEqual([row['label'] for row in detail['sales_units_by_product']], ['A', 'B'])

    def test_previous_month_explains_when_the_comparison_month_has_no_records(self):
        self.path.write_text('Date,Units,Name\n2026-01-05,100,SKU-A\n2026-01-05,100,SKU-B\n'
                             '2026-02-05,240,SKU-A\n', encoding='utf-8')
        period = {'start': '2026-01-01', 'end': '2026-01-31'}
        answer = period_quantity_answer(self.path, self.config(product='Name'), period, completed_month=True)
        self.assertEqual(answer['sales_quantity'], 200)
        self.assertIn('SKU-A ve SKU-B için ürün başına 100 adet.', answer['text'])
        self.assertIn('Dosyada Aralık 2025 için satış kaydı görünmüyor.', answer['text'])
        self.assertNotIn('previous_month_comparison', answer)

    def test_comparison_skips_mixed_return_bases_and_tied_products(self):
        self.path.write_text(
            'Date,Units,Order,Name\n2026-10-01,10,o1,A\n2026-11-01,7,o2,A\n'
            '2026-11-05,-2,o2,A\n2026-11-29,5,o3,B\n', encoding='utf-8')
        answer = period_quantity_answer(self.path, self.config(order_id='Order', product='Name'), PERIOD)
        self.assertEqual(answer['net_quantity'], 10)
        self.assertNotIn('previous_month_comparison', answer)
        self.assertNotIn('leading_product', answer)

    def test_missing_quantity_cannot_be_replaced_by_row_count(self):
        self.path.write_text('Date\n2026-11-01\n', encoding='utf-8')
        answer = period_quantity_answer(self.path, ImportConfig(mapping={'date': 'Date'}, mapping_reviewed=True), PERIOD)
        self.assertEqual(answer['status'], 'unavailable')
        self.assertIsNone(answer['sales_quantity'])

    def test_positive_return_marker_and_blank_status(self):
        self.path.write_text(
            'Date,Units,Order,SKU,Status\n2026-11-01,5,1,A,Satış\n2026-11-02,2,1,A,İade\n',
            encoding='utf-8',
        )
        config = self.config(order_id='Order', product_id='SKU')
        rule = {'method': 'status', 'column': 'Status', 'values': ['İade']}
        answer = period_quantity_answer(self.path, config, PERIOD, returns_rule=rule)
        self.assertEqual((answer['gross_quantity'], answer['returned_quantity'], answer['net_quantity']), (5, 2, 3))
        with self.path.open('a', encoding='utf-8') as source:
            source.write('2026-11-03,10,2,A,\n')
        answer = period_quantity_answer(self.path, config, PERIOD, returns_rule=rule)
        self.assertEqual(answer['status'], 'partial')
        self.assertEqual(answer['sales_quantity'], 5)
        self.assertIsNone(answer['net_quantity'])
