"""P2-8: sipariş biçimi dosya ayarında (ImportConfig.orders) ve yeni beyin bunu okur.

Üç sentetik dosya, elle hesaplanan Kasım 2026 değerleri:
- Sipariş toplamı tekrar eden dosya: A siparişi 2 kalem, toplam 300 (iki satırda 300); B siparişi 1 kalem, 100.
  Satırlar toplanırsa 700, doğrusu 400.
- Sipariş numarası olmayan dosya: her satır bir sipariş, Kasım'da 3 satır → 3 sipariş.
- Günlük özet: Kasım'da iki gün, 4 + 6 sipariş → 10.
"""
from contextlib import redirect_stdout
from datetime import date
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from src.cli import main as cli_main
from src.datasets import _settings
from src.importing import ImportConfig, order_options
from src.sales_tools import answer_with_tools

TODAY = date(2026, 12, 8)
NOVEMBER = {'type': 'month', 'month': 11}


def model_reply(**arguments):
    return {'choices': [{'finish_reason': 'tool_calls', 'message': {'content': '', 'tool_calls': [
        {'id': 'c1', 'type': 'function', 'function': {'name': 'query', 'arguments': json.dumps(arguments)}}]}}]}


class _Files(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)

    def write(self, name, text):
        path = self.folder / name
        path.write_text(text, encoding='utf-8')
        return path

    def totals_file(self, orders=None):
        path = self.write('totals.csv', 'date,order,product,region,sales\n'
                                        '2026-11-03,A,Lamba,Ankara,300\n2026-11-03,A,Kalem,Ankara,300\n'
                                        '2026-11-10,B,Masa,İzmir,100\n')
        config = ImportConfig(mapping={'date': 'date', 'order_id': 'order', 'product': 'product',
                                       'region': 'region', 'sales': 'sales'},
                              mapping_reviewed=True, currency='TRY', orders=orders)
        return path, config

    def ask(self, path, config, **arguments):
        return answer_with_tools('soru', path, config, TODAY, transport=lambda payload: model_reply(**arguments))


class SettingTests(_Files):
    def test_missing_fields_are_filled_and_the_setting_round_trips(self):
        config = ImportConfig(mapping={'date': 'd', 'sales': 's', 'order_id': 'o'}, mapping_reviewed=True,
                              orders={'total_per_order': True})
        self.assertEqual(config.orders, {'count': 'order_id', 'column': None, 'total_per_order': True})
        config.save(self.folder / 'mapping.json')
        self.assertEqual(ImportConfig.load(self.folder / 'mapping.json').orders, config.orders)
        self.assertEqual(_settings(config).model_dump()['orders'], config.orders)  # API sözleşmesi

    def test_files_without_the_setting_are_saved_as_before(self):
        config = ImportConfig(mapping={'date': 'd', 'sales': 's'}, mapping_reviewed=True)
        self.assertNotIn('orders', config.payload())
        self.assertNotIn('orders', _settings(config).model_dump())
        self.assertEqual(order_options(config), {'one_row_per_order': False, 'count_column': None,
                                                 'sales_total_per_order': False})

    def test_inconsistent_settings_are_rejected(self):
        for orders in ({'count': 'column'}, {'count': 'rows', 'column': 'x'}, {'count': 'rows', 'total_per_order': True},
                       {'count': 'pieces'}, {'total_per_order': 'yes'}, {'unknown': 1}, ['rows']):
            with self.subTest(orders=orders), self.assertRaises(ValueError):
                ImportConfig(orders=orders)


class SingleTotalTests(_Files):
    def test_order_total_repeated_on_item_rows_is_counted_once(self):
        path, config = self.totals_file({'total_per_order': True})
        answer = self.ask(path, config, metric='sales', period=NOVEMBER)['results'][0]['answer']
        self.assertEqual(answer['sales_totals'][0]['amount'], 400.0)

    def test_without_the_setting_the_rows_are_summed_as_the_file_says(self):
        path, config = self.totals_file()
        answer = self.ask(path, config, metric='sales', period=NOVEMBER)['results'][0]['answer']
        self.assertEqual(answer['sales_totals'][0]['amount'], 700.0)

    def test_comparison_uses_the_setting_for_both_periods(self):
        path, config = self.totals_file({'total_per_order': True})
        result = self.ask(path, config, metric='sales', period=NOVEMBER, compare_to={'type': 'month', 'month': 10})
        self.assertEqual(result['results'][0]['answer']['sales_totals'][0]['amount'], 400.0)

    def test_one_row_per_order_counts_rows(self):
        path = self.write('rows.csv', 'date,sales\n2026-11-01,100\n2026-11-02,50\n2026-11-02,50\n2026-10-30,70\n')
        config = ImportConfig(mapping={'date': 'date', 'sales': 'sales'}, mapping_reviewed=True, currency='TRY',
                              orders={'count': 'rows'})
        answer = self.ask(path, config, metric='orders', period=NOVEMBER)['results'][0]['answer']
        self.assertEqual(answer['order_count'], 3)

    def test_daily_summary_column_is_summed(self):
        path = self.write('daily.csv', 'date,sales,orders\n2026-11-01,400,4\n2026-11-02,900,6\n2026-10-31,100,1\n')
        config = ImportConfig(mapping={'date': 'date', 'sales': 'sales'}, mapping_reviewed=True, currency='TRY',
                              orders={'count': 'column', 'column': 'orders'})
        answer = self.ask(path, config, metric='orders', period=NOVEMBER)['results'][0]['answer']
        self.assertEqual(answer['order_count'], 10)


