"""v2 sözleşmesi, 2. adım: sonuç durumu (state), kapsam (coverage) ve zarf durumu.

Altın örnekler gerçek motordan geçer (eval verisi, bugün = 8 Aralık 2026; dosya 1 Haziran – 8 Aralık, Ağustos'ta
kayıt yok). Model çağrılmaz: sahte transport sabit araç çağrısı döndürür. Kararlar: learning/V2_GECIS_PLANI.md 3b.
"""
import copy
import json
import tempfile
import unittest
from pathlib import Path

from pydantic import ValidationError

from eval import data
from src import sales_tools as tools
from src.contracts_v2 import AnswerResponse, Coverage, Result, envelope_status
from src.importing import ImportConfig

TODAY_ANKARA = {'metric': 'sales', 'period': {'type': 'relative_day', 'days_ago': 0}, 'filters': {'region': ['Ankara']}}
MONTHLY_VS_2025 = {'metric': 'sales', 'period': {'type': 'year_to_date'}, 'group_by': 'month',
                   'compare_to': {'type': 'year', 'year': 2025}}
JUNE_VS_MAY = {'metric': 'sales', 'period': {'type': 'month', 'month': 6}, 'compare_to': {'type': 'month', 'month': 5}}
NOVEMBER = {'metric': 'sales', 'period': {'type': 'month', 'month': 11}}
GOLDEN = [
    # (ad, soru, kâr sütunu var mı, çağrılar, zarf, [(durum, neden)])
    ('ok', "Kasım'da ne kadar sattım?", True, [NOVEMBER], 'answered', [('ok', None)]),
    ('clipped', 'Son 12 ayda ne kadar sattım?', True,
     [{'metric': 'sales', 'period': {'type': 'last_n', 'n': 12, 'unit': 'month'}}], 'answered', [('ok', None)]),
    ('months_without_records', 'Son 6 ayda ne kadar kâr ettim?', True,
     [{'metric': 'profit', 'period': {'type': 'last_n', 'n': 6, 'unit': 'month'}}], 'answered', [('ok', None)]),
    ('no_records', "Bugün Ankara'da ne sattım?", True, [TODAY_ANKARA], 'answered', [('no_records', None)]),
    ('outside_file', "2025'te ne kadar sattım?", True, [{'metric': 'sales', 'period': {'type': 'year', 'year': 2025}}],
     'not_answered', [('outside_file', None)]),
    ('not_implemented', 'Bu yılın aylık satışını 2025 ile karşılaştır', True, [MONTHLY_VS_2025],
     'not_answered', [('unsupported', 'not_implemented')]),
    ('missing_field', "Kasım'da ne kadar kâr ettim?", False, [{'metric': 'profit', 'period': {'type': 'month', 'month': 11}}],
     'not_answered', [('unsupported', 'missing_field')]),
    ('compare_outside', "Haziran'ı Mayıs'a göre karşılaştır", True, [JUNE_VS_MAY],
     'not_answered', [('insufficient_data', None)]),
    ('compare_gap', 'Son 3 ayı Haziran-Ağustos ile karşılaştır', True,
     [{'metric': 'sales', 'period': {'type': 'last_n', 'n': 3, 'unit': 'month'},
       'compare_to': {'type': 'range', 'start': {'month': 6, 'day': 1}, 'end': {'month': 8, 'day': 31}}}],
     'not_answered', [('insufficient_data', None)]),
    ('compare_ok', "Kasım'ı Ekim'e göre karşılaştır", True,
     [{**NOVEMBER, 'compare_to': {'type': 'month', 'month': 10}}], 'answered', [('ok', None)]),
    ('clarify_period', 'Ne kadar sattım?', True, [{'metric': 'sales', 'period': {'type': 'unspecified'}}],
     'needs_clarification', []),
    ('clarify_filter', "Kasım'da Trabzon'da ne sattım?", True, [{**NOVEMBER, 'filters': {'region': ['Trabzon']}}],
     'needs_clarification', []),
    ('multi_ok_no_records', "Kasım'da ve bugün Ankara'da ne sattım?", True, [NOVEMBER, TODAY_ANKARA],
     'answered', [('ok', None), ('no_records', None)]),
    ('multi_ok_insufficient', "Kasım satışım ve Haziran'ın Mayıs'a göre farkı", True, [NOVEMBER, JUNE_VS_MAY],
     'partial', [('ok', None), ('insufficient_data', None)]),
    ('multi_outside_unsupported', '2025 satışım ve aylık satışın 2025 ile kıyası', True,
     [{'metric': 'sales', 'period': {'type': 'year', 'year': 2025}}, MONTHLY_VS_2025],
     'not_answered', [('outside_file', None), ('unsupported', 'not_implemented')]),
]


def fake(calls):
    def transport(payload):
        return {'choices': [{'finish_reason': 'tool_calls', 'message': {'content': '', 'tool_calls': [
            {'function': {'name': 'query', 'arguments': json.dumps(call)}} for call in calls]}}]}
    return transport


class GoldenAnswerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        cls.path = data.write_dataset(Path(cls.dir.name) / 'eval_data.csv')
        mapping = dict(data.COLUMNS)
        cls.configs = {
            True: ImportConfig(mapping=mapping, mapping_reviewed=True, currency='TRY', allow_returns=True),
            False: ImportConfig(mapping={k: v for k, v in mapping.items() if k != 'profit'}, mapping_reviewed=True,
                                currency='TRY', allow_returns=True),
        }
        cls.answers = {name: tools.answer_with_tools(question, cls.path, cls.configs[profit], data.TODAY,
                                                     transport=fake(calls))
                       for name, question, profit, calls, *_ in GOLDEN}

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def test_states_and_envelope_status(self):
        for name, _question, _profit, _calls, status, states in GOLDEN:
            with self.subTest(name=name):
                answer = self.answers[name]
                self.assertNotIn('v2_error', answer)
                v2 = answer['v2']
                self.assertEqual(v2['status'], status)
                self.assertEqual([(r['state'], r.get('reason')) for r in v2['results']], states)
                AnswerResponse.model_validate(v2)  # yayımlanan sözlük yeniden doğrulanır

    def test_old_status_field_is_unchanged(self):
        # Eski 'status' alanı aynı kalır (geriye uyum); metin 2b'den beri v2 durumundan yazılır.
        self.assertEqual(self.answers['multi_ok_no_records']['status'], 'partial')
        self.assertEqual(self.answers['compare_outside']['status'], 'ok')

    def test_texts_follow_the_state(self):
        text = {name: answer['text'] for name, answer in self.answers.items()}
        self.assertTrue(text['outside_file'].startswith('Ocak – Aralık 2025 dosyanın kapsamı dışında: dosyandaki '
                                                        'kayıtlar 1 Haziran 2026 ile 8 Aralık 2026 arasında.'))
        self.assertIn('Dosyadaki son tam ay Kasım 2026', text['outside_file'])
        self.assertEqual(text['no_records'], 'Filtre: Bölge = Ankara\n8 Aralık 2026 için dosyada kayıt yok. '
                                             'Bu seçimle son kayıt 7 Aralık 2026.')
        self.assertIn('Not: Dosyan 1 Haziran 2026 tarihinde başlıyor; bu sonuç Haziran – Kasım 2026 dönemini '
                      'kapsıyor.', text['clipped'])
        self.assertIn('⚠ Dikkat: Ağustos 2026 için dosyada hiç kayıt yok.', text['clipped'])
        self.assertNotIn('Aralık 2025', text['clipped'].split('Dayanak')[0].split('\n', 1)[1])
        self.assertTrue(text['compare_outside'].startswith('⚠ Haziran 2026 ile Mayıs 2026 karşılaştırılamıyor: '
                                                           'Mayıs 2026 dosyanın kapsamı dışında'))
        self.assertIn('67.990 TL', text['compare_outside'])  # dönemin kendi rakamı gösterilir
        self.assertIn('Karşılaştırma (Satış tutarı)', text['compare_ok'])  # tam dönemler eskisi gibi

    def test_partial_or_unanswered_answers_are_not_summarised(self):
        calls = []

        def counting(payload):
            calls.append(payload)
            return fake([NOVEMBER, JUNE_VS_MAY])(payload)
        answer = tools.answer_with_tools('soru', self.path, self.configs[True], data.TODAY, transport=counting,
                                         summarize=True)
        self.assertEqual(answer['v2']['status'], 'partial')
        self.assertEqual(len(calls), 1)  # yalnızca araç seçimi; özet istenmedi
        self.assertNotIn('summary', answer)

    def test_outside_file_months_and_months_without_records_are_separate(self):
        coverage = self.answers['clipped']['v2']['results'][0]['coverage']
        self.assertTrue(coverage['clipped_to_file'])
        self.assertEqual(coverage['months_outside_file'],
                         ['2025-12', '2026-01', '2026-02', '2026-03', '2026-04', '2026-05'])
        self.assertEqual(coverage['months_without_records'], ['2026-08'])
        self.assertEqual(coverage['file'], {'start': '2026-06-01', 'end': '2026-12-08'})

    def test_comparison_window_with_a_gap_is_insufficient(self):
        result = self.answers['compare_gap']['v2']['results'][0]
        self.assertEqual(result['compare_coverage']['months_without_records'], ['2026-08'])
        self.assertEqual(result['coverage']['months_without_records'], [])
        # 2b: eksik ayla kıyasta sahte fark ("84.370 TL arttı, %61,05") artık verilmez.
        text = self.answers['compare_gap']['text']
        self.assertNotIn('84.370', text)
        self.assertNotIn('%61', text)
        self.assertIn('Ağustos 2026 için dosyada hiç kayıt yok', text)
        self.assertIn('222.560 TL', text)

    def test_clarification_topics(self):
        self.assertEqual(self.answers['clarify_period']['v2']['clarification']['missing'], 'period')
        self.assertEqual(self.answers['clarify_filter']['v2']['clarification']['missing'], 'filter')
        self.assertEqual(self.answers['clarify_filter']['v2']['results'], [])

    def test_no_records_counts_filtered_rows_of_the_period(self):
        self.assertEqual(self.answers['no_records']['results'][0]['records_in_period'], 0)
        self.assertGreater(self.answers['ok']['results'][0]['records_in_period'], 0)


