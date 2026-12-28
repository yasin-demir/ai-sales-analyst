"""Seçici (src/answer_selection.py): query sonucundan Selection. Altın vakalarda birebir beklenen yuvalar.

Sonuçlar gerçek motordan gelir (eval dosyası, bugün = 8 Aralık 2026); araç çağrısı sabittir, model yok.
"""
from pathlib import Path
import tempfile
import unittest

import pandas as pd

from eval import data
from eval.golden import CALLS, _month, _transport
from eval.golden_slots import EXPECTED, expected_selection
from src.answer_selection import _alternative_compare, _other_leader, load_frame, select
from src.importing import ImportConfig
from src.query_filters import resolve_filters
from src.sales_tools import answer_with_tools

NOVEMBER = {'start': '2026-11-01', 'end': '2026-11-30'}


class SelectorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.path = data.write_dataset(Path(cls.folder.name) / 'eval_data.csv')
        cls.config = ImportConfig(mapping=dict(data.COLUMNS), mapping_reviewed=True, currency='TRY',
                                  allow_returns=True)
        cls.frame = load_frame(cls.path, cls.config)

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def selection(self, call):
        result = answer_with_tools('q', self.path, self.config, data.TODAY, transport=_transport([call]),
                                   returns_rule=data.RETURN_RULE)
        return select(result['results'][0], result['v2']['results'][0] if result['v2'] else None, self.frame)

    def test_golden_cases_fill_the_expected_slots(self):
        self.assertEqual(set(CALLS), set(EXPECTED))
        for case_id, calls in CALLS.items():
            with self.subTest(case=case_id):
                self.assertEqual(self.selection(calls[0]), expected_selection(case_id))

    def test_comparison_gives_change_pair_chart_cause_and_keeps_losses_in_details(self):
        """17 Aralık kalıbı: kıyas iadeler düşülmeden; soru satış, zarar notları ayrıntıda."""
        got = self.selection({'metric': 'sales', 'period': _month(1), 'compare_to': _month(2)})
        self.assertEqual((got.kind, got.state), ('comparison', 'ok'))
        self.assertEqual((got.comparison.before, got.comparison.after), (65890, 84570))
        self.assertEqual(got.chart.type, 'pair')
        self.assertEqual((got.note.type, got.note.label, got.note.value), ('change_cause', 'Nevresim Takımı', 15600))
        self.assertEqual([(n.type, n.label) for n in got.hidden_notes],
                         [('loss', 'Çaydanlık'), ('loss', 'Duvar Saati')])
        self.assertEqual([r.label for r in got.table.rows],
                         ['Nevresim Takımı', 'Avize', 'Masa Lambası', 'Döküm Tava', 'Kahve Fincanı'])
        self.assertEqual((got.table.total.before_units, got.table.total.after_units), (162, 188))
        self.assertEqual([b.action for b in got.buttons], ['show_loss_products'])

    def test_unequal_periods_compare_with_the_same_days(self):
        """Eval #14: 8 günlük Aralık 30 günlük Kasım'la değil, 1–8 Kasım'la kıyaslanır."""
        got = self.selection({'metric': 'sales', 'period': _month(0), 'compare_to': _month(1)})
        comp = got.comparison
        self.assertEqual((comp.before, comp.after), (22720, 16930))  # iadeler düşülmeden
        self.assertEqual(comp.before_period.model_dump(), {'start': '2026-11-01', 'end': '2026-11-08'})
        self.assertEqual(comp.asked_period.model_dump(), NOVEMBER)
        self.assertEqual([f.value for f in got.chart.figures], [22720, 16930])

    def test_complete_months_of_different_length_are_not_aligned(self):
        got = self.selection({'metric': 'sales', 'period': _month(1), 'compare_to': _month(2)})
        self.assertIsNone(got.comparison.asked_period)

    def test_month_without_records_offers_upload_and_latest_full_month(self):
        got = self.selection({'metric': 'sales', 'period': {'type': 'month', 'month': 8}})
        self.assertEqual((got.state, got.answer, got.chart), ('no_records', [], None))
        self.assertEqual([b.action for b in got.buttons], ['upload_file', 'show_period'])
        self.assertEqual(got.buttons[1].period.model_dump(), NOVEMBER)

    def test_month_total_compares_with_the_previous_month_and_names_the_cause(self):
        """17 Aralık kalıbı: satış iadeler düşülmeden, önceki ayla değişim, en çok artan ürün; zarar ayrıntıda."""
        got = self.selection({'metric': 'sales', 'period': _month(1)})
        self.assertEqual([f.value for f in got.answer], [84570])
        self.assertEqual((got.comparison.before, got.comparison.after, got.comparison.before_period.start),
                         (65890, 84570, '2026-10-01'))
        self.assertEqual((got.note.type, got.note.label, got.note.value), ('change_cause', 'Nevresim Takımı', 15600))
        self.assertEqual((got.note.before, got.note.after), (3900, 19500))   # ürünün iki aydaki kendi satışı
        self.assertEqual([(n.label, n.value) for n in got.hidden_notes], [('Çaydanlık', -720), ('Duvar Saati', -300)])
        self.assertEqual((got.standing, got.returned.units, got.returned.sales), ('best', 11, 4500))
        self.assertEqual([b.action for b in got.buttons], ['show_loss_products'])

    def test_month_to_date_compares_with_the_same_days_of_the_previous_month(self):
        got = self.selection({'metric': 'sales', 'period': _month(0)})
        self.assertEqual((got.comparison.before_period.start, got.comparison.before_period.end, got.comparison.before),
                         ('2026-11-01', '2026-11-08', 22720))
        self.assertEqual((got.note.label, got.note.value, got.standing), ('Çaydanlık', -4200, None))

    def test_no_comparison_when_the_previous_month_has_no_records(self):
        got = self.selection({'metric': 'sales', 'period': {'type': 'month', 'month': 9}})
        self.assertIsNone(got.comparison)
        self.assertIsNone(got.note)

    def test_profit_ranking_does_not_repeat_shown_losses_as_note(self):
        got = self.selection({'metric': 'profit', 'period': _month(1), 'group_by': 'product', 'order': 'asc',
                              'limit': 3})
        self.assertEqual([f.label for f in got.answer][:2], ['Çaydanlık', 'Duvar Saati'])
        self.assertIsNone(got.note)
        self.assertEqual(got.hidden_notes, [])
        self.assertEqual([b.action for b in got.buttons], ['show_products', 'show_loss_products'])

    def test_money_typical_range_is_rounded_to_two_significant_digits(self):
        got = self.selection({'metric': 'sales', 'period': {'type': 'relative_day', 'days_ago': 0}})
        # 17 Aralık: tek günde satış iadeler düşülmeden, olağan aralık da öyle (iadelerle 1.100–3.700 TL idi)
        self.assertEqual((got.comparison.low, got.comparison.high), (1200, 4100))

    def test_one_day_answer_has_sales_before_returns_the_day_table_and_returns(self):
        got = self.selection({'metric': 'sales', 'period': {'type': 'relative_day', 'days_ago': 1}})
        self.assertEqual([(f.metric, f.value) for f in got.answer], [('sales', 1530), ('orders', 4)])
        self.assertEqual([(r.label, r.units, r.sales, r.returned_units) for r in got.table.rows],
                         [('Vazo', 3, 780, 0), ('Kahve Fincanı', 5, 600, 1), ('Çerçeve', 1, 150, 0)])
        self.assertEqual((got.returned.units, got.returned.sales, got.returned.label), (1, 120, 'Kahve Fincanı'))

    def test_day_table_gathers_products_after_the_fifth_into_other(self):
        got = self.selection({'metric': 'sales', 'period': {'type': 'date', 'month': 11, 'day': 18}})
        self.assertEqual(len(got.table.rows), 5)  # 5 ürün: "Diğer" yok
        self.assertIsNone(got.returned)

    def test_a_month_names_the_products_inside_other(self):
        table = self.selection({'metric': 'sales', 'period': _month(1)}).table
        self.assertEqual((len(table.rows), table.rows[-1].products, len(table.others)), (6, 5, 5))
        self.assertEqual(sum(row.sales for row in table.others), table.rows[-1].sales)
        self.assertEqual(sum(row.returned_units for row in table.others), table.rows[-1].returned_units)
        self.assertLessEqual(table.others[0].sales, table.rows[-2].sales)

    def test_return_rate_uses_the_tool_rate_previous_month_and_returned_products(self):
        got = self.selection({'metric': 'return_rate', 'period': _month(1)})
        self.assertEqual((got.kind, [(f.metric, f.value) for f in got.answer]),
                         ('ratio', [('return_rate', 5.9), ('units', 188)]))
        self.assertEqual((got.comparison.before, got.comparison.before_period.start), (4.3, '2026-10-01'))
        self.assertEqual((got.returned.units, got.returned.sales), (11, 4500))
        self.assertEqual([(r.label, r.sold_units, r.returned_units, r.returned_sales) for r in got.table.rows[:2]],
                         [('Döküm Tava', 13, 2, 1900), ('Vazo', 22, 3, 780)])
        self.assertEqual((got.table.rows[-1].label, got.table.rows[-1].products), ('Diğer', 2))

    def test_return_rate_comparison_lists_returned_products(self):
        got = self.selection({'metric': 'return_rate', 'period': _month(1), 'compare_to': _month(2)})
        self.assertEqual((got.kind, got.comparison.before, got.comparison.after, got.returned.units),
                         ('comparison', 4.3, 5.9, 11))
        self.assertEqual(got.table.type, 'returns')

    def test_returns_ranking_orders_by_returned_units(self):
        got = self.selection({'metric': 'returns', 'period': _month(1), 'group_by': 'product', 'limit': 3})
        self.assertEqual([(f.label, f.value) for f in got.answer],
                         [('Vazo', 3), ('Döküm Tava', 2), ('Kahve Fincanı', 2)])

    def test_grouped_profit_comparison_tables_the_group(self):
        got = self.selection({'metric': 'profit', 'period': _month(1), 'compare_to': _month(2),
                              'group_by': 'category'})
        self.assertEqual((got.table.group, got.table.rows[0].label, got.table.rows[-1].label),
                         ('category', 'Ev Tekstili', 'Mutfak'))

    def test_profit_total_compares_and_lists_losers_first(self):
        got = self.selection({'metric': 'profit', 'period': _month(1)})
        self.assertEqual((got.answer[0].value, got.comparison.before), (11855, 8215))
        self.assertEqual([(r.label, r.units, r.profit) for r in got.table.rows[:3]],
                         [('Çaydanlık', 18, -720), ('Duvar Saati', 12, -300), ('Nevresim Takımı', 15, 3150)])
        self.assertEqual((got.note.label, [n.label for n in got.hidden_notes]), ('Çaydanlık', ['Duvar Saati']))
        self.assertIsNone(got.returned)

    def test_shapes_outside_scope_return_none(self):
        # süzgeçli tek gün henüz eski yolda (süzgeçli sıralama 18 Aralık'ta yeni kalıba geçti)
        for call in ({'metric': 'sales', 'period': {'type': 'relative_day', 'days_ago': 1},
                      'filters': {'category': ['Mutfak']}},):
            with self.subTest(call=call):
                self.assertIsNone(self.selection(call))