class HonestLimitTests(_Files):
    def test_product_ranking_is_refused_when_the_amount_is_an_order_total(self):
        path, config = self.totals_file({'total_per_order': True})
        result = self.ask(path, config, metric='sales', period=NOVEMBER, group_by='product')
        answer = result['results'][0]['answer']
        self.assertEqual(answer['status'], 'unavailable')
        self.assertIn('her ürün satırında tekrar ediyor', answer['text'])
        self.assertIn('Geçen ay ne kadar sattım?', answer['text'])
        self.assertNotIn('300', result['text'])                  # şişmiş rakam gösterilmez

    def test_ratios_and_monthly_trend_are_refused_too(self):
        path, config = self.totals_file({'total_per_order': True})
        for arguments in ({'metric': 'avg_order_value', 'period': NOVEMBER},
                          {'metric': 'sales', 'period': {'type': 'unspecified'}, 'group_by': 'month'},
                          {'metric': 'sales', 'period': NOVEMBER, 'compare_to': {'type': 'month', 'month': 10},
                           'group_by': 'region'}):
            with self.subTest(arguments=arguments):
                answer = self.ask(path, config, **arguments)['results'][0]['answer']
                self.assertEqual(answer['status'], 'unavailable')

    def test_order_ranking_by_order_number_is_not_affected(self):
        path, config = self.totals_file({'total_per_order': True})
        answer = self.ask(path, config, metric='orders', period=NOVEMBER, group_by='region')['results'][0]['answer']
        self.assertEqual(answer['status'], 'ok')                 # sipariş numarası sayımı doğru kalır

    def test_order_ranking_is_refused_without_order_numbers(self):
        path = self.write('rows.csv', 'date,sales,region\n2026-11-01,100,Ankara\n2026-11-02,50,İzmir\n')
        config = ImportConfig(mapping={'date': 'date', 'sales': 'sales', 'region': 'region'}, mapping_reviewed=True,
                              currency='TRY', orders={'count': 'rows'})
        answer = self.ask(path, config, metric='orders', period=NOVEMBER, group_by='region')['results'][0]['answer']
        self.assertEqual(answer['status'], 'unavailable')
        self.assertIn('her satır bir sipariş', answer['text'])
        sales = self.ask(path, config, metric='sales', period=NOVEMBER, group_by='region')['results'][0]['answer']
        self.assertEqual(sales['status'], 'ok')                  # satış sıralaması etkilenmez


class CliTests(_Files):
    def run_cli(self, path, mapping, *extra, reply):
        stdout = StringIO()
        with patch('src.sales_tools.send', return_value=reply), redirect_stdout(stdout), \
                patch('sys.stderr', StringIO()):
            code = cli_main(['ask-ai', str(path), '--config', str(mapping), '--reference-date', '2026-12-08',
                             '--tools', '--question', 'Kasım satışım', *extra])
        return code, stdout.getvalue()

    def test_order_flags_now_work_with_tools(self):
        path, config = self.totals_file()
        mapping = self.folder / 'mapping.json'
        config.save(mapping)
        code, stdout = self.run_cli(path, mapping, '--sales-total-per-order',
                                    reply=model_reply(metric='sales', period=NOVEMBER))
        self.assertEqual(code, 0)
        self.assertIn('400', stdout)
        self.assertNotIn('orders', json.loads(mapping.read_text(encoding='utf-8')))  # bayrak ayar dosyasını değiştirmez

    def test_saved_setting_is_used_without_flags(self):
        path, config = self.totals_file({'total_per_order': True})
        mapping = self.folder / 'mapping.json'
        config.save(mapping)
        code, stdout = self.run_cli(path, mapping, reply=model_reply(metric='sales', period=NOVEMBER))
        self.assertEqual(code, 0)
        self.assertIn('400', stdout)

    def test_trendyol_returns_still_needs_the_old_flow(self):
        path, config = self.totals_file()
        mapping = self.folder / 'mapping.json'
        config.save(mapping)
        with self.assertRaises(SystemExit):
            self.run_cli(path, mapping, '--trendyol-returns', reply=None)


if __name__ == '__main__':
    unittest.main()
