"""query aracının group_by='month' (trend) ve filters kolları: sentetik dosyayla, model çağrılmadan."""
from datetime import date
import unittest

from src.query_filters import FilterError, resolve_filters
from src.query_trend import trend_answer
from src.sales_tools import answer_with_tools, parse_tool_calls
from test_query_rank import ROWS, _SalesFile, model_reply

TODAY = date(2026, 12, 8)
NOVEMBER = {'type': 'month', 'month': 11}


class TrendTests(_SalesFile):
    def trend(self, metric, start, end, **options):
        return trend_answer(self.path, self.config, {'start': start, 'end': end}, metric, **options)

    def test_months_are_summed_with_change_against_previous_month(self):
        answer = self.trend('sales', '2026-10-01', '2026-11-30')
        rows = answer['series'][0]['rows']
        self.assertEqual(answer['status'], 'ok')
        self.assertEqual([(r['month'], r['value']) for r in rows], [('2026-10', 9000.0), ('2026-11', 4150.0)])
        self.assertIsNone(rows[0]['change_percent'])
        self.assertAlmostEqual(rows[1]['change_percent'], (4150 - 9000) / 9000 * 100)
        self.assertIn('Aylık satış tutarı trendi (2 ay)', answer['text'])
        self.assertIn('En yüksek ay: Ekim 2026', answer['text'])
        self.assertIn('-%53,89', answer['text'])
        self.assertIn('Dönem toplamı: 13.150 TL', answer['text'])

    def test_month_without_records_is_shown_as_zero_and_flagged(self):
        answer = self.trend('sales', '2026-09-01', '2026-11-30')
        rows = answer['series'][0]['rows']
        self.assertEqual((rows[0]['month'], rows[0]['value'], rows[0]['no_records']), ('2026-09', 0.0, True))
        self.assertIsNone(rows[1]['change_percent'])  # 0'dan değişim yüzdesi anlamsız
        self.assertIn('Eylül 2026 için dosyada hiç kayıt yok; tabloda 0 gösterildi', answer['text'])

    def test_month_without_records_has_no_change_percent(self):
        path = self.write('gap.csv', [('2026-09-10', 'S1', 'Lamba', 'Ev', 'Ankara', 1, 100, 10),
                                      ('2026-11-10', 'S2', 'Lamba', 'Ev', 'Ankara', 1, 300, 30)])
        answer = trend_answer(path, self.config, {'start': '2026-09-01', 'end': '2026-11-30'}, 'sales')
        rows = answer['series'][0]['rows']
        self.assertEqual([r['change_percent'] for r in rows], [None, None, None])
        self.assertNotIn('%100', answer['text'])

    def test_partial_month_is_marked_and_not_compared(self):
        answer = self.trend('sales', '2026-10-01', '2026-11-10')
        last = answer['series'][0]['rows'][-1]
        self.assertTrue(last['partial'])
        self.assertEqual(last['value'], 3600.0)  # 2, 3, 5 ve 9 Kasım
        self.assertIsNone(last['change_percent'])
        self.assertIn('Kasım 2026 (1–10, kısmi)', answer['text'])
        self.assertIn('Kasım 2026 (1–10) tam bir ay değil (kısmi)', answer['text'])

    def test_orders_are_unique_per_month(self):
        rows = self.trend('orders', '2026-10-01', '2026-11-30')['series'][0]['rows']
        self.assertEqual([r['value'] for r in rows], [1.0, 5.0])  # S1 iki satır, bir sipariş

    def test_returns_trend_without_a_return_rule_is_declined_honestly(self):
        answer = self.trend('returns', '2026-10-01', '2026-11-30')
        self.assertEqual(answer['status'], 'unavailable')
        self.assertIn('dosya kuralı gerekli', answer['text'])

    def test_undated_trend_question_uses_the_whole_file(self):
        reply = model_reply(metric='sales', period={'type': 'unspecified'}, group_by='month')
        result = answer_with_tools('Aylık satış trendim', self.path, self.config, TODAY, transport=lambda _: reply)
        self.assertEqual(result['status'], 'ok')
        item = result['results'][0]
        self.assertEqual(item['period']['rule'], 'whole_file')
        self.assertEqual(item['group_by'], 'month')
        self.assertNotIn('missing_months', item)  # trend tablosu boş ayı kendisi gösterir
        self.assertIn('Dosyadaki tüm dönem', result['text'])

    def test_month_grouping_carries_no_order_or_limit(self):
        call = parse_tool_calls(model_reply(metric='profit', period={'type': 'year'}, group_by='month',
                                            limit=5))['calls'][0]
        self.assertEqual(call, {'metric': 'profit', 'period': {'type': 'year'}, 'group_by': 'month'})