class _ScopedCase(unittest.TestCase):
    """Seçiciyi uygulamadaki gibi çağırır: süzgeç varsa süzülmüş satırlarla."""
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.path = data.write_dataset(Path(cls.folder.name) / 'eval_data.csv')
        cls.config = ImportConfig(mapping=dict(data.COLUMNS), mapping_reviewed=True, currency='TRY',
                                  allow_returns=True)

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def selection(self, call):
        result = answer_with_tools('q', self.path, self.config, data.TODAY, transport=_transport([call]),
                                   returns_rule=data.RETURN_RULE)
        scoped = resolve_filters(self.path, self.config, call.get('filters'))[0]
        return select(result['results'][0], result['v2']['results'][0], load_frame(self.path, scoped))


class FilteredSelectorTests(_ScopedCase):
    """Süzgeçli sorular (17 Aralık kalıbı): seçici süzülmüş satırlarla çalışır, scope süzgeci taşır."""

    def test_region_total_is_computed_from_the_filtered_rows(self):
        """Eval #36: Ankara'da Kasım; satış iadeler düşülmeden, önceki ay da Ankara."""
        got = self.selection({'metric': 'sales', 'period': _month(1), 'filters': {'region': ['Ankara']}})
        self.assertEqual([(s.field, s.labels) for s in got.scope], [('region', ['Ankara'])])
        self.assertEqual((got.answer[0].value, got.comparison.before), (13050, 9750))
        self.assertEqual((got.note.type, got.note.label), ('change_cause', 'Masa Lambası'))
        self.assertEqual((got.returned.units, got.returned.sales), (1, 450))
        self.assertIsNone(got.standing)  # süzgeçte "dosyanızdaki en iyi ay" söylenmez
        self.assertEqual([b.action for b in got.buttons], ['show_orders'])

    def test_single_product_has_no_cause_note_and_offers_orders(self):
        got = self.selection({'metric': 'units', 'period': _month(1), 'filters': {'product': ['Kahve Fincanı']}})
        self.assertEqual((got.kind, got.answer[0].value, got.comparison.before), ('count', 31, 50))
        self.assertIsNone(got.note)
        self.assertEqual([b.action for b in got.buttons], ['show_orders'])

    def test_filtered_comparison_uses_the_same_days(self):
        """Eval #40: İzmir'de bu ay geçen aya göre — 1–8 Aralık ile 1–8 Kasım."""
        got = self.selection({'metric': 'sales', 'period': _month(0), 'compare_to': _month(1),
                              'filters': {'region': ['İzmir']}})
        comp = got.comparison
        self.assertEqual((comp.before, comp.after, comp.before_period.end), (4200, 2820, '2026-11-08'))
        self.assertEqual(got.scope[0].labels, ['İzmir'])

    def test_filtered_profit_keeps_the_profit_table(self):
        got = self.selection({'metric': 'profit', 'period': _month(1), 'filters': {'category': ['Mutfak']}})
        self.assertEqual((got.answer[0].value, got.comparison.before), (2055, 2470))
        self.assertEqual([r.label for r in got.table.rows], ['Çaydanlık', 'Döküm Tava', 'Kahve Fincanı'])


