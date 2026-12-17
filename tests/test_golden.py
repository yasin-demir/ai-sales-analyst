"""Altın cevap ölçütleri (eval/golden.py): dosya okunuyor mu, altın cevaplar kendi ölçütlerini geçiyor mu?

Altın cevap kendi listesinden geçemiyorsa ölçüt yanlış yazılmıştır: kod hiçbir zaman ulaşamayacağı bir hedefe
çalışmasın.
"""
import unittest

from eval.golden import CALLS, golden_cases, problems


class GoldenFileTests(unittest.TestCase):
    def test_every_case_is_read_and_has_a_call(self):
        cases = golden_cases()
        self.assertEqual(len(cases), 5)
        self.assertEqual({case['id'] for case in cases}, set(CALLS))
        self.assertTrue(all(case['must'] for case in cases))

    def test_every_case_names_a_chart_and_buttons(self):
        for case in golden_cases():
            with self.subTest(case=case['id']):
                self.assertTrue(case['chart'])
                self.assertTrue(1 <= len(case['buttons']) <= 2)

    def test_golden_answers_pass_their_own_checks(self):
        for case in golden_cases():
            with self.subTest(case=case['id']):
                self.assertEqual(problems(case['answer'], case), [])


class CommonRuleTests(unittest.TestCase):
    CASE = {'must': ['80.070 TL'], 'banned': ['%79']}

    def test_old_template_leftovers_are_caught(self):
        text = ('2026-11-01 – 2026-11-30 arasında 80.070 TL.\n\nDayanak: dosya.\n───\nAnaliz:\n'
                'Sonraki adım: göstereyim mi?\nŞunu da sorabilirsin: “x”')
        self.assertEqual(problems(text, self.CASE), [
            'yasak: ISO tarih', 'yasak: "Dayanak:" paragrafı', 'yasak: tablo çizgisi', 'yasak: eski bölüm başlığı',
            'yasak: "Sonraki adım" teklifi', 'yasak: öneri sorusu (karar 7)',
            'satır sınırı: 6 satır metin (en fazla 4)'])

    def test_missing_banned_repeated_and_bare_percent(self):
        text = 'Satış %79 düştü.\n⚠ Zarar.\n⚠ Zarar.'
        self.assertEqual(problems(text, self.CASE), [
            'eksik: 80.070 TL', 'yasak: %79', 'tekrar eden satır: ⚠ Zarar.', 'tutarı yazılmamış değişim: Satış %79 düştü.'])

    def test_more_than_four_text_lines_fail_but_list_lines_do_not_count(self):
        listed = '80.070 TL sattınız:\n1. A 10 TL\n2. B 9 TL\n3. C 8 TL\nHaziran 1 TL · Temmuz 2 TL\nNot.'
        self.assertEqual(problems(listed, self.CASE), [])
        self.assertEqual(problems('80.070 TL.\nBir.\nİki.\nÜç.\nDört.', self.CASE),
                         ['satır sınırı: 5 satır metin (en fazla 4)'])

    def test_percent_with_amount_passes(self):
        self.assertEqual(problems('80.070 TL; Ekim\'e göre %31 artış (61.030 TL → 80.070 TL).', self.CASE), [])


if __name__ == '__main__':
    unittest.main()
