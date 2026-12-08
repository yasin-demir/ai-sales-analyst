"""P1-4: kırılımlı trend (group_by=month + breakdown) ve gruplu karşılaştırma (group_by + compare_to).

Sentetik dosyayla, model çağrılmadan.
"""
from datetime import date
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from src.importing import ImportConfig
from src.query_breakdown import breakdown_trend_answer, grouped_compare_answer
from src.sales_tools import answer_with_tools, parse_tool_calls

SEP_NOV = {'start': '2026-09-01', 'end': '2026-11-30'}
OCT_NOV = {'start': '2026-10-01', 'end': '2026-11-30'}
AUG_OCT = {'start': '2026-08-01', 'end': '2026-10-31'}
OCTOBER = {'start': '2026-10-01', 'end': '2026-10-31'}
NOVEMBER = {'start': '2026-11-01', 'end': '2026-11-30'}
ROWS = [
    # date, order, product, category, region, quantity, sales, profit
    ('2026-09-10', 'S0', 'Lamba', 'Ev', 'İstanbul', 1, 500, 100),
    ('2026-10-05', 'S1', 'Lamba', 'Ev', 'Ankara', 2, 1000, 200),
    ('2026-10-20', 'S2', 'Kalem', 'Kırtasiye', 'İzmir', 9, 900, 90),
    ('2026-11-02', 'S3', 'Lamba', 'Ev', 'İstanbul', 3, 1500, 300),
    ('2026-11-03', 'S3', 'Kalem', 'Kırtasiye', 'İstanbul', 4, 400, 40),
    ('2026-11-09', 'S4', 'Masa', 'Ev', 'Ankara', 1, 2000, -300),
    ('2026-11-12', 'S5', 'Defter', 'Kırtasiye', 'İzmir', 10, 400, 80),
    ('2026-12-03', 'S6', 'Lamba', 'Ev', 'Ankara', 1, 500, 100),
]


def model_reply(**arguments):
    return {'choices': [{'finish_reason': 'tool_calls', 'message': {'content': '', 'tool_calls': [
        {'id': 'c1', 'type': 'function', 'function': {'name': 'query', 'arguments': json.dumps(arguments)}}]}}]}