class RatioSelectorTests(_ScopedCase):
    """Kâr marjı ve ortalama sipariş tutarı (17 Aralık kalıbı)."""
    def test_margin_uses_sales_after_returns_and_lists_losses(self):
        """Eval #45: marj = kâr ÷ iadelerden sonra kalan satış; önceki ay; zarar edenler not ve tabloda."""
        got = self.selection({'metric': 'margin', 'period': _month(1)})
        self.assertEqual((got.kind, got.answer[0].value, got.comparison.before), ('ratio', 14.81, 13.46))
        self.assertEqual((got.basis.sales, got.basis.profit), (80070, 11855))
        self.assertEqual([(n.type, n.label) for n in [got.note, *got.hidden_notes]],
                         [('loss', 'Çaydanlık'), ('loss', 'Duvar Saati')])
        self.assertEqual([r.label for r in got.table.rows[:2]], ['Çaydanlık', 'Duvar Saati'])
        self.assertEqual([b.action for b in got.buttons], ['show_loss_products'])

    def test_average_order_value_is_before_returns(self):
        """Eval #47: 84.570 TL ÷ 105 sipariş (iadeler düşülmeden); iade ayrı yuvada."""
        got = self.selection({'metric': 'avg_order_value', 'period': _month(1)})
        self.assertEqual((got.answer[0].value, got.basis.sales, got.basis.orders), (805.43, 84570, 105))
        self.assertEqual((got.comparison.before, got.returned.sales), (834.05, 4500))
        self.assertIsNone(got.table)
        self.assertEqual([b.action for b in got.buttons], ['show_orders'])

    def test_ratio_comparison_carries_both_bases_and_the_same_days(self):
        """Eval #48: 8 günlük Aralık, 1–8 Kasım'la."""
        got = self.selection({'metric': 'avg_order_value', 'period': _month(0), 'compare_to': _month(1)})
        self.assertEqual((got.kind, got.comparison.before_period.end), ('comparison', '2026-11-08'))
        self.assertEqual((got.basis.orders, got.before_basis.orders), (24, 31))
        self.assertEqual(got.chart.type, 'pair')

    def test_filtered_average_order_value(self):
        got = self.selection({'metric': 'avg_order_value', 'period': _month(1), 'filters': {'region': ['Ankara']}})
        self.assertEqual((got.basis.sales, got.basis.orders), (13050, 17))
        self.assertEqual(got.scope[0].labels, ['Ankara'])

    def test_ratio_trend_of_one_month_keeps_the_old_path(self):
        self.assertIsNone(self.selection({'metric': 'margin', 'period': _month(1), 'group_by': 'month'}))

    def test_order_value_by_city_is_a_ranking_with_orders(self):
        got = self.selection({'metric': 'avg_order_value', 'period': _month(1), 'group_by': 'region',
                              'order': 'desc', 'limit': 10})
        self.assertEqual((got.kind, got.answer[0].label, got.answer[0].value), ('ranking', 'İstanbul', 919.5))
        self.assertEqual((got.table.rows[0].orders, got.table.rows[0].sales), (20, 18390))