class EnvelopeRuleTests(unittest.TestCase):
    TABLE = {(): 'needs_clarification', ('ok',): 'answered', ('no_records',): 'answered',
             ('outside_file',): 'not_answered', ('unsupported',): 'not_answered',
             ('insufficient_data',): 'not_answered', ('ok', 'no_records'): 'answered',
             ('ok', 'insufficient_data'): 'partial', ('no_records', 'outside_file'): 'partial',
             ('outside_file', 'unsupported'): 'not_answered', ('ok', 'ok', 'unsupported'): 'partial'}

    def test_every_combination(self):
        for states, want in self.TABLE.items():
            with self.subTest(states=states):
                self.assertEqual(envelope_status(list(states)), want)


SPAN = {'start': '2026-06-01', 'end': '2026-12-08'}
COVERAGE = {'requested': {'start': '2026-11-01', 'end': '2026-11-30'}, 'file': SPAN, 'overlaps_file': True,
            'clipped_to_file': False, 'months_outside_file': [], 'months_without_records': []}
RESULT = {'state': 'ok', 'request': {'metric': 'sales', 'period': {'type': 'month', 'month': 11}},
          'coverage': COVERAGE}
ENVELOPE = {'schema_version': 2, 'question': "Kasım'da ne kadar sattım?", 'status': 'answered',
            'clarification': None, 'results': [RESULT]}


def changed(base, path, value):
    item = copy.deepcopy(base)
    target = item
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    return item


class ContractRejectionTests(unittest.TestCase):
    def test_valid_envelope_round_trips(self):
        model = AnswerResponse.model_validate(ENVELOPE)
        self.assertEqual(model.model_dump(mode='json', exclude_unset=True), ENVELOPE)

    def test_inconsistent_envelopes_are_rejected(self):
        bad = {
            'v1 sürümü': changed(ENVELOPE, ['schema_version'], 1),
            'durum sonuçlardan türemiyor': changed(ENVELOPE, ['status'], 'partial'),
            'netleştirme mesajsız': changed(changed(ENVELOPE, ['results'], []), ['status'], 'needs_clarification'),
            'nedeni olmayan unsupported': changed(changed(ENVELOPE, ['results', 0, 'state'], 'unsupported'),
                                                  ['status'], 'not_answered'),
            'ok için neden': changed(ENVELOPE, ['results', 0, 'reason'], 'missing_field'),
            'kıyassız insufficient': changed(changed(ENVELOPE, ['results', 0, 'state'], 'insufficient_data'),
                                             ['status'], 'not_answered'),
            'dosya içindeyken outside_file': changed(changed(ENVELOPE, ['results', 0, 'state'], 'outside_file'),
                                                    ['status'], 'not_answered'),
        }
        for why, envelope in bad.items():
            with self.subTest(why=why), self.assertRaises(ValidationError):
                AnswerResponse.model_validate(envelope)

    def test_inconsistent_coverage_is_rejected(self):
        bad = {
            'kesişme yanlış': changed(COVERAGE, ['overlaps_file'], False),
            'kırpma yanlış': changed(COVERAGE, ['clipped_to_file'], True),
            'dönem dışı ay': changed(COVERAGE, ['months_without_records'], ['2026-08']),
            'dosya içi ay dosya dışı denmiş': changed(changed(COVERAGE, ['requested', 'start'], '2026-08-01'),
                                                      ['months_outside_file'], ['2026-08']),
            'iki listede aynı ay': changed(changed(changed(COVERAGE, ['requested', 'start'], '2026-05-01'),
                                                   ['months_outside_file'], ['2026-05']),
                                           ['months_without_records'], ['2026-05']),
        }
        for why, coverage in bad.items():
            with self.subTest(why=why), self.assertRaises(ValidationError):
                Coverage.model_validate(coverage)

    def test_ok_comparison_cannot_hide_a_gap(self):
        gap = {**COVERAGE, 'requested': {'start': '2026-08-01', 'end': '2026-08-31'},
               'months_without_records': ['2026-08']}
        result = {**RESULT, 'request': {**RESULT['request'], 'compare_to': {'type': 'month', 'month': 8}},
                  'compare_coverage': gap}
        with self.assertRaises(ValidationError):
            Result.model_validate(result)
        Result.model_validate({**result, 'state': 'insufficient_data'})


if __name__ == '__main__':
    unittest.main()
