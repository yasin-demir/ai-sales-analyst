"""query aracının group_by (sıralama) kolu: sentetik dosyayla, model çağrılmadan."""
from datetime import date
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from src.importing import ImportConfig
from src.query_rank import ranked_answer
from src.sales_tools import answer_with_tools, parse_tool_calls

NOVEMBER = {'start': '2026-11-01', 'end': '2026-11-30'}
ROWS = [
    # date, order, product, category, region, quantity, sales, profit
    ('2026-10-20', 'S0', 'Kalem', 'Kırtasiye', 'İzmir', 9, 9000, 900),        # Kasım dışı: sayılmamalı
    ('2026-11-02', 'S1', 'Lamba', 'Ev', 'İstanbul', 1, 500, 100),
    ('2026-11-03', 'S1', 'Kalem', 'Kırtasiye', 'İstanbul', 4, 100, 30),
    ('2026-11-05', 'S2', 'Lamba', 'Ev', 'Ankara', 2, 1000, 200),
    ('2026-11-09', 'S3', 'Masa', 'Ev', 'Ankara', 1, 2000, -300),
    ('2026-11-12', 'S4', 'Defter', 'Kırtasiye', 'İzmir', 10, 400, 80),
    ('2026-11-20', 'S5', 'Kalem', 'Kırtasiye', 'İzmir', 6, 150, 45),
]


def model_reply(**arguments):
    return {'choices': [{'finish_reason': 'tool_calls', 'message': {'content': '', 'tool_calls': [
        {'id': 'c1', 'type': 'function', 'function': {'name': 'query', 'arguments': json.dumps(arguments)}}]}}]}