class GroupedSelectorTests(_ScopedCase):
    """19 Aralık: oran sıralaması ve kâr sıralaması kategori ve şehirde, boş taraf, oran kıyası ve oran kırılımı."""

    def test_return_rate_by_category(self):
        got = self.selection({'metric': 'return_rate', 'period': {'type': 'unspecified'}, 'group_by': 'category',
                              'order': 'desc', 'limit': 10})
        self.assertEqual((got.kind, got.answer[0].label, got.answer[0].value), ('ranking', 'Dekorasyon', 5.1))
        self.assertEqual(got.table.type, 'returns')

    def test_profit_by_city_ranks_cities(self):
        got = self.selection({'metric': 'profit', 'period': {'type': 'unspecified'}, 'group_by': 'region',
                              'order': 'desc', 'limit': 10})
        self.assertEqual([r.label for r in got.table.rows][:2], ['İstanbul', 'Bursa'])

    def test_no_losing_category_lists_all_from_the_weakest(self):
        got = self.selection({'metric': 'profit', 'period': _month(1), 'group_by': 'category', 'order': 'desc',
                              'limit': 10, 'only': 'negative'})
        self.assertEqual([(r.label, r.profit) for r in got.table.rows],
                         [('Dekorasyon', 1590), ('Mutfak', 2055), ('Aydınlatma', 3660), ('Ev Tekstili', 4550)])

    def test_margin_change_by_category(self):
        got = self.selection({'metric': 'margin', 'period': _month(1), 'compare_to': _month(2),
                              'group_by': 'category', 'order': 'desc', 'limit': 10, 'sort_by': 'change'})
        self.assertEqual((got.table.type, got.table.rose, got.table.fell), ('rate_changes', 2, 2))
        self.assertEqual((got.table.rows[0].label, got.table.rows[0].before, got.table.rows[0].after),
                         ('Dekorasyon', 10, 13.7))

    def test_profit_comparison_lists_products_by_change(self):
        got = self.selection({'metric': 'profit', 'period': _month(1), 'compare_to': _month(2)})
        self.assertEqual((got.table.type, got.table.rows[0].label, got.table.rows[-1].label),
                         ('profit_changes', 'Nevresim Takımı', 'Avize'))
        self.assertNotIn('change_cause', [n.type for n in [got.note, *got.hidden_notes] if n])

    def test_filtered_monthly_profit_keeps_the_missing_month_empty(self):
        got = self.selection({'metric': 'profit', 'period': {'type': 'last_n', 'n': 6, 'unit': 'month'},
                              'group_by': 'month', 'filters': {'product': ['Çaydanlık']}})
        self.assertEqual([f.value for f in got.answer], [-720, -400, None, -520, -720, -720])

    def test_monthly_margin_by_category(self):
        got = self.selection({'metric': 'margin', 'period': {'type': 'unspecified'}, 'group_by': 'month',
                              'breakdown': 'category', 'limit': 5})
        self.assertEqual((got.kind, got.table.metric, got.answer[0].label, got.answer[0].value),
                         ('breakdown', 'margin', 'Aydınlatma', 19.1))
        self.assertEqual(got.table.rows[0].values[2], None)  # Ağustos kayıt yok


