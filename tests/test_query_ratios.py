"""query aracının oran ölçüleri (margin, avg_order_value, return_rate): sentetik dosyayla, model çağrılmadan."""
from datetime import date
import unittest

from src.importing import ImportConfig
from src.query_ratios import ratio_answer, ratio_ranked_answer, ratio_trend_answer
from src.sales_tools import answer_with_tools, parse_tool_calls, tool_schemas
from test_query_rank import ROWS, _SalesFile, model_reply

TODAY = date(2026, 12, 8)
NOVEMBER = {'start': '2026-11-01', 'end': '2026-11-30'}
NOVEMBER_FORM = {'type': 'month', 'month': 11}
# Kasım'a bir iade satırı: eksi adet ve eksi tutar.
RETURN_ROW = ('2026-11-25', 'S6', 'Lamba', 'Ev', 'Ankara', -1, -500, -100)
NEGATIVE_QUANTITY = {'method': 'negative_quantity'}


class _RatioFile(_SalesFile):
    def setUp(self):
        super().setUp()
        self.path = self.write('sales.csv', ROWS + [RETURN_ROW])
        self.config = ImportConfig(**{**self.config.payload(), 'allow_returns': True})


class RatioTotalTests(_RatioFile):
    def test_margin_is_profit_over_sales(self):
        answer = ratio_answer(self.path, self.config, NOVEMBER, 'margin')
        ratio = answer['ratios'][0]
        self.assertEqual(answer['status'], 'ok')
        self.assertEqual((ratio['numerator'], ratio['denominator']), (55.0, 3650.0))  # iade satırı dahil, net
        self.assertAlmostEqual(ratio['value'], 55 / 3650 * 100)
        self.assertIn('Kâr marjı: %1,51 (55 TL kâr ÷ 3.650 TL satış)', answer['text'])

    def test_average_order_value_divides_by_unique_orders(self):
        answer = ratio_answer(self.path, self.config, NOVEMBER, 'avg_order_value')
        ratio = answer['ratios'][0]
        self.assertEqual(ratio['denominator'], 6.0)  # S1 iki satır ama tek sipariş
        self.assertAlmostEqual(ratio['value'], 3650 / 6)
        self.assertIn('608,33 TL (3.650 TL satış ÷ 6 sipariş)', answer['text'])

    def test_return_rate_uses_the_rule_and_units(self):
        answer = ratio_answer(self.path, self.config, NOVEMBER, 'return_rate', returns_rule=NEGATIVE_QUANTITY)
        ratio = answer['ratios'][0]
        self.assertEqual((ratio['numerator'], ratio['denominator']), (1.0, 24.0))
        self.assertIn('İade oranı: %4,17 (1 adet iade ÷ 24 adet satış)', answer['text'])
        self.assertIn('İade işareti: eksi adet yazan satırlar iade sayıldı', answer['text'])
        self.assertIn('sonraki ayda gelmiş olabilir', answer['text'])

    def test_negative_sales_rule_still_counts_units(self):
        answer = ratio_answer(self.path, self.config, NOVEMBER, 'return_rate',
                              returns_rule={'method': 'negative_sales'})
        self.assertEqual(answer['ratios'][0]['numerator'], 1.0)

    def test_return_rate_without_a_rule_explains_what_is_missing(self):
        answer = ratio_answer(self.path, self.config, NOVEMBER, 'return_rate')
        self.assertEqual(answer['status'], 'unavailable')
        self.assertIn('iade satırlarını tanıyan bir kural gerekli', answer['text'])

    def test_return_only_file_cannot_give_a_rate(self):
        answer = ratio_answer(self.path, self.config, NOVEMBER, 'return_rate', returns_rule={'method': 'all_rows'})
        self.assertEqual(answer['status'], 'unavailable')
        self.assertIn('aynı dönemin satışları da gerekli', answer['text'])

    def test_missing_column_is_named(self):
        config = ImportConfig(**{**self.config.payload(), 'mapping': {
            k: v for k, v in self.config.mapping.items() if k != 'profit'}})
        answer = ratio_answer(self.path, config, NOVEMBER, 'margin')
        self.assertIn('Kâr marjı için gereken kâr sütunu', answer['text'])