class FilterResolutionTests(_SalesFile):
    def resolve(self, **filters):
        return resolve_filters(self.path, self.config, filters)

    def test_case_turkish_letters_and_suffix_are_ignored(self):
        config, applied = self.resolve(region=["izmir"], category=["KIRTASIYE'de"])
        self.assertEqual(config.row_filters, {'region': ['İzmir'], 'category': ['Kırtasiye']})
        self.assertEqual([item['labels'] for item in applied], [['İzmir'], ['Kırtasiye']])

    def test_unique_partial_name_is_accepted(self):
        config, _ = self.resolve(product=['lamb'])
        self.assertEqual(config.row_filters, {'product': ['Lamba']})

    def test_value_written_under_the_wrong_field_is_moved(self):
        config, applied = self.resolve(product=['Kırtasiye'])
        self.assertEqual(config.row_filters, {'category': ['Kırtasiye']})
        self.assertEqual(applied[0]['field'], 'category')

    def test_unknown_value_suggests_close_labels(self):
        with self.assertRaises(FilterError) as raised:
            self.resolve(region=['Izmirr'])
        self.assertIn('“Izmirr” adında bir bölge bulamadım', str(raised.exception))
        self.assertIn('Bunu mu demek istedin: “İzmir”', str(raised.exception))

    def test_ambiguous_partial_name_asks_which_one(self):
        path = self.write('masa.csv', [('2026-11-02', 'S1', 'Masa Lambası', 'Ev', 'Ankara', 1, 100, 10),
                                       ('2026-11-03', 'S2', 'Masa Örtüsü', 'Ev', 'Ankara', 1, 50, 5)])
        with self.assertRaises(FilterError) as raised:
            resolve_filters(path, self.config, {'product': ['masa']})
        self.assertIn('birden fazla ürün ile eşleşiyor', str(raised.exception))
        self.assertIn('“Masa Lambası”', str(raised.exception))

    def test_plural_and_locative_names_find_the_category(self):
        path = self.write('ayakkabi.csv', [('2026-11-02', 'S1', 'Lina Çizme Siyah', 'Çizme', 'Ankara', 1, 100, 10),
                                           ('2026-11-03', 'S2', 'Mira Çizme Taba', 'Çizme', 'Ankara', 1, 50, 5),
                                           ('2026-11-04', 'S3', 'Ev Terliği', 'Terlik', 'Ankara', 1, 50, 5)])
        for name, asked, label in (('product', 'çizmeler', 'Çizme'), ('product', 'çizmelerde', 'Çizme'),
                                   ('category', 'Çizmeler', 'Çizme'), ('product', 'çizmede', 'Çizme'),
                                   ('product', 'terliklerin', 'Terlik')):
            with self.subTest(asked=asked, name=name):
                config, applied = resolve_filters(path, self.config, {name: [asked]})
                self.assertEqual(list(config.row_filters.values()), [[label]])
                self.assertEqual(applied[0]['field'], 'category')

    def test_unmapped_dimension_is_reported(self):
        config = type(self.config)(**{**self.config.payload(),
                                      'mapping': {k: v for k, v in self.config.mapping.items() if k != 'region'}})
        with self.assertRaises(FilterError) as raised:
            resolve_filters(self.path, config, {'region': ['Ankara']})
        self.assertIn('bölge sütunu eşlenmemiş', str(raised.exception))


class FilteredQueryTests(_SalesFile):
    def ask(self, question, **arguments):
        return answer_with_tools(question, self.path, self.config, TODAY,
                                 transport=lambda _: model_reply(**arguments))

    def test_region_filter_limits_a_period_total(self):
        result = self.ask("Ankara'da Kasım satışı", metric='sales', period=NOVEMBER, filters={'region': ["Ankara'da"]})
        self.assertEqual(result['status'], 'ok')
        self.assertIn('Filtre: Bölge = Ankara', result['text'])
        self.assertIn('toplam satışın 3.000 TL', result['text'])  # S2 1000 + S3 2000
        self.assertNotIn('4.150', result['text'])

    def test_filter_applies_to_rankings(self):
        result = self.ask("İstanbul'da Kasım'da en çok satan ürünler", metric='sales', period=NOVEMBER,
                          group_by='product', filters={'region': ['istanbul']})
        rows = result['results'][0]['answer']['rankings'][0]['rows']
        self.assertEqual([(r['label'], r['value']) for r in rows], [('Lamba', 500.0), ('Kalem', 100.0)])

    def test_filter_applies_to_trends(self):
        result = self.ask('Kalem aylık satış trendi', metric='sales', period={'type': 'unspecified'},
                          group_by='month', filters={'product': 'kalem'})
        rows = result['results'][0]['answer']['series'][0]['rows']
        self.assertEqual([(r['month'], r['value']) for r in rows], [('2026-10', 9000.0), ('2026-11', 250.0)])

    def test_filter_applies_to_both_sides_of_a_comparison(self):
        result = self.ask("İzmir'de Kasım'ı Ekim'e göre", metric='sales', period=NOVEMBER,
                          compare_to={'type': 'month', 'month': 10}, filters={'region': ['İzmir']})
        item = result['results'][0]
        self.assertIn('toplam satışın 550 TL', item['answer']['text'])           # S4 400 + S5 150
        self.assertIn('toplam satışın 9.000 TL', item['previous_answer']['text'])

    def test_unknown_filter_asks_before_any_calculation(self):
        result = self.ask("Trabzon'da Kasım satışı", metric='sales', period=NOVEMBER, filters={'region': ['Trabzon']})
        self.assertEqual(result['status'], 'needs_clarification')
        self.assertNotIn('results', result)
        self.assertIn('“Trabzon” adında bir bölge bulamadım', result['text'])

    def test_filter_arguments_are_validated(self):
        call = parse_tool_calls(model_reply(metric='sales', period=NOVEMBER,
                                            filters={'region': ' Ankara ', 'product': []}))['calls'][0]
        self.assertEqual(call['filters'], {'region': ['Ankara']})
        self.assertNotIn('filters', parse_tool_calls(model_reply(metric='sales', period=NOVEMBER,
                                                                 filters={}))['calls'][0])
        with self.assertRaises(ValueError):
            parse_tool_calls(model_reply(metric='sales', period=NOVEMBER, filters={'city': ['Ankara']}))

    def test_saved_settings_are_not_changed_by_a_filter(self):
        config, _ = resolve_filters(self.path, self.config, {'region': ['Ankara']})
        self.assertNotIn('row_filters', self.config.payload())
        self.assertEqual(config.mapping, self.config.mapping)


if __name__ == '__main__':
    unittest.main()
