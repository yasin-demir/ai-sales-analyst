"""P1-5 ve farka göre sıralama: query aracının only ve sort_by argümanları.

Sentetik dosyayla, model çağrılmadan. Kasım ve Ekim değerleri test_query_breakdown.ROWS'tan elle hesaplandı:
- Ürün satışı Kasım/Ekim: Lamba 1500/1000 (+500), Kalem 400/900 (-500), Masa 2000/0 (+2000), Defter 400/0 (+400).
- Kasım ürün kârı: Lamba 300, Kalem 40, Masa -300, Defter 80. Kategori kârı: Ev 0 (300-300), Kırtasiye 120.
"""
import unittest

from src.query_breakdown import grouped_compare_answer
from src.query_rank import ranked_answer
from src.query_ratios import ratio_ranked_answer
from src.sales_tools import parse_tool_calls, tool_schemas
from test_query_breakdown import NOVEMBER, OCTOBER, _SalesFile, model_reply

SEPTEMBER = {'start': '2026-09-01', 'end': '2026-09-30'}
MONTHS = {'period': {'type': 'month', 'month': 11}, 'compare_to': {'type': 'month', 'month': 10}}


def labels(rows):
    return [row['label'] for row in rows]


class OnlyFilterTests(_SalesFile):
    def test_only_negative_keeps_loss_making_products(self):
        answer = ranked_answer(self.path, self.config, NOVEMBER, 'profit', 'product', order='asc',
                               only='negative')
        ranking = answer['rankings'][0]
        self.assertEqual(labels(ranking['rows']), ['Masa'])
        self.assertEqual((ranking['total_groups'], ranking['matching_groups']), (4, 1))
        self.assertIn('4 ürün içinden zararda olan 1', answer['text'])
        self.assertNotIn('bu dönemde zararda (kârı', answer['text'])  # özet satırı tekrar edilmez

    def test_only_positive_keeps_profitable_products_in_order(self):
        rows = ranked_answer(self.path, self.config, NOVEMBER, 'profit', 'product',
                             only='positive')['rankings'][0]['rows']
        self.assertEqual(labels(rows), ['Lamba', 'Defter', 'Kalem'])
        self.assertEqual([row['rank'] for row in rows], [1, 2, 3])

    def test_break_even_group_is_neither_loss_nor_profit(self):
        negative = ranked_answer(self.path, self.config, NOVEMBER, 'profit', 'category', only='negative')
        self.assertEqual(negative['status'], 'ok')
        self.assertEqual(negative['rankings'][0]['rows'], [])
        self.assertIn('Bu dönemde zararda olan kategori yok.', negative['text'])
        positive = ranked_answer(self.path, self.config, NOVEMBER, 'profit', 'category', only='positive')
        self.assertEqual(labels(positive['rankings'][0]['rows']), ['Kırtasiye'])

    def test_limit_applies_after_the_filter(self):
        answer = ranked_answer(self.path, self.config, NOVEMBER, 'profit', 'product', only='positive', limit=2)
        self.assertEqual(labels(answer['rankings'][0]['rows']), ['Lamba', 'Defter'])
        self.assertIn('4 ürün içinden kârda olan 3; ilk 2 gösteriliyor', answer['text'])

    def test_only_negative_margin(self):
        answer = ratio_ranked_answer(self.path, self.config, NOVEMBER, 'margin', 'product', only='negative')
        self.assertEqual(labels(answer['rankings'][0]['rows']), ['Masa'])
        self.assertIn('zararda olan 1', answer['text'])


