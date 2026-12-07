"""Ay başından bugüne sipariş sorusunu dosyadan terminal cevabına kadar sınar."""
import contextlib
from datetime import date
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from src.cli import main
from src.importing import ImportConfig
from src.intent_ollama import CURRENT_ORDER_AVERAGE, CURRENT_ORDER_COUNT, answer_natural_language
from src.order_counts import order_count_answer


class OrderCountTests(unittest.TestCase):
    def test_cli_counts_three_source_formats_and_refuses_product_rows_without_ids(self):
        cases = (
            ('ids', {'order_id': 'order'}, (),
             'date,order,quantity\n2026-10-31,90,1\n2026-11-01,001,2\n2026-11-01,001,1\n'
             '2026-11-01,002,1\n2026-11-02,003,2\n2026-11-03,004,1\n', 'unique_order_ids'),
            ('orders', {}, ('--one-row-per-order',),
             'date,quantity\n2026-10-31,1\n2026-11-01,3\n2026-11-01,1\n'
             '2026-11-02,2\n2026-11-03,1\n', 'order_rows'),
            ('daily', {}, ('--order-count-column', 'Orders'),
             'date,Orders\n2026-10-31,1\n2026-11-01,2\n2026-11-02,1\n2026-11-03,1\n', 'daily_totals'),
            ('unknown', {}, (),
             'date,product,quantity\n2026-11-01,A,2\n2026-11-01,B,1\n', None),
        )
        model_response = {'done': True, 'done_reason': 'stop',
                          'message': {'content': json.dumps({'decision': CURRENT_ORDER_COUNT})}}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name, mapping, options, csv, method in cases:
                with self.subTest(name=name):
                    source, config, output = (root / 'sales.csv', root / 'mapping.json', root / 'answer.json')
                    source.write_text(csv, encoding='utf-8')
                    ImportConfig(mapping={'date': 'date', **mapping}, mapping_reviewed=True).save(config)
                    command = ['ask-ai', str(source), '--config', str(config), '--reference-date', '2026-11-02',
                               '--provider', 'ollama', '--question', 'Bu ay kaç sipariş aldım?',
                               '--output', str(output), *options]
                    with patch('src.intent_ollama._send', return_value=model_response), contextlib.redirect_stdout(io.StringIO()):
                        code = main(command)
                    answer = json.loads(output.read_text(encoding='utf-8'))
                    self.assertEqual(answer['period'], {'start': '2026-11-01', 'end': '2026-11-02'})
                    if method is None:
                        self.assertEqual(code, 2)
                        self.assertIsNone(answer['order_count'])
                        self.assertIn('sipariş sayısını belirleyemiyorum', answer['text'])
                    else:
                        self.assertEqual(code, 0)
                        self.assertEqual(answer['order_count'], 3)
                        self.assertEqual(answer['method'], method)

    def test_incomplete_or_overlapping_data_does_not_produce_a_count(self):
        config = ImportConfig(mapping={'date': 'date', 'order_id': 'order'}, mapping_reviewed=True)
        period = {'start': '2026-11-01', 'end': '2026-11-02'}
        cases = (
            ('date,order\n2026-11-01,\n', {}, 'kimliği boş'),
            ('date,order\n2026-10-31,001\n', {}, 'aralığı için dosyada kayıt yok'),
            ('date,order\ninvalid,001\n', {}, 'tarihi okunamadı'),
            ('date,Orders\n2026-11-01,1\n2026-11-01,2\n', {'count_column': 'Orders'}, 'birden fazla satır'),
            ('date,Orders\n2026-11-01,1.5\n', {'count_column': 'Orders'}, 'pozitif bir tam sayı'),
        )
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'sales.csv'
            for csv, options, message in cases:
                with self.subTest(message=message):
                    source.write_text(csv, encoding='utf-8')
                    answer = order_count_answer(source, config, period, **options)
                    self.assertEqual(answer['status'], 'unavailable')
                    self.assertIsNone(answer['order_count'])
                    self.assertIn(message, answer['text'])

    def test_order_count_accepts_excel_dates_and_explicit_zero(self):
        from openpyxl import Workbook

        config = ImportConfig(mapping={'date': 'Date'}, mapping_reviewed=True)
        period = {'start': '2026-11-01', 'end': '2026-11-02'}
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'daily.xlsx'
            workbook = Workbook()
            workbook.active.append(['Date', 'Orders'])
            workbook.active.append([date(2026, 11, 1), 0])
            workbook.save(source)
            answer = order_count_answer(source, config, period, count_column='Orders')
        self.assertEqual(answer['status'], 'ok')
        self.assertEqual(answer['order_count'], 0)

    def test_order_average_reuses_the_same_counted_rows(self):
        day = date(2026, 11, 2)
        period = {'start': '2026-11-01', 'end': '2026-11-02'}
        config = ImportConfig(mapping={'date': 'date', 'order_id': 'order', 'sales': 'sales', 'currency': 'currency'},
                              mapping_reviewed=True)
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'sales.csv'
            source.write_text('date,order,sales,currency\n2026-11-01,001,1000,TRY\n2026-11-01,001,1000,TRY\n'
                              '2026-11-01,002,500,TRY\n2026-11-02,003,1500,TRY\n'
                              '2026-11-03,004,5000,EUR\n', encoding='utf-8')
            counted = order_count_answer(source, config, period, sales_total_per_order=True)
            followup = answer_natural_language(source, config, 'ortalama', day, previous=counted)
            response = {'done': True, 'done_reason': 'stop',
                        'message': {'content': json.dumps({'decision': CURRENT_ORDER_AVERAGE})}}
            answer = answer_natural_language(source, config, 'Bu ay sipariş başına ortalama kaç lira sattım?', day,
                                             sales_total_per_order=True, transport=lambda _: response)
            source.write_text('date,order,sales,currency\n2026-11-01,001,500,TRY\n2026-11-02,002,200,EUR\n',
                              encoding='utf-8')
            mixed = order_count_answer(source, config, period)
        self.assertIn('En çok sipariş 2026-11-01', counted['text'])
        self.assertIn('Sipariş başına ortalama satış tutarına bakalım mı?', counted['text'])
        self.assertIn('1.000 TL', followup['text'])
        self.assertEqual(answer['order_average']['amount'], 1000)
        self.assertNotIn('order_average', mixed)