class _SalesFile(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'sales.csv'
        header = 'date,order,product,category,region,quantity,sales,profit'
        self.path.write_text(header + '\n' + '\n'.join(','.join(map(str, row)) for row in ROWS) + '\n',
                             encoding='utf-8')
        self.config = ImportConfig(mapping={
            'date': 'date', 'order_id': 'order', 'product': 'product', 'category': 'category', 'region': 'region',
            'quantity': 'quantity', 'sales': 'sales', 'profit': 'profit'}, mapping_reviewed=True, currency='TRY')

    def ask(self, **arguments):
        return answer_with_tools('soru', self.path, self.config, date(2026, 12, 8),
                                 transport=lambda payload: model_reply(**arguments))


class BreakdownTrendTests(_SalesFile):
    def test_top_groups_by_period_total_with_monthly_values(self):
        answer = breakdown_trend_answer(self.path, self.config, SEP_NOV, 'sales', 'product', limit=2)
        table = answer['tables'][0]
        self.assertEqual(answer['status'], 'ok')
        self.assertEqual(table['groups'], ['Lamba', 'Masa'])           # dönem toplamı 3000 ve 2000
        self.assertEqual(table['totals'], {'Lamba': 3000.0, 'Masa': 2000.0})
        self.assertEqual([(row['month'], row['values']) for row in table['rows']], [
            ('2026-09', {'Lamba': 500.0, 'Masa': 0.0}),
            ('2026-10', {'Lamba': 1000.0, 'Masa': 0.0}),
            ('2026-11', {'Lamba': 1500.0, 'Masa': 2000.0})])
        self.assertEqual(table['total_groups'], 4)
        self.assertIn('en yüksek 2 ürün (4 içinden)', answer['text'])
        self.assertIn('Tabloda olmayan 2 ürün: toplam 1.700 TL.', answer['text'])
        self.assertNotIn('500,00', answer['text'])  # Aralık kaydı ve ondalık gürültüsü yok

    def test_ascending_order_picks_the_smallest_groups(self):
        table = breakdown_trend_answer(self.path, self.config, SEP_NOV, 'sales', 'product', order='asc',
                                       limit=2)['tables'][0]
        self.assertEqual(table['groups'], ['Defter', 'Kalem'])

    def test_ratio_breakdown_uses_the_ratio_definition_per_cell(self):
        answer = breakdown_trend_answer(self.path, self.config, OCT_NOV, 'margin', 'category')
        table = answer['tables'][0]
        self.assertEqual(table['groups'], ['Kırtasiye', 'Ev'])          # genel marj %12,35 ve %4,44
        october, november = table['rows']
        self.assertAlmostEqual(october['values']['Ev'], 20.0)
        self.assertAlmostEqual(october['values']['Kırtasiye'], 10.0)
        self.assertAlmostEqual(november['values']['Ev'], 0.0)           # (300 - 300) ÷ 3500
        self.assertAlmostEqual(november['values']['Kırtasiye'], 15.0)
        self.assertAlmostEqual(table['totals']['Ev'], 200 / 4500 * 100)
        self.assertIn('Dönem geneli', answer['text'])
        self.assertIn('Değerler yüzde.', answer['text'])

    def test_empty_month_is_zero_and_flagged(self):
        answer = breakdown_trend_answer(self.path, self.config, AUG_OCT, 'sales', 'product')
        august = answer['tables'][0]['rows'][0]
        self.assertTrue(august['no_records'])
        self.assertEqual(set(august['values'].values()), {0.0})
        self.assertIn('⚠ Ağustos 2026 için dosyada hiç kayıt yok', answer['text'])

    def test_returns_breakdown_is_declined(self):
        answer = breakdown_trend_answer(self.path, self.config, SEP_NOV, 'returns', 'product')
        self.assertEqual(answer['status'], 'unavailable')
        self.assertIn('henüz yok', answer['text'])

    def test_missing_group_column_is_explained(self):
        self.config.mapping.pop('region')
        answer = breakdown_trend_answer(self.path, self.config, SEP_NOV, 'sales', 'region')
        self.assertEqual(answer['status'], 'unavailable')
        self.assertIn('bölge sütunu eşlenmemiş', answer['text'])


class GroupedCompareTests(_SalesFile):
    def test_each_group_gets_both_values_and_the_difference(self):
        answer = grouped_compare_answer(self.path, self.config, NOVEMBER, OCTOBER, 'sales', 'product')
        rows = answer['comparisons'][0]['rows']
        self.assertEqual(answer['status'], 'ok')
        self.assertEqual([(r['label'], r['current'], r['previous']) for r in rows], [
            ('Masa', 2000.0, 0.0), ('Lamba', 1500.0, 1000.0), ('Defter', 400.0, 0.0), ('Kalem', 400.0, 900.0)])
        lamba, kalem = rows[1], rows[3]
        self.assertEqual((lamba['difference'], lamba['change_percent']), (500.0, 50.0))
        self.assertAlmostEqual(kalem['change_percent'], -500 / 900 * 100)
        self.assertTrue(rows[0]['only_now'])
        self.assertIsNone(rows[0]['change_percent'])   # önceki dönemde 0: yüzde yok, 'yeni' yazılır
        text = answer['text']
        self.assertIn('Kasım 2026 ile Ekim 2026', text)
        self.assertIn('yeni', text)
        self.assertIn('Toplam: 4.300 TL (Ekim 2026: 1.900 TL)', text)
        self.assertIn('En çok artan: Masa (+2.000).', text)
        self.assertIn('En çok düşen: Kalem (-500).', text)

    def test_groups_missing_from_the_new_period_are_listed(self):
        answer = grouped_compare_answer(self.path, self.config, OCTOBER, NOVEMBER, 'sales', 'product')
        self.assertIn('Ekim 2026 döneminde kaydı olmayan ürün: Defter, Masa.', answer['text'])

    def test_percent_ratios_change_in_points(self):
        answer = grouped_compare_answer(self.path, self.config, NOVEMBER, OCTOBER, 'margin', 'category')
        rows = {row['label']: row for row in answer['comparisons'][0]['rows']}
        self.assertAlmostEqual(rows['Ev']['difference'], -20.0)
        self.assertAlmostEqual(rows['Kırtasiye']['difference'], 5.0)
        self.assertIsNone(rows['Ev']['change_percent'])
        self.assertIn('-20,00 puan', answer['text'])
        self.assertIn('Fark (puan)', answer['text'])

    def test_limit_keeps_the_top_rows_but_movers_use_every_group(self):
        answer = grouped_compare_answer(self.path, self.config, NOVEMBER, OCTOBER, 'sales', 'product', limit=1)
        self.assertEqual([r['label'] for r in answer['comparisons'][0]['rows']], ['Masa'])
        self.assertIn('4 ürün içinden Kasım 2026 değerine göre ilk 1', answer['text'])
        self.assertIn('En çok düşen: Kalem', answer['text'])


class RoutingTests(_SalesFile):
    def test_breakdown_is_parsed_with_its_own_defaults(self):
        call = parse_tool_calls(model_reply(metric='sales', period={'type': 'unspecified'}, group_by='month',
                                            breakdown='product'))['calls'][0]
        self.assertEqual((call['breakdown'], call['order'], call['limit']), ('product', 'desc', 5))
        call = parse_tool_calls(model_reply(metric='sales', period={'type': 'unspecified'}, group_by='month',
                                            breakdown='product', limit=40))['calls'][0]
        self.assertEqual(call['limit'], 10)                     # geniş tablo sohbette okunmaz

    def test_breakdown_without_monthly_trend_is_ignored(self):
        call = parse_tool_calls(model_reply(metric='sales', period={'type': 'month', 'month': 11},
                                            group_by='product', breakdown='category'))['calls'][0]
        self.assertNotIn('breakdown', call)
        self.assertEqual(call['group_by'], 'product')

    def test_unknown_breakdown_is_rejected(self):
        with self.assertRaises(ValueError):
            parse_tool_calls(model_reply(metric='sales', period={'type': 'unspecified'}, group_by='month',
                                         breakdown='month'))

    def test_undated_breakdown_uses_the_whole_file(self):
        result = self.ask(metric='sales', period={'type': 'unspecified'}, group_by='month', breakdown='category')
        item = result['results'][0]
        self.assertEqual(result['status'], 'ok')
        self.assertEqual(item['breakdown'], 'category')
        self.assertEqual(item['period']['rule'], 'whole_file')
        self.assertEqual(item['answer']['tables'][0]['groups'], ['Ev', 'Kırtasiye'])
        self.assertTrue(result['text'].startswith('Dosyadaki tüm dönem'))

    def test_grouped_comparison_runs_through_the_tool(self):
        result = self.ask(metric='sales', group_by='product', period={'type': 'month', 'month': 11},
                          compare_to={'type': 'month', 'month': 10})
        item = result['results'][0]
        self.assertEqual(result['status'], 'ok')
        self.assertEqual(item['compare_to']['start'], '2026-10-01')
        self.assertEqual(item['answer']['comparisons'][0]['rows'][0]['label'], 'Masa')

    def test_reversed_periods_are_put_in_order(self):
        result = self.ask(metric='sales', group_by='product', period={'type': 'month', 'month': 10},
                          compare_to={'type': 'month', 'month': 11})
        item = result['results'][0]
        self.assertEqual((item['period']['start'], item['compare_to']['start']), ('2026-11-01', '2026-10-01'))

    def test_grouped_comparison_respects_filters(self):
        result = self.ask(metric='sales', group_by='product', period={'type': 'month', 'month': 11},
                          compare_to={'type': 'month', 'month': 10}, filters={'region': ['Ankara']})
        rows = result['results'][0]['answer']['comparisons'][0]['rows']
        self.assertEqual([(r['label'], r['current'], r['previous']) for r in rows],
                         [('Masa', 2000.0, 0.0), ('Lamba', 0.0, 1000.0)])
        self.assertTrue(result['text'].startswith('Filtre: Bölge = Ankara'))


if __name__ == '__main__':
    unittest.main()
