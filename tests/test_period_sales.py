"""Tek dönem satış sorusunun terminal ve hesap akışını sınar."""
from contextlib import redirect_stdout
from datetime import date
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from openpyxl import Workbook

from src.cli import main
from src.importing import ImportConfig
from src.intent_ollama import CURRENT_SALES_QUANTITY, CURRENT_SALES_TOTAL, PREVIOUS_SALES_TOTAL
from src.period_sales import period_sales_answer


PERIOD = {'start': '2026-11-01', 'end': '2026-11-28'}


class PeriodSalesTests(unittest.TestCase):
    def test_cli_uses_reviewed_sales_and_date_columns_and_includes_reference_day(self):
        model_response = {'done': True, 'done_reason': 'stop',
                          'message': {'content': json.dumps({'decision': CURRENT_SALES_TOTAL})}}
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source, config, output = root / 'sales.xlsx', root / 'mapping.json', root / 'answer.json'
            workbook = Workbook()
            for row in (
                ('Sipariş Tarihi', 'Satış Tutarı'),
                (date(2026, 10, 31), 500),
                (date(2026, 11, 1), 1200),
                (date(2026, 11, 28), 800),
                (date(2026, 11, 29), 700),
            ):
                workbook.active.append(row)
            workbook.save(source)
            ImportConfig(mapping={'date': 'Sipariş Tarihi', 'sales': 'Satış Tutarı'},
                         mapping_reviewed=True, currency='TRY').save(config)
            with patch('src.intent_ollama._send', return_value=model_response) as model, \
                    patch('builtins.input', side_effect=['Evet', '']), redirect_stdout(StringIO()) as stdout:
                code = main(['ask-ai', str(source), '--config', str(config), '--reference-date', '2026-11-28',
                             '--provider', 'ollama', '--question', 'Bu ay ne kadar satış yaptım?', '--interactive',
                             '--output', str(output)])
            answer = json.loads(output.read_text(encoding='utf-8'))
        self.assertEqual(code, 0)
        model.assert_called_once()
        self.assertEqual(answer['period'], PERIOD)
        self.assertEqual(answer['daily_sales'], [{'date': '2026-11-01', 'currency': 'TRY', 'amount': 1200.0},
                                                {'date': '2026-11-28', 'currency': 'TRY', 'amount': 800.0}])
        self.assertIn('2.000 TL', stdout.getvalue())
        self.assertIn('Dayanak: sales.xlsx dosyasındaki “Satış Tutarı”', stdout.getvalue())
        self.assertIn('Yorum: Bu toplam, dosyada satış kaydı olan 2 farklı güne dayanıyor.', stdout.getvalue())
        self.assertIn('En yüksek günlük tutar 2026-11-01 tarihinde 1.200 TL.', stdout.getvalue())
        self.assertIn('Satış tutarı', stdout.getvalue())
        self.assertNotIn('Günlük tablonun tamamını göstereyim mi?', answer['text'])

    def test_previous_month_sales_is_a_new_question_after_current_month_quantity(self):
        decisions = (CURRENT_SALES_QUANTITY, PREVIOUS_SALES_TOTAL)
        responses = [
            {'done': True, 'done_reason': 'stop', 'message': {'content': json.dumps({'decision': decision})}}
            for decision in decisions
        ]
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source, config, output = root / 'sales.csv', root / 'mapping.json', root / 'answer.json'
            source.write_text('date,sales,quantity\n2024-01-31,900,4\n2024-02-01,100,2\n2024-02-29,250,5\n'
                              '2024-03-01,400,7\n', encoding='utf-8')
            ImportConfig(mapping={'date': 'date', 'sales': 'sales', 'quantity': 'quantity'},
                         mapping_reviewed=True, currency='TRY').save(config)
            with (
                patch('src.intent_ollama._send', side_effect=responses) as model,
                patch('builtins.input', side_effect=['Geçen ay ne kadar sattım?', 'günlük', '']),
                redirect_stdout(StringIO()) as stdout,
            ):
                code = main(['ask-ai', str(source), '--config', str(config), '--reference-date', '2024-03-04',
                             '--provider', 'ollama', '--question', 'Bu ay kaç ürün sattım?', '--interactive',
                             '--output', str(output)])
            answer = json.loads(output.read_text(encoding='utf-8'))
        self.assertEqual(code, 0)
        self.assertEqual(model.call_count, 2)
        self.assertIn('7 adet ürün sattın.', stdout.getvalue())
        self.assertIn('2024-02-01 – 2024-02-29 arasında dosyadaki toplam satışın 350 TL.', stdout.getvalue())
        self.assertEqual(answer['period'], {'start': '2024-02-01', 'end': '2024-02-29'})
        self.assertEqual(answer['daily_sales'], [{'date': '2024-02-01', 'currency': 'TRY', 'amount': 100.0},
                                                {'date': '2024-02-29', 'currency': 'TRY', 'amount': 250.0}])

    def test_many_dates_show_summary_and_offer_complete_table(self):
        from src.intent_ollama import answer_natural_language

        config = ImportConfig(mapping={'date': 'date', 'sales': 'sales'}, mapping_reviewed=True, currency='TRY')
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'sales.csv'
            path.write_text('date,sales\n2026-11-01,100\n2026-11-03,200\n2026-11-04,300\n2026-11-05,400\n',
                            encoding='utf-8')
            initial = period_sales_answer(path, config, PERIOD)
            detail = answer_natural_language(path, config, 'günlük', date(2026, 11, 28), previous=initial)
        self.assertIn('Kayıtlı gün ortalaması', initial['text'])
        self.assertIn('250 TL', initial['text'])
        self.assertIn('Günlük tablonun tamamını göstereyim mi?', initial['text'])
        self.assertEqual(detail['period'], PERIOD)
        self.assertEqual(len(detail['daily_sales']), 4)

    def test_signed_sales_and_cancellation_rule_keep_currency_totals_separate(self):
        config = ImportConfig(mapping={'date': 'date', 'sales': 'sales', 'currency': 'currency'},
                              mapping_reviewed=True, allow_returns=True)
        rule = {'event': 'cancellation', 'method': 'status', 'column': 'status', 'values': ['İptal Edildi']}
        with TemporaryDirectory() as directory:
            source = Path(directory) / 'sales.csv'
            source.write_text('date,sales,currency,status\n2026-11-01,1200,TRY,Satış\n2026-11-02,-200,TRY,İade\n'
                              '2026-11-02,50,EUR,Satış\n2026-11-02,999,TRY,İptal Edildi\n', encoding='utf-8')
            answer = period_sales_answer(source, config, PERIOD, returns_rule=rule)
        self.assertEqual(answer['sales_totals'], [{'currency': 'EUR', 'amount': 50.0},
                                                {'currency': 'TRY', 'amount': 1000.0}])
        self.assertEqual(answer['cancelled_records'], 1)
        self.assertIn('Eksi satış tutarları', answer['text'])

    def test_repeated_order_totals_need_consistent_values_and_cancellation_status(self):
        config = ImportConfig(mapping={'date': 'date', 'sales': 'sales', 'order_id': 'order'},
                              mapping_reviewed=True)
        rule = {'event': 'cancellation', 'method': 'status', 'column': 'status', 'values': ['İptal']}
        with TemporaryDirectory() as directory:
            source = Path(directory) / 'sales.csv'
            cases = (
                ('2026-11-01,1,1200,Satış\n2026-11-01,1,1200,Satış\n2026-11-02,2,800,Satış\n', 'ok', 2000, ''),
                ('2026-11-01,1,1200,Satış\n2026-11-01,1,800,Satış\n', 'unavailable', None, 'değerleri farklı'),
                ('2026-11-01,1,1200,Satış\n2026-11-01,1,1200,İptal\n', 'unavailable', None, 'kalemler birlikte'),
                ('2026-11-01,1,1200,İptal\n', 'ok', 0, 'iptal kaydı'),
                ('2026-10-31,1,1200,Satış\n', 'unavailable', None, 'satış kaydı yok'),
            )
            for rows, status, amount, message in cases:
                with self.subTest(status=status, message=message):
                    source.write_text('date,order,sales,status\n' + rows, encoding='utf-8')
                    answer = period_sales_answer(source, config, PERIOD, sales_total_per_order=True, returns_rule=rule)
                    self.assertEqual(answer['status'], status)
                    self.assertEqual(answer['sales_totals'], [] if amount is None else [{'currency': None, 'amount': amount}])
                    self.assertIn(message, answer['text'])
