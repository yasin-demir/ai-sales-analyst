"""Modelin dönem formunu takvim aralığına çeviren kuralları sınar. Model çağrılmaz."""
from datetime import date
import unittest

from src.period_resolver import (PeriodError, align_period_years, ensure_question_months_used, ensure_question_years_used,
                                 is_complete_month, question_months, resolve_period_spec)


TODAY = date(2026, 12, 7)


def bounds(spec, today=TODAY):
    result = resolve_period_spec(spec, today)
    return result['start'].isoformat(), result['end'].isoformat()


class ResolvePeriodSpecTests(unittest.TestCase):
    def test_supported_period_forms(self):
        cases = [
            ({'type': 'relative_month', 'months_ago': 0}, ('2026-12-01', '2026-12-07')),
            ({'type': 'relative_month', 'months_ago': 1}, ('2026-11-01', '2026-11-30')),
            ({'type': 'relative_month', 'months_ago': 3}, ('2026-09-01', '2026-09-30')),
            ({'type': 'relative_day', 'days_ago': 0}, ('2026-12-07', '2026-12-07')),
            ({'type': 'relative_day', 'days_ago': 1}, ('2026-12-06', '2026-12-06')),
            ({'type': 'relative_day', 'days_ago': 7}, ('2026-11-30', '2026-11-30')),
            ({'type': 'date', 'month': 11, 'day': 18}, ('2026-11-18', '2026-11-18')),
            ({'type': 'date', 'month': 12, 'day': 25}, ('2025-12-25', '2025-12-25')),
            ({'type': 'date', 'month': 11, 'day': 18, 'year': 2025}, ('2025-11-18', '2025-11-18')),
            ({'type': 'date', 'month': 2, 'day': 29}, ('2024-02-29', '2024-02-29')),
            ({'type': 'month', 'month': 3}, ('2026-03-01', '2026-03-31')),
            ({'type': 'month', 'month': 2, 'year': 2024}, ('2024-02-01', '2024-02-29')),
            ({'type': 'month', 'month': 12}, ('2026-12-01', '2026-12-07')),
            ({'type': 'year', 'year': 2025}, ('2025-01-01', '2025-12-31')),
            ({'type': 'year', 'year': 2026}, ('2026-01-01', '2026-12-07')),
            ({'type': 'year_to_date'}, ('2026-01-01', '2026-12-07')),
            ({'type': 'range', 'start': {'month': 10, 'day': 1}, 'end': {'month': 10, 'day': 15}},
             ('2026-10-01', '2026-10-15')),
            ({'type': 'range', 'start': {'month': 12, 'day': 20}, 'end': {'month': 1, 'day': 10}},
             ('2025-12-20', '2026-01-10')),
            ({'type': 'last_n', 'n': 7, 'unit': 'day'}, ('2026-12-01', '2026-12-07')),
            ({'type': 'last_n', 'n': 2, 'unit': 'week'}, ('2026-11-24', '2026-12-07')),
            ({'type': 'last_n', 'n': 3, 'unit': 'month'}, ('2026-09-01', '2026-11-30')),
            ({'type': 'same_days_last_month'}, ('2026-11-01', '2026-11-07')),
        ]
        for spec, expected in cases:
            with self.subTest(spec=spec):
                self.assertEqual(bounds(spec), expected)

    def test_same_days_last_month_stops_at_the_shorter_month_end(self):
        self.assertEqual(bounds({'type': 'same_days_last_month'}, date(2026, 3, 31)), ('2026-02-01', '2026-02-28'))

    def test_unusable_periods_are_rejected_before_any_calculation(self):
        cases = [
            ({'type': 'unspecified'}, 'Hangi dönemi'),
            ({'type': 'date', 'month': 2, 'day': 31, 'year': 2026}, 'Geçersiz tarih'),
            ({'type': 'year', 'year': 2027}, 'henüz gelmedi'),
            ({'type': 'month', 'month': 13}, "'month'"),
            ({'type': 'relative_month', 'months_ago': True}, "'months_ago'"),
            ({'type': 'relative_day', 'days_ago': -1}, "'days_ago'"),
            ({'type': 'last_n', 'n': 3, 'unit': 'year'}, "'unit'"),
            ({'type': 'range', 'start': {'month': 10, 'day': 15, 'year': 2026},
              'end': {'month': 10, 'day': 1, 'year': 2026}}, 'başlangıç'),
            ({'type': 'next_week'}, 'Dönem anlaşılamadı'),
            ('last_month', 'Dönem anlaşılamadı'),
        ]
        for spec, message in cases:
            with self.subTest(spec=spec), self.assertRaises(PeriodError) as caught:
                resolve_period_spec(spec, TODAY)
            self.assertIn(message, str(caught.exception))

    def test_reference_date_must_be_a_plain_date(self):
        with self.assertRaises(ValueError):
            resolve_period_spec({'type': 'year_to_date'}, '2026-12-07')

    def test_complete_month_detection(self):
        self.assertTrue(is_complete_month(date(2026, 11, 1), date(2026, 11, 30)))
        self.assertFalse(is_complete_month(date(2026, 12, 1), date(2026, 12, 7)))
        self.assertFalse(is_complete_month(date(2026, 10, 1), date(2026, 11, 30)))