class OtherLeaderTests(unittest.TestCase):
    """Sıralamada "Adette ise … önde": yalnızca öbür ölçüde gerçekten tek başına önde olan varsa."""

    def leader(self, metric, *products):
        frame = pd.DataFrame([{'date': pd.Timestamp('2026-11-05'), 'product': label, 'quantity': units, 'sales': sales}
                              for label, units, sales in products])
        first = max(products, key=lambda row: row[2 if metric == 'sales' else 1])[0]
        return _other_leader({'metric': metric, 'request': {'group_by': 'product'}}, frame,
                             {'start': '2026-11-01', 'end': '2026-11-30'}, first)

    def test_a_product_that_leads_alone_is_named(self):
        self.assertEqual(self.leader('sales', ('Bot', 20, 38000.0), ('Terlik', 21, 7350.0)),
                         {'metric': 'units', 'value': 21, 'label': 'Terlik'})
        self.assertEqual(self.leader('units', ('Bot', 20, 38000.0), ('Terlik', 21, 7350.0)),
                         {'metric': 'sales', 'value': 38000, 'label': 'Bot'})

    def test_a_tie_with_the_first_product_is_not_a_lead(self):
        self.assertIsNone(self.leader('sales', ('Kışlık Bot', 20, 38000.0), ('Ev Terliği', 20, 7000.0)))
        self.assertIsNone(self.leader('units', ('Bot', 20, 7000.0), ('Terlik', 21, 7000.0)))

    def test_a_tie_between_two_other_products_is_not_a_lead(self):
        self.assertIsNone(self.leader('sales', ('Bot', 10, 38000.0), ('Terlik', 20, 7000.0), ('Çanta', 20, 9000.0)))

    def test_amounts_equal_to_the_cent_are_a_tie(self):
        self.assertIsNone(self.leader('units', ('Bot', 3, 0.3), ('Terlik', 2, 0.1 + 0.2)))