class _SalesFile(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.path = self.write('sales.csv', ROWS)
        self.config = ImportConfig(mapping={
            'date': 'date', 'order_id': 'order', 'product': 'product', 'category': 'category', 'region': 'region',
            'quantity': 'quantity', 'sales': 'sales', 'profit': 'profit'}, mapping_reviewed=True, currency='TRY')

    def write(self, name, rows, header='date,order,product,category,region,quantity,sales,profit'):
        path = self.folder / name
        path.write_text(header + '\n' + '\n'.join(','.join(map(str, row)) for row in rows) + '\n', encoding='utf-8')
        return path


class RankingTests(_SalesFile):
    def rank(self, metric, group_by, **options):
        return ranked_answer(self.path, self.config, NOVEMBER, metric, group_by, **options)

    def test_top_products_by_sales_use_the_full_total_for_shares(self):
        answer = self.rank('sales', 'product', limit=2)
        ranking = answer['rankings'][0]
        self.assertEqual(answer['status'], 'ok')
        self.assertEqual([(r['label'], r['value']) for r in ranking['rows']], [('Masa', 2000.0), ('Lamba', 1500.0)])
        self.assertEqual(ranking['total'], 4150.0)   # Ekim kaydı (9000) dışarıda
        self.assertEqual(ranking['total_groups'], 4)
        self.assertAlmostEqual(ranking['rows'][0]['share_percent'], 2000 / 4150 * 100)
        self.assertIn('Listelenen 2 ürün, toplamın %84,34 payını', answer['text'])
        self.assertIn('4 ürün içinden ilk 2.', answer['text'])
        self.assertIn('4 ürünün tamamı.', self.rank('sales', 'product')['text'])
        self.assertIn('2 kategorinin tamamı.', self.rank('sales', 'category')['text'])
        lines = answer['text'].split('\n')  # başlık, boş satır, tablo başlığı, çizgi, ilk sıra
        self.assertTrue(lines[4].lstrip().startswith('1  Masa'))

    def test_losing_products_come_first_with_ascending_profit(self):
        answer = self.rank('profit', 'product', order='asc')
        rows = answer['rankings'][0]['rows']
        self.assertEqual(rows[0]['label'], 'Masa')
        self.assertEqual(rows[0]['value'], -300.0)
        self.assertIsNone(rows[0]['share_percent'])  # zararlı listede pay anlamsız
        self.assertIn('1 ürün bu dönemde zararda', answer['text'])
        self.assertNotIn('Pay', answer['text'])

    def test_units_and_orders_are_counted_not_summed_as_money(self):
        units = self.rank('units', 'category')['rankings'][0]['rows']
        self.assertEqual([(r['label'], r['value']) for r in units], [('Kırtasiye', 20.0), ('Ev', 4.0)])
        orders = self.rank('orders', 'category')
        rows = orders['rankings'][0]['rows']
        # S1 hem Ev hem Kırtasiye içeriyor: her kategoride bir kez sayılır.
        self.assertEqual([(r['label'], r['value']) for r in rows], [('Ev', 3.0), ('Kırtasiye', 3.0)])
        self.assertEqual(orders['rankings'][0]['total'], 5.0)
        self.assertIn("%100'ü geçebilir", orders['text'])

    def test_region_grouping_and_source_line(self):
        answer = self.rank('sales', 'region')
        self.assertEqual(answer['rankings'][0]['rows'][0]['label'], 'Ankara')
        self.assertIn('“sales” sütununu “region” sütununa göre gruplayıp topladım; 6 kayıt', answer['text'])

    def test_missing_mapping_explains_what_is_needed(self):
        self.config.mapping.pop('region')
        answer = self.rank('sales', 'region')
        self.assertEqual(answer['status'], 'unavailable')
        self.assertIn('bölge sütunu eşlenmemiş', answer['text'])
        self.config.mapping.pop('profit')
        self.assertIn('Kâr için gereken sütun', self.rank('profit', 'product')['text'])

    def test_empty_period_and_blank_labels(self):
        empty = ranked_answer(self.path, self.config, {'start': '2026-08-01', 'end': '2026-08-31'}, 'sales', 'product')
        self.assertIn('kayıt yok', empty['text'])
        rows = ROWS + [('2026-11-25', 'S6', '', 'Ev', 'Ankara', 1, 700, 70)]
        self.path = self.write('blank.csv', rows)
        answer = self.rank('sales', 'product')
        self.assertEqual(answer['status'], 'ok')
        self.assertIn('1 kaydın ürün bilgisi boş', answer['text'])
        self.assertNotIn('<NA>', answer['text'])

    def test_currencies_are_ranked_separately(self):
        rows = [('2026-11-02', 'A1', 'Lamba', 'Ev', 'İstanbul', 1, 500, 100, 'TRY'),
                ('2026-11-03', 'A2', 'Lamba', 'Ev', 'İstanbul', 1, 40, 5, 'EUR'),
                ('2026-11-04', 'A3', 'Masa', 'Ev', 'İstanbul', 1, 900, 50, 'TRY')]
        self.path = self.write('fx.csv', rows, header='date,order,product,category,region,quantity,sales,profit,cur')
        self.config.mapping['currency'] = 'cur'
        self.config.currency = None
        answer = self.rank('sales', 'product')
        self.assertEqual([r['unit'] for r in answer['rankings']], ['EUR', 'TL'])
        self.assertEqual(answer['rankings'][1]['total'], 1400.0)
        self.assertIn('Para birimi: EUR', answer['text'])


class QueryRoutingTests(_SalesFile):
    def ask(self, question='soru', **arguments):
        return answer_with_tools(question, self.path, self.config, date(2026, 12, 8),
                                 transport=lambda payload: model_reply(**arguments))

    def test_group_by_defaults_and_string_limit(self):
        call = parse_tool_calls(model_reply(metric='sales', period={'type': 'month', 'month': 11},
                                            group_by='product'))['calls'][0]
        self.assertEqual((call['order'], call['limit']), ('desc', 10))
        call = parse_tool_calls(model_reply(metric='sales', period={'type': 'month', 'month': 11},
                                            group_by='product', limit='5'))['calls'][0]
        self.assertEqual(call['limit'], 5)
        for bad in ({'group_by': 'customer'}, {'group_by': 'product', 'limit': 0},
                    {'group_by': 'product', 'order': 'random'}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse_tool_calls(model_reply(metric='sales', period={'type': 'month', 'month': 11}, **bad))

    def test_question_flows_through_query_to_the_ranking(self):
        result = self.ask('Kasım\'da en çok satan 3 ürün?', metric='sales', group_by='product', limit=3,
                          period={'type': 'month', 'month': 11})
        self.assertEqual(result['status'], 'ok')
        item = result['results'][0]
        self.assertEqual((item['metric'], item['group_by']), ('sales', 'product'))
        self.assertEqual([r['label'] for r in item['answer']['rankings'][0]['rows']], ['Masa', 'Lamba', 'Defter'])

    def test_undated_ranking_uses_the_whole_file_and_says_so(self):
        # Gelecek tarihli kayıt (bugün 2026-12-08) dönemi uzatmamalı.
        self.path = self.write('future.csv', ROWS + [('2027-01-05', 'S9', 'Masa', 'Ev', 'Ankara', 1, 99999, 9)])
        result = self.ask('Hangi ürünler zarar ettiriyor?', metric='profit', group_by='product', order='asc',
                          period={'type': 'unspecified'})
        self.assertEqual(result['status'], 'ok')
        item = result['results'][0]
        self.assertEqual(item['period'], {'start': '2026-10-20', 'end': '2026-11-20', 'rule': 'whole_file'})
        self.assertTrue(result['text'].startswith(
            'Dosyadaki tüm dönem (20 Ekim 2026 – 20 Kasım 2026; soruda dönem belirtilmediği için)'))
        self.assertEqual(item['answer']['rankings'][0]['rows'][0], {
            'rank': 1, 'label': 'Masa', 'value': -300.0, 'share_percent': None})
        self.assertNotIn('99.999', result['text'])

    def test_undated_total_still_asks_for_the_period(self):
        result = self.ask('Ne kadar sattım?', metric='sales', period={'type': 'unspecified'})
        self.assertEqual(result['status'], 'needs_clarification')
        self.assertIn('Hangi dönemi', result['text'])

    def test_monthly_trend_comparison_is_declined_honestly(self):
        result = self.ask(metric='sales', group_by='month', period={'type': 'month', 'month': 11},
                          compare_to={'type': 'month', 'month': 10})
        self.assertEqual(result['status'], 'unavailable')
        self.assertIn('henüz yapamıyorum', result['text'])
        self.assertNotIn('comparison', result['results'][0])


# Kasım'a iki iade: Lamba (Ev, Ankara) ve Kalem (Kırtasiye, İzmir).
RETURN_ROWS = [('2026-11-25', 'S2', 'Lamba', 'Ev', 'Ankara', -1, -500, -100),
               ('2026-11-26', 'S5', 'Kalem', 'Kırtasiye', 'İzmir', -2, -50, -15)]


class ReturnGroupingTests(_SalesFile):
    """İadeler kategori ya da bölge bazında istenince ürün listesine sessizce düşmemeli."""

    def setUp(self):
        super().setUp()
        self.path = self.write('sales.csv', ROWS + RETURN_ROWS)
        self.config = ImportConfig(**{**self.config.payload(), 'allow_returns': True})

    def ask(self, config=None, **arguments):
        return answer_with_tools('Kasım iadeleri', self.path, config or self.config, date(2026, 12, 8),
                                 returns_rule={'method': 'negative_sales'},
                                 transport=lambda payload: model_reply(**arguments))

    def test_returns_by_category_are_grouped_by_category(self):
        result = self.ask(metric='returns', period={'type': 'month', 'month': 11}, group_by='category',
                          order='desc', limit=5)
        self.assertEqual(result['status'], 'ok', result['text'])
        self.assertIn('Kategori', result['text'])
        grouped = result['text'].split('İadeye dayanak')[0]   # dayanak tablosu ürünleri gösterir, doğru
        self.assertIn('Kırtasiye kategorisinde (2 adet)', grouped)
        self.assertNotIn('Lamba', grouped)

    def test_returns_by_region_are_grouped_by_region(self):
        result = self.ask(metric='returns', period={'type': 'month', 'month': 11}, group_by='region',
                          order='desc', limit=5)
        self.assertEqual(result['status'], 'ok', result['text'])
        self.assertIn('Bölge', result['text'])
        grouped = result['text'].split('İadeye dayanak')[0]
        self.assertIn('Ankara', grouped)
        self.assertNotIn('Kalem', grouped)

    def test_returns_by_a_missing_field_say_so_instead_of_listing_products(self):
        config = ImportConfig(**{**self.config.payload(), 'mapping': {
            k: v for k, v in self.config.mapping.items() if k != 'region'}})
        result = self.ask(config, metric='returns', period={'type': 'month', 'month': 11}, group_by='region',
                          order='desc', limit=5)
        self.assertEqual(result['status'], 'unavailable')
        self.assertIn('bölge bilgisi yok', result['text'])
        self.assertNotIn('Lamba', result['text'])

    def test_returns_by_product_are_unchanged(self):
        result = self.ask(metric='returns', period={'type': 'month', 'month': 11}, group_by='product',
                          order='desc', limit=5)
        self.assertEqual(result['status'], 'ok', result['text'])
        self.assertIn('Lamba', result['text'])
        self.assertIn('Kalem', result['text'])


if __name__ == '__main__':
    unittest.main()