class RatioGroupTests(_RatioFile):
    def test_margin_ranking_shows_ratio_and_its_base(self):
        answer = ratio_ranked_answer(self.path, self.config, NOVEMBER, 'margin', 'product')
        rows = answer['rankings'][0]['rows']
        self.assertEqual([(r['label'], round(r['value'], 2)) for r in rows],
                         [('Kalem', 30.0), ('Defter', 20.0), ('Lamba', 20.0), ('Masa', -15.0)])
        self.assertIn('-%15,00', answer['text'])
        self.assertIn('1 ürün eksi marjda', answer['text'])
        self.assertIn('Genel kâr marjı: %1,51', answer['text'])

    def test_return_rate_ranking_by_category(self):
        answer = ratio_ranked_answer(self.path, self.config, NOVEMBER, 'return_rate', 'category',
                                     returns_rule=NEGATIVE_QUANTITY)
        rows = answer['rankings'][0]['rows']
        self.assertEqual([(r['label'], r['numerator'], r['denominator']) for r in rows],
                         [('Ev', 1.0, 4.0), ('Kırtasiye', 0.0, 20.0)])
        self.assertAlmostEqual(rows[0]['value'], 25.0)

    def test_groups_with_zero_base_are_left_out_and_counted(self):
        path = self.write('zero.csv', ROWS + [('2026-11-26', 'S7', 'Silgi', 'Kırtasiye', 'Bursa', 0, 0, 0)])
        answer = ratio_ranked_answer(path, self.config, NOVEMBER, 'margin', 'product')
        self.assertNotIn('Silgi', [r['label'] for r in answer['rankings'][0]['rows']])
        self.assertIn('1 ürün için satış sıfır olduğundan oran hesaplanmadı', answer['text'])

    def test_monthly_return_rate_changes_in_points(self):
        answer = ratio_trend_answer(self.path, self.config, {'start': '2026-09-01', 'end': '2026-11-30'},
                                    'return_rate', returns_rule=NEGATIVE_QUANTITY)
        rows = answer['series'][0]['rows']
        self.assertEqual([r['value'] for r in rows[:2]], [None, 0.0])  # Eylül kayıtsız, Ekim iadesiz
        self.assertAlmostEqual(rows[2]['change'], 1 / 24 * 100)
        self.assertIn('Aylık iade oranı (3 ay)', answer['text'])  # 'i̇ade' değil
        self.assertIn('+4,17 puan', answer['text'])
        self.assertIn('Eylül 2026 için dosyada hiç kayıt yok; oran gösterilmedi', answer['text'])


class RatioToolTests(_RatioFile):
    def ask(self, question, returns_rule=None, **arguments):
        return answer_with_tools(question, self.path, self.config, TODAY, returns_rule=returns_rule,
                                 transport=lambda _: model_reply(**arguments))

    def test_ratio_metrics_are_in_the_schema(self):
        metrics = tool_schemas()[0]['function']['parameters']['properties']['metric']['enum']
        self.assertTrue({'margin', 'avg_order_value', 'return_rate'} <= set(metrics))
        self.assertEqual(parse_tool_calls(model_reply(metric='margin', period=NOVEMBER_FORM))['calls'][0]['metric'],
                         'margin')

    def test_margin_comparison_is_in_points(self):
        result = self.ask("Kasım kâr marjım Ekim'e göre", metric='margin', period=NOVEMBER_FORM,
                          compare_to={'type': 'month', 'month': 10})
        comparison = result['results'][0]['comparison']
        self.assertEqual(comparison['status'], 'ok')
        self.assertAlmostEqual(comparison['rows'][0]['difference'], 55 / 3650 * 100 - 10.0)  # Ekim: 900/9000
        self.assertIn('Fark: -8,49 puan', result['text'])

    def test_average_order_value_comparison_is_in_money_and_percent(self):
        result = self.ask('Ortalama sepet Kasım ile Ekim', metric='avg_order_value', period=NOVEMBER_FORM,
                          compare_to={'type': 'month', 'month': 10})
        self.assertIn('Fark: -8.391,67 TL (-%93,24)', result['text'])

    def test_ratio_respects_filters_and_grouping(self):
        result = self.ask('Ankara kâr marjı', metric='margin', period=NOVEMBER_FORM, filters={'region': ['Ankara']})
        ratio = result['results'][0]['answer']['ratios'][0]
        self.assertEqual((ratio['numerator'], ratio['denominator']), (-200.0, 2500.0))  # S2 + S3 + iade
        self.assertIn('Filtre: Bölge = Ankara', result['text'])
        ranked = self.ask('Bölgelere göre ortalama sipariş', metric='avg_order_value', period=NOVEMBER_FORM,
                          group_by='region')
        self.assertEqual(ranked['results'][0]['answer']['rankings'][0]['rows'][0]['label'], 'Ankara')

    def test_monthly_ratio_trend_through_the_tool(self):
        result = self.ask('Aylık iade oranım', returns_rule=NEGATIVE_QUANTITY, metric='return_rate',
                          period={'type': 'unspecified'}, group_by='month')
        self.assertEqual(result['status'], 'ok')
        self.assertEqual(result['results'][0]['period']['rule'], 'whole_file')
        self.assertIn('Önceki aya göre (puan)', result['text'])


if __name__ == '__main__':
    unittest.main()