class AlternativeCompareTests(unittest.TestCase):
    def item(self, now, before):
        return {'period': now, 'compare_to': before}

    def v2(self, missing):
        return {'coverage': {'months_without_records': []}, 'compare_coverage': {'months_without_records': missing}}

    def test_drops_the_missing_month_at_the_same_position_in_both_periods(self):
        got = _alternative_compare(self.item({'start': '2026-09-01', 'end': '2026-11-30'},
                                             {'start': '2026-06-01', 'end': '2026-08-31'}), self.v2(['2026-06']))
        self.assertEqual((got['period'], got['compare_to']), ({'start': '2026-10-01', 'end': '2026-11-30'},
                                                              {'start': '2026-07-01', 'end': '2026-08-31'}))

    def test_no_offer_for_unequal_partial_or_split_periods(self):
        unequal = self.item({'start': '2026-09-01', 'end': '2026-11-30'}, {'start': '2026-07-01', 'end': '2026-08-31'})
        partial = self.item({'start': '2026-09-01', 'end': '2026-11-15'}, {'start': '2026-06-01', 'end': '2026-08-15'})
        split = self.item({'start': '2026-09-01', 'end': '2026-11-30'}, {'start': '2026-06-01', 'end': '2026-08-31'})
        self.assertIsNone(_alternative_compare(unequal, self.v2(['2026-08'])))
        self.assertIsNone(_alternative_compare(partial, self.v2(['2026-08'])))
        self.assertIsNone(_alternative_compare(split, self.v2(['2026-07'])))  # Haziran ve Ağustos kopuk kalır


if __name__ == '__main__':
    unittest.main()
