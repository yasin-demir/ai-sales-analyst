"""Ay başından bugüne kâr cevabının kapsam, hesap ve takip kontrolleri."""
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
from src.intent_ollama import CURRENT_PROFIT, answer_natural_language
from src.period_profit import period_profit_answer


PERIOD = {'start': '2026-11-01', 'end': '2026-11-28'}


class PeriodProfitTests(unittest.TestCase):
    def test_cli_reported_profit_and_product_followup_share_the_period(self):
        response = {'done': True, 'done_reason': 'stop',
                    'message': {'content': json.dumps({'decision': CURRENT_PROFIT})}}
        with TemporaryDirectory() as directory:
            source, config = Path(directory) / 'sales.csv', Path(directory) / 'mapping.json'
            source.write_text('date,sales,profit,sku\n2026-10-31,9000,9000,C\n'
                              '2026-11-01,10000,6000,A\n2026-11-10,1000,-500,A\n'
                              '2026-11-28,9000,-1500,B\n2026-11-29,3000,3000,B\n', encoding='utf-8')
            settings = ImportConfig(mapping={'date': 'date', 'sales': 'sales', 'profit': 'profit', 'product_id': 'sku'},
                                    mapping_reviewed=True, currency='TRY')
            settings.save(config)
            with patch('src.intent_ollama._send', return_value=response) as model, \
                    patch('builtins.input', side_effect=['Peki hangi ürünlerde zarar ettim?', '']), \
                    redirect_stdout(StringIO()) as stdout:
                code = main(['ask-ai', str(source), '--config', str(config), '--reference-date', '2026-11-28',
                             '--provider', 'ollama', '--interactive', '--question', 'Bu ay bana ne kadar kaldı?'])
            model.assert_called_once()
            text = stdout.getvalue()
            initial = period_profit_answer(source, settings, PERIOD)
            for confirmation in ('Evet', 'Göster', 'eved', 'evt', 'evett', 'eevt', 'göstre', 'zararlr'):
                with self.subTest(confirmation=confirmation):
                    detail = answer_natural_language(source, settings, confirmation, date(2026, 12, 1),
                                                     previous=initial)
                    self.assertEqual(detail['period'], PERIOD)
                    self.assertIn('1 ürün dönem toplamında zarar etti', detail['text'])
        self.assertEqual(code, 0)
        self.assertIn('Dosyadaki kârın 4.000 TL', text)
        self.assertIn('hangi giderlerin dahil olduğunu belirtmiyor', text)
        self.assertIn('Her 100 TL satıştan 20 TL', text)
        self.assertIn('1 ürün dönem toplamında zarar etti', text)
        self.assertRegex(text, r'B +-1.500 TL +1.500 TL')
        self.assertRegex(text, r'A +5.500 TL +500 TL')

    def test_allocated_expenses_and_reported_profit_are_distinct_bases(self):
        examples = Path(__file__).resolve().parents[1] / 'examples'
        config = ImportConfig.load(examples / 'pilot_profitability_mapping.json')
        answer = period_profit_answer(examples / 'pilot_profitability.csv', config,
                                      {'start': '2026-02-01', 'end': '2026-02-28'})
        self.assertEqual(answer['basis'], 'calculated_expenses')
        self.assertEqual(answer['profit_totals'], [{'currency': 'TRY', 'sales': 48000, 'profit': 9240,
            'expenses': {'product_cost': 27840, 'commission': 5400, 'shipping_cost': 5520}}])
        self.assertIn('Hesap bu üç gideri kapsıyor.', answer['text'])
        self.assertIn('zarar yazan satış satırı bulunmadı', answer['followup_details']['text'])

    def test_line_expenses_work_without_product_columns_and_missing_cost_is_not_zero(self):
        names = ('product_cost', 'commission', 'shipping_cost')
        config = ImportConfig(mapping={name: name for name in ('date', 'sales', 'profit', *names)},
                              mapping_reviewed=True, currency='TRY', contribution=dict.fromkeys(names, 'line'))
        with TemporaryDirectory() as directory:
            source = Path(directory) / 'sales.csv'
            header = 'date,sales,profit,product_cost,commission,shipping_cost\n'
            source.write_text(header + '2026-11-01,100,45,80,15,10\n', encoding='utf-8')
            reported = period_profit_answer(source, config, PERIOD)
            calculated = period_profit_answer(source, config, PERIOD, expenses_only=True)
            source.write_text(header + '2026-11-01,100,,80,15,5\n', encoding='utf-8')
            break_even = period_profit_answer(source, config, PERIOD)
            source.write_text(header + '2026-11-01,100,,80,,5\n', encoding='utf-8')
            missing = period_profit_answer(source, config, PERIOD, expenses_only=True)
        self.assertEqual(reported['profit_totals'][0]['profit'], 45)
        self.assertIn('açığın 5 TL', calculated['text'])
        self.assertNotIn('next_analysis', calculated)
        self.assertEqual(break_even['basis'], 'calculated_expenses')
        self.assertIn('başa baş', break_even['text'])
        self.assertEqual(missing['status'], 'unavailable')
        self.assertIn('Komisyon', missing['text'])