class AlignPeriodYearsTests(unittest.TestCase):
    def test_years_the_question_never_mentions_are_removed(self):
        invented = {'type': 'range', 'start': {'month': 10, 'day': 1, 'year': 2023},
                    'end': {'month': 10, 'day': 15, 'year': 2023}}
        aligned = align_period_years('1-15 Ekim arası kaç ürün sattım?', invented)
        self.assertEqual(aligned, {'type': 'range', 'start': {'month': 10, 'day': 1},
                                   'end': {'month': 10, 'day': 15}})
        self.assertEqual(invented['start']['year'], 2023)  # modelin cevabı değişmez
        self.assertEqual(bounds(aligned), ('2026-10-01', '2026-10-15'))

    def test_a_month_form_takes_the_year_the_model_wrote_inside_start(self):
        """18 Aralık deneme sayfası: 'Mart 2025' ay formunda yıl start'ın içinde geldi, Mart 2026 okunuyordu."""
        spec = {'type': 'month', 'month': 3, 'start': {'month': 3, 'day': 1, 'year': 2025}}
        aligned = align_period_years("Mart 2025'te kaç sipariş aldım?", spec)
        self.assertEqual(bounds(aligned), ('2025-03-01', '2025-03-31'))

    def test_a_single_asked_year_is_placed_when_the_model_drops_it(self):
        cases = [
            ('Mart 2025te kaç sipariş aldım?', {'type': 'month', 'month': 3},
             {'type': 'month', 'month': 3, 'year': 2025}),
            ('18 Kasım 2025 satışım?', {'type': 'date', 'month': 11, 'day': 18},
             {'type': 'date', 'month': 11, 'day': 18, 'year': 2025}),
            ('2024 yılında ne sattım?', {'type': 'year', 'year': 2023}, {'type': 'year', 'year': 2024}),
            ('1-15 Ekim 2025 arası', {'type': 'range', 'start': {'month': 10, 'day': 1}, 'end': {'month': 10, 'day': 15}},
             {'type': 'range', 'start': {'month': 10, 'day': 1}, 'end': {'month': 10, 'day': 15, 'year': 2025}}),
        ]
        for question, spec, expected in cases:
            with self.subTest(question=question):
                self.assertEqual(align_period_years(question, spec), expected)

    def test_matching_years_and_yearless_questions_are_left_alone(self):
        spec = {'type': 'range', 'start': {'month': 12, 'day': 20, 'year': 2025},
                'end': {'month': 1, 'day': 10, 'year': 2026}}
        self.assertEqual(align_period_years('20 Aralık 2025 - 10 Ocak 2026 arası', spec), spec)
        self.assertEqual(align_period_years('Geçen ay ne sattım?', {'type': 'relative_month', 'months_ago': 1}),
                         {'type': 'relative_month', 'months_ago': 1})
        self.assertEqual(align_period_years('2025 nasıldı?', {'type': 'unspecified'}), {'type': 'unspecified'})

    def test_year_type_without_a_year_in_the_question_asks_the_user(self):
        with self.assertRaises(PeriodError):
            align_period_years('Bu yıl ne sattım?', {'type': 'year', 'year': 2023})

    def test_every_asked_year_must_end_up_in_some_period(self):
        unused = [
            ('2025 yılının son 3 ayı', [{'type': 'last_n', 'n': 3, 'unit': 'month'}]),
            ('Mart 2024 ile Mart 2025', [{'type': 'month', 'month': 3}]),
        ]
        for question, specs in unused:
            aligned = [align_period_years(question, spec) for spec in specs]
            with self.subTest(question=question), self.assertRaises(PeriodError):
                ensure_question_years_used(question, aligned)
        ensure_question_years_used('Geçen ay satış ve 2025 kârı', [
            {'type': 'relative_month', 'months_ago': 1}, {'type': 'year', 'year': 2025}])



class QuestionMonthTests(unittest.TestCase):
    def test_month_names_with_suffixes_and_capitals_are_found(self):
        self.assertEqual(question_months("EKİM satışım Eylül'e göre, Şubat'ta ve aralıkta?"), {10, 9, 2, 12})
        self.assertEqual(question_months('Geçen ay ne kadar sattım?'), set())

    def test_each_named_month_must_appear_in_a_form(self):
        ensure_question_months_used('1-15 Ekim arası', [{'type': 'range', 'start': {'month': 10, 'day': 1},
                                                        'end': {'month': 10, 'day': 15}}])
        ensure_question_months_used('Kasım-Ocak arası', [{'type': 'range', 'start': {'month': 11, 'day': 1},
                                                         'end': {'month': 1, 'day': 31}}])
        ensure_question_months_used('Geçen ay', [{'type': 'relative_month', 'months_ago': 1}])
        with self.assertRaises(PeriodError):
            ensure_question_months_used('Ekim ile Eylül', [{'type': 'relative_month', 'months_ago': 0},
                                                          {'type': 'month', 'month': 9}])


if __name__ == '__main__':
    unittest.main()
