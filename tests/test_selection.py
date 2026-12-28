"""v2 sözleşmesi, 3. adım: Selection (yuvalar). Uzunluğu yapı sınırlar; her kural bir yanlış seçimi reddeder.

Altın vakaların yuva beklentileri (eval/golden_slots.py) şemadan geçmeli ve ALTIN_CEVAPLAR.md'deki TL tutarlarıyla
aynı rakamları taşımalı: iki kaynak birbirinden kopmasın.
"""
import copy
import re
import unittest

from pydantic import ValidationError

from eval.golden import golden_cases
from eval.golden_slots import EXPECTED, expected_selection
from src.answer_package import fmt
from src.contracts_v2 import MAX_BUTTONS, Selection

AMOUNT_TL = re.compile(r'^\d[\d.]* TL$')


def _amounts(selection):
    """Seçimin taşıdığı bütün TL tutarları, cevapta yazıldığı biçimde (zarar mutlak değerle: '720 TL zarar')."""
    values = [f.value for f in selection.answer if f.metric == 'sales' and f.value is not None]
    notes = [selection.note, *selection.hidden_notes] if selection.note else []
    values += [abs(note.value) for note in notes if hasattr(note, 'value')]
    # Şablonun iki yuva rakamından hesapladığı farklar (17 Aralık: "Kasım'da 18.680 TL artışla toparlandınız")
    known = [f.value for f in selection.answer if f.metric == 'sales' and f.value is not None]
    values += [abs(b - a) for a, b in zip(known, known[1:])]
    return {fmt('sales', value, 'TL') for value in values}


class GoldenSlotTests(unittest.TestCase):
    def test_every_golden_case_has_valid_slots(self):
        self.assertEqual({case['id'] for case in golden_cases()}, set(EXPECTED))
        for case_id in EXPECTED:
            with self.subTest(case=case_id):
                expected_selection(case_id)

    def test_slots_carry_the_amounts_of_the_golden_text(self):
        for case in golden_cases():
            with self.subTest(case=case['id']):
                must = {item for item in case['must'] if AMOUNT_TL.match(item)}
                self.assertLessEqual(must, _amounts(expected_selection(case['id'])))

    def test_slots_bound_the_text_to_three_lines(self):
        for case_id in EXPECTED:
            selection = expected_selection(case_id)
            lines = (1 if selection.answer or selection.state != 'ok' else 0) + (selection.comparison is not None) \
                + (selection.note is not None)
            self.assertLessEqual(lines, 3)


class SelectionRuleTests(unittest.TestCase):
    def variant(self, case_id, **changes):
        data = copy.deepcopy(EXPECTED[case_id])
        for key, value in changes.items():
            if value is None:
                data.pop(key, None)
            else:
                data[key] = value
        return data

    def assert_rejected(self, data, message):
        with self.assertRaisesRegex(ValidationError, message):
            Selection.model_validate(data)

    def test_outside_file_has_no_answer(self):
        self.assert_rejected(self.variant(3, answer=[{'metric': 'sales', 'value': 0}]), 'has no answer')

    def test_insufficient_data_gives_no_comparison(self):
        change = {'type': 'change', 'metric': 'sales', 'before': 138190, 'after': 222560,
                  'before_period': {'start': '2026-06-01', 'end': '2026-08-31'},
                  'after_period': {'start': '2026-09-01', 'end': '2026-11-30'}}
        self.assert_rejected(self.variant(84, comparison=change), 'gives no comparison')

    def test_single_answer_has_at_most_two_unlabeled_figures(self):
        three = [{'metric': 'orders', 'value': 4}] * 3
        self.assert_rejected(self.variant(13, answer=three), 'at most two unlabeled')
        self.assert_rejected(self.variant(13, answer=[{'metric': 'orders', 'value': 4, 'label': 'Dün'}]),
                             'at most two unlabeled')

    def test_month_without_records_must_be_the_note(self):
        self.assert_rejected(self.variant(31, note=None), 'are the note')
        loss = {'type': 'loss', 'label': 'Çaydanlık', 'value': -720}
        self.assert_rejected(self.variant(31, note=loss), 'are the note')

    def test_note_is_the_highest_priority_candidate(self):
        # #84 (eksik veriyle kıyas): eksik ay notu zararlardan, büyük zarar küçükten önce gelir
        swapped = self.variant(84, note={'type': 'loss', 'label': 'Duvar Saati', 'value': -1275},
                               hidden_notes=[{'type': 'missing_months', 'months': ['2026-08']},
                                             {'type': 'loss', 'label': 'Çaydanlık', 'value': -1960}])
        self.assert_rejected(swapped, 'highest-priority')
        cause_first = self.variant(84, note={'type': 'change_cause', 'label': 'Avize', 'value': 2200})
        self.assert_rejected(cause_first, 'highest-priority')

    def test_sales_answers_keep_losses_in_the_details(self):
        loss_first = self.variant(20, note={'type': 'loss', 'label': 'Çaydanlık', 'value': -720},
                                  hidden_notes=[{'type': 'loss', 'label': 'Duvar Saati', 'value': -300}])
        self.assert_rejected(loss_first, 'keeps loss notes in the details')

    def test_small_loss_is_not_a_note(self):
        self.assert_rejected(self.variant(20, note={'type': 'loss', 'label': 'Vazo', 'value': -50}, hidden_notes=[]),
                             'at least 100')

    def test_extremes_follow_from_the_series(self):
        wrong = {'type': 'extremes', 'highest': '2026-09', 'lowest': '2026-10', 'last_direction': 'up'}
        self.assert_rejected(self.variant(31, comparison=wrong), 'follow from the series')

    def test_chart_follows_the_kind(self):
        self.assert_rejected(self.variant(20, chart={'type': 'line', 'figures': EXPECTED[20]['answer']}),
                             'has chart hbar')
        self.assert_rejected(self.variant(13, chart={'type': 'pair', 'figures': EXPECTED[13]['answer']}),
                             'has chart None')

    def test_buttons_are_one_or_two_and_distinct(self):
        self.assert_rejected(self.variant(13, buttons=[]), 'next step')
        self.assert_rejected(self.variant(13, buttons=[{'action': 'show_orders'}] * 2), 'distinct')
        many = [{'action': a} for a in ('show_orders', 'show_products', 'upload_file')]
        self.assertGreater(len(many), MAX_BUTTONS)
        self.assert_rejected(self.variant(13, buttons=many), 'at most 2')

    def test_button_period_belongs_to_period_actions(self):
        self.assert_rejected(self.variant(3, buttons=[{'action': 'show_period'}]), 'show_period, compare and rate_ranking')
        self.assert_rejected(self.variant(3, buttons=[{'action': 'rate_ranking'}]), 'show_period, compare and rate_ranking')
        self.assert_rejected(self.variant(84, buttons=[{'action': 'compare', 'period': EXPECTED[84]['period']}]),
                             'exactly for compare')

    def test_trend_months_are_unique_and_ordered(self):
        backwards = list(reversed(EXPECTED[31]['answer']))
        self.assert_rejected(self.variant(31, answer=backwards, comparison=None), 'unique months in order')


if __name__ == '__main__':
    unittest.main()