class ChangeSortTests(_SalesFile):
    def compare(self, **options):
        return grouped_compare_answer(self.path, self.config, NOVEMBER, OCTOBER, 'sales', 'product', **options)

    def test_sort_by_change_ascending_puts_the_biggest_fall_first(self):
        answer = self.compare(sort_by='change', order='asc')
        rows = answer['comparisons'][0]['rows']
        self.assertEqual(labels(rows), ['Kalem', 'Defter', 'Lamba', 'Masa'])
        self.assertEqual(rows[0]['difference'], -500.0)
        self.assertIn('farka göre sıralı', answer['text'])

    def test_sort_by_change_descending_with_limit(self):
        answer = self.compare(sort_by='change', limit=2)
        self.assertEqual(labels(answer['comparisons'][0]['rows']), ['Masa', 'Lamba'])
        self.assertIn('4 ürün içinden farka göre, en çok artandan ilk 2', answer['text'])

    def test_value_sort_is_unchanged_by_default(self):
        rows = self.compare()['comparisons'][0]['rows']
        self.assertEqual(labels(rows), ['Masa', 'Lamba', 'Defter', 'Kalem'])

    def test_only_negative_change_keeps_falling_products(self):
        answer = self.compare(sort_by='change', order='asc', only='negative')
        comparison = answer['comparisons'][0]
        self.assertEqual(labels(comparison['rows']), ['Kalem'])
        self.assertEqual(comparison['matching_groups'], 1)
        self.assertIn('4 ürün içinden düşen 1', answer['text'])

    def test_no_falling_group_says_so(self):
        answer = grouped_compare_answer(self.path, self.config, NOVEMBER, OCTOBER, 'sales', 'category',
                                        sort_by='change', only='negative')
        # Kategori: Ev 3500/1000, Kırtasiye 800/900 → Kırtasiye düşüyor; ters yön hiçbirini bırakmaz.
        self.assertEqual(labels(answer['comparisons'][0]['rows']), ['Kırtasiye'])
        # Ekim/Eylül: Lamba 1000/500, Kalem 900/0 → iki ürün de artıyor, düşen yok.
        falling_none = grouped_compare_answer(self.path, self.config, OCTOBER, SEPTEMBER, 'sales', 'product',
                                              sort_by='change', only='negative')
        self.assertEqual(falling_none['comparisons'][0]['rows'], [])
        self.assertIn('arasında düşen ürün yok.', falling_none['text'])


class ToolArgumentTests(_SalesFile):
    def test_schema_offers_both_arguments_with_enums(self):
        properties = tool_schemas()[0]['function']['parameters']['properties']
        self.assertEqual(properties['only']['enum'], ['negative', 'positive'])
        self.assertEqual(properties['sort_by']['enum'], ['value', 'change', 'drop', 'rise'])

    def test_drop_and_rise_set_the_direction_and_the_filter(self):
        for sort_by, order, only in (('drop', 'asc', 'negative'), ('rise', 'desc', 'positive')):
            with self.subTest(sort_by):  # model order'ı ters yazsa da yön sort_by'dan gelir
                call = parse_tool_calls(model_reply(metric='sales', group_by='product', sort_by=sort_by,
                                                    order='desc' if order == 'asc' else 'asc', **MONTHS))['calls'][0]
                self.assertEqual((call['sort_by'], call['order'], call['only']), ('change', order, only))

    def test_defaults_do_not_appear_in_the_call(self):
        call = parse_tool_calls(model_reply(metric='sales', group_by='product', sort_by='value',
                                            **MONTHS))['calls'][0]
        self.assertNotIn('sort_by', call)
        self.assertNotIn('only', call)

    def test_change_sort_needs_two_periods(self):
        with self.assertRaises(ValueError):
            parse_tool_calls(model_reply(metric='sales', period={'type': 'month', 'month': 11},
                                         group_by='product', sort_by='change'))
        with self.assertRaises(ValueError):
            parse_tool_calls(model_reply(metric='sales', period={'type': 'month', 'month': 11},
                                         group_by='product', sort_by='drop'))

    def test_unknown_values_are_rejected(self):
        for arguments in ({'only': 'zero'}, {'sort_by': 'percent'}):
            with self.subTest(arguments), self.assertRaises(ValueError):
                parse_tool_calls(model_reply(metric='profit', group_by='product', **MONTHS, **arguments))

    def test_only_without_a_ranking_is_ignored(self):
        call = parse_tool_calls(model_reply(metric='profit', period={'type': 'month', 'month': 11},
                                            only='negative'))['calls'][0]
        self.assertNotIn('only', call)

    def test_end_to_end_biggest_fall(self):
        result = self.ask(metric='sales', group_by='product', sort_by='change', order='asc', limit=1, **MONTHS)
        rows = result['results'][0]['answer']['comparisons'][0]['rows']
        self.assertEqual(result['status'], 'ok')
        self.assertEqual([(row['label'], row['difference']) for row in rows], [('Kalem', -500.0)])

    def test_end_to_end_loss_making_products(self):
        result = self.ask(metric='profit', group_by='product', order='asc', only='negative',
                          period={'type': 'month', 'month': 11})
        self.assertEqual(labels(result['results'][0]['answer']['rankings'][0]['rows']), ['Masa'])
        self.assertIn('zararda olan 1', result['text'])


if __name__ == '__main__':
    unittest.main()
