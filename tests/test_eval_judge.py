"""eval/judge.py: kalite yargıcı (altın cevap kalıbı, 6 ölçüt, 0-6). Model çağrılmaz; sahte send kullanılır."""
import json
import unittest

from eval.__main__ import _html
from eval.judge import CRITERIA, MAX_SCORE, build_judge_payload, judge, judged_part, parse_verdict, quality_stats


def reply(content, finish='stop'):
    return {'choices': [{'finish_reason': finish, 'message': {'content': content}}]}


FULL = {'gerekce': 'Sorulanı veriyor, zararı not ediyor; düğme yok.', 'soru': 1, 'anlam': 1, 'not': 1, 'dugme': 0,
        'acik': 1, 'sade': 1}


class JudgedPartTests(unittest.TestCase):
    def test_only_the_summary_is_judged_when_it_passed(self):
        text = 'Kısa özet.\n\nAyrıntılar:\nUzun şablon, Sonraki adım: tabloyu göstereyim mi?'
        self.assertEqual(judged_part(text, {'status': 'ok', 'text': 'Kısa özet.'}), 'Kısa özet.')

    def test_template_is_judged_without_a_summary(self):
        text = '2025 için kayıt yok.'
        self.assertEqual(judged_part(text, None), text)
        self.assertEqual(judged_part(text, {'status': 'rejected', 'text': ''}), text)


class ParseVerdictTests(unittest.TestCase):
    def test_reads_scores_and_total(self):
        verdict = parse_verdict(reply('```json\n' + json.dumps(FULL, ensure_ascii=False) + '\n```'))
        self.assertEqual(verdict['status'], 'ok')
        self.assertEqual(verdict['total'], 5)
        self.assertEqual(verdict['scores']['dugme'], 0)
        self.assertIn('zararı', verdict['note'])

    def test_booleans_count_as_scores(self):
        data = {**FULL, 'soru': True, 'anlam': False}
        self.assertEqual(parse_verdict(reply(json.dumps(data)))['scores']['anlam'], 0)

    def test_missing_or_out_of_range_scores_are_errors(self):
        for bad in ({k: v for k, v in FULL.items() if k != 'sade'}, {**FULL, 'soru': 3}):
            self.assertEqual(parse_verdict(reply(json.dumps(bad)))['status'], 'error')
        self.assertEqual(parse_verdict(reply('puan veremem'))['status'], 'error')
        self.assertEqual(parse_verdict({'error': {'message': 'x'}})['status'], 'error')


class JudgeTests(unittest.TestCase):
    def test_sends_question_and_judged_part_without_reasoning(self):
        sent = []
        verdict = judge('7 gün önce ne sattım?', 'Özet.\n\nAyrıntılar:\nŞablon', {'status': 'ok', 'text': 'Özet.'},
                        send=lambda payload: sent.append(payload) or reply(json.dumps(FULL)))
        self.assertEqual(verdict['total'], 5)
        user = sent[0]['messages'][-1]['content']
        self.assertIn('7 gün önce ne sattım?', user)
        self.assertNotIn('Şablon', user)
        self.assertEqual(sent[0]['reasoning'], {'enabled': False})
        self.assertNotIn('tools', sent[0])

    def test_connection_error_is_reported_not_raised(self):
        def broken(payload):
            raise RuntimeError('Cannot reach OpenRouter')
        self.assertEqual(judge('soru', 'cevap', send=broken)['status'], 'error')

    def test_criteria_follow_the_golden_template(self):
        self.assertEqual(list(CRITERIA), ['soru', 'anlam', 'not', 'dugme', 'acik', 'sade'])
        self.assertEqual(MAX_SCORE, 6)
        old_style = {'soru': 1, 'anlam': 1, 'one_cikan': 1, 'guncel': 1, 'sonraki': 1, 'acik': 1}  # eski ölçütler
        self.assertEqual(parse_verdict(reply(json.dumps(old_style)))['status'], 'error')

    def test_judge_sees_buttons_and_chart(self):
        sent = []
        judge('Geçen ay en çok satan 5 ürün?', "Kasım'da en çok satan 5 ürününüz:\n1. Vazo 10 TL",
              send=lambda payload: sent.append(payload) or reply(json.dumps(FULL)),
              buttons=['Tüm ürünleri göster', 'Zarar eden ürünleri göster'], chart={'type': 'hbar', 'figures': []})
        user = sent[0]['messages'][-1]['content']
        self.assertIn('Düğmeler: Tüm ürünleri göster · Zarar eden ürünleri göster', user)
        self.assertIn('Grafik: yatay çubuk', user)

    def test_old_path_shows_no_buttons(self):
        sent = []
        judge('soru', 'cevap', send=lambda payload: sent.append(payload) or reply(json.dumps(FULL)))
        self.assertIn('Düğmeler: yok\nGrafik: yok', sent[0]['messages'][-1]['content'])

    def test_prompt_lists_every_criterion(self):
        prompt = build_judge_payload('soru', 'cevap')['messages'][0]['content']
        for key in CRITERIA:
            self.assertIn(f'"{key}"', prompt)


class QualityReportTests(unittest.TestCase):
    rows = [
        {'id': 1, 'group': 'Dönem', 'quality': {'status': 'ok', 'total': 5, 'note': 'iyi',
                                                'scores': {**{k: 1 for k in CRITERIA}, 'dugme': 0}}},
        {'id': 2, 'group': 'Dönem', 'quality': {'status': 'ok', 'total': 0, 'note': 'yalnızca tutar',
                                                'scores': {k: 0 for k in CRITERIA}}},
        {'id': 3, 'group': 'Davranış', 'quality': None},
        {'id': 4, 'group': 'Oran', 'quality': {'status': 'error', 'note': 'yargıca ulaşılamadı'}},
    ]

    def test_stats(self):
        stats = quality_stats(self.rows)
        self.assertEqual((stats['judged'], stats['average'], stats['errors']), (2, 2.5, 1))
        self.assertEqual(stats['criteria']['soru'], 1)
        self.assertEqual(stats['groups'], {'Dönem': 2.5})

    def test_html_has_quality_column_and_low_quality_filter(self):
        rows = [{**row, 'question': 'soru', 'passed': True, 'problems': [], 'text': 'cevap', 'expected_call': '',
                 'model_call': '', 'expected_value': '', 'actual_value': ''} for row in self.rows]
        summary = {'started': 'x', 'model': 'm', 'commit': 'c', 'passed': 4, 'total': 4, 'requests': 0, 'cost': 0,
                   'providers': [], 'seconds': 0, 'groups': {'Dönem': {'passed': 2, 'total': 2}},
                   'quality': {**quality_stats(rows), 'cost': 0}}
        page = _html(summary, rows)
        self.assertIn('<th>Kalite</th>', page)
        self.assertIn('Kalite: <b>2.5/6</b>', page)
        self.assertEqual(page.count('low-quality"'), 1)  # yalnızca 0/6 alan satır
        self.assertIn('— (puanlanmadı)', page)


if __name__ == '__main__':
    unittest.main()
