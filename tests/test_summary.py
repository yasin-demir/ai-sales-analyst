"""P3b kısa model özeti ve sayı bekçisi. Model çağrılmaz: sahte transport sırayla hazır cevaplar verir.

Dosya test_insights ile aynı (Kasım 4.000 TL, Ekim 2.500 TL, fark 1.500 TL, %60,00).
"""
from contextlib import redirect_stdout
from datetime import date
from decimal import Decimal
from io import StringIO
import os
import unittest
from unittest.mock import patch

from src.cli import main as cli_main
from src.llm_openrouter import build_payload
from src.sales_tools import answer_with_tools, tool_conversation
from src.summary import (DETAILS_HEADING, MAX_CHARS, model_material, number_value, summarize, summary_enabled,
                         unknown_numbers)
from test_insights import _InsightFile, model_reply, month

TODAY = date(2026, 12, 8)
COMPARE = {'metric': 'sales', 'period': month(11), 'compare_to': month(10)}
GOOD = "Kasım 2026'da satışın 4.000 TL ile Ekim'e göre 1.500 TL (%60) arttı; artış en çok Ev kategorisinden geldi."


def text_reply(content, finish_reason='stop'):
    return {'choices': [{'finish_reason': finish_reason, 'message': {'content': content}}]}


class Recorder:
    """Sırayla cevap veren sahte transport; gönderilen yükleri saklar."""

    def __init__(self, *replies):
        self.replies, self.payloads = list(replies), []

    def __call__(self, payload):
        self.payloads.append(payload)
        return self.replies.pop(0)


class NumberGuardTests(unittest.TestCase):
    def test_turkish_numbers_are_read_as_values(self):
        self.assertEqual(number_value('1.500'), Decimal(1500))
        self.assertEqual(number_value('1.234.567,89'), Decimal('1234567.89'))
        self.assertEqual(number_value('60,00'), Decimal(60))
        self.assertEqual(number_value('2026'), Decimal(2026))

    def test_same_value_in_another_format_passes(self):
        source = 'Fark: 1.500 TL arttı (%60,00). Kasım 2026: 4.000 TL.'
        self.assertEqual(unknown_numbers('1500 TL arttı, %60, 4.000 TL, 2026', source), [])

    def test_new_or_rounded_numbers_are_caught(self):
        source = 'Kasım: 4.000 TL; Ekim: 2.500 TL. Fark: 1.500 TL (%60,00).'
        self.assertEqual(unknown_numbers('Satış 1,6 katına çıktı.', source), ['1,6'])   # model kendisi böldü
        self.assertEqual(unknown_numbers('Satış %59,9 arttı.', source), ['59,9'])       # yuvarlama/uydurma
        self.assertEqual(unknown_numbers('Toplam 6.500 TL.', source), ['6.500'])        # iki ayı kendisi topladı

    def test_question_numbers_are_allowed(self):
        self.assertEqual(unknown_numbers('İlk 3 ürün', 'Masa 2.000 TL', 'En çok satan 3 ürün'), [])

    def test_basis_paragraphs_do_not_go_to_the_model(self):
        text = 'Kasım: 4.000 TL.\n\nDayanak: sales.csv dosyasındaki “sales” sütununu topladım.\n\nYorum: tek gün.'
        self.assertEqual(model_material(text), 'Kasım: 4.000 TL.\n\nYorum: tek gün.')


class SummarizeTests(unittest.TestCase):
    TEXT = 'Kasım: 4.000 TL; Ekim: 2.500 TL. Fark: 1.500 TL arttı (%60,00).\n\nDayanak: sales.csv dosyası.'

    def run_summary(self, reply):
        return summarize('Kasım satışım Ekim\'e göre nasıl?', self.TEXT, transport=Recorder(reply))

    def test_good_summary_passes_and_spaces_are_normalised(self):
        # 'katkı' bir oran kelimesi değil: kesir/kat kuralına takılmamalı.
        result = self.run_summary(text_reply('Kasım satışı 4.000 TL.\n\nEkim\'e göre 1.500 TL arttı, en büyük katkı Ev.'))
        text = "Kasım satışı 4.000 TL. Ekim'e göre 1.500 TL arttı, en büyük katkı Ev."
        self.assertEqual(result, {'status': 'ok', 'text': text, 'reason': '', 'draft': text})

    def test_payload_has_no_tools_and_no_file_details(self):
        model = Recorder(text_reply('Kasım satışı 4.000 TL.'))
        summarize('Kasım satışım?', self.TEXT, transport=model)
        payload = model.payloads[0]
        self.assertNotIn('tools', payload)
        self.assertNotIn('tool_choice', payload)
        self.assertTrue(payload['provider']['zdr'])                  # özet de yalnızca ZDR sağlayıcılara
        self.assertEqual(payload['reasoning'], {'enabled': False})   # düşünme açıkken özetler kesiliyordu
        user = payload['messages'][-1]['content']
        self.assertIn('4.000 TL', user)
        self.assertNotIn('sales.csv', user)
        self.assertNotIn('Dayanak', user)

    def test_rejections_fall_back_without_text(self):
        cases = {
            'unknown_numbers: 1,6': text_reply('Satış 1,6 katına çıktı.'),
            'scale_word': text_reply('Satış 4 bin TL.'),
            'word_ratio: dörtte birinden': text_reply('Kasım satışın dörtte birinden fazlası.'),
            'word_ratio: katına': text_reply('Satış iki katına çıktı.'),
            'word_ratio: yarısı': text_reply('Satışın yarısı Ev kategorisinden.'),
            'too_long': text_reply('Kasım satışı 4.000 TL. ' * (MAX_CHARS // 20)),
            'incomplete': text_reply('Kasım satışı', finish_reason='length'),
            'not_text': {'choices': [{'finish_reason': 'stop', 'message': {'content': '', 'tool_calls': [{}]}}]},
            'empty': text_reply('  '),
            'model_error': {'error': {'code': 502}},
        }
        for reason, reply in cases.items():
            with self.subTest(reason):
                result = self.run_summary(reply)
                self.assertEqual((result['status'], result['text'], result['reason']), ('rejected', '', reason))
        # Reddedilen metin yalnızca incelemek için saklanır (eval raporu); kullanıcıya gösterilen 'text' boş.
        self.assertEqual(self.run_summary(cases['unknown_numbers: 1,6'])['draft'], 'Satış 1,6 katına çıktı.')
        self.assertEqual(self.run_summary(cases['incomplete'])['draft'], 'Kasım satışı')

    def test_eval_report_marks_the_unknown_number(self):
        from eval.__main__ import _html, _summary_cell
        from html import escape
        rejected = {'status': 'rejected', 'text': '', 'reason': 'unknown_numbers: 27',
                    'draft': "Ekim'in 27 günü 1.500 TL."}
        cell = _summary_cell(rejected, lambda text: escape(str(text)))
        self.assertIn('<mark>27</mark>', cell)
        self.assertIn('&#x27;', cell)                                   # kesme işaretindeki 27 işaretlenmez
        self.assertEqual(cell.count('<mark>'), 1)
        self.assertIn('tanınmayan rakam: 27', cell)
        row = {'id': 1, 'group': 'G', 'question': 'q', 'text': 't', 'problems': [], 'passed': True,
               'expected_call': '', 'model_call': '', 'expected_value': '', 'actual_value': '', 'summary': rejected}
        report = {'started': 's', 'model': 'm', 'commit': 'c', 'requests': 1, 'cost': 0, 'providers': [],
                  'seconds': 1, 'passed': 1, 'total': 1, 'groups': {'G': {'passed': 1, 'total': 1}},
                  'summaries': {'asked': 1, 'ok': 0, 'average_chars': 0, 'longest_chars': 0, 'failures': []}}
        page = _html(report, [row])
        self.assertIn('<th>Özet</th>', page)
        self.assertIn('summary-rejected', page)
        self.assertNotIn('<th>Özet</th>', _html({k: v for k, v in report.items() if k != 'summaries'}, [row]))

    def test_unreachable_model_is_an_error_not_a_crash(self):
        def down(payload):
            raise RuntimeError('Cannot reach OpenRouter')
        result = summarize('soru', self.TEXT, transport=down)
        self.assertEqual(result['status'], 'error')

    def test_tool_payload_still_has_tools(self):
        self.assertIn('tools', build_payload('system', 'soru', [{'type': 'function'}], 'm'))


class SummaryInAnswerTests(_InsightFile):
    def ask(self, *replies, summarize=True, **arguments):
        model = Recorder(model_reply(**(arguments or COMPARE)), *replies)
        return answer_with_tools("Kasım satışım Ekim'e göre nasıl?", self.path, self.config, TODAY,
                                 transport=model, summarize=summarize), model

    def test_summary_comes_first_and_details_stay(self):
        result, model = self.ask(text_reply(GOOD))
        self.assertEqual(len(model.payloads), 2)
        self.assertEqual(result['summary']['status'], 'ok')
        summary, details = result['text'].split(f'\n\n{DETAILS_HEADING}\n')
        self.assertEqual(summary, GOOD)
        self.assertIn('Fark: 1.500 TL arttı (%60,00)', details)
        self.assertIn('Öne çıkanlar', details)
        sent = model.payloads[1]['messages'][-1]['content']
        self.assertIn('“Ev”', sent)                                 # içgörüler de modele gider
        self.assertNotIn('sales.csv', sent)

    def test_rejected_summary_shows_only_the_template(self):
        plain, _ = self.ask(summarize=False)
        result, _ = self.ask(text_reply('Satış 1,6 katına çıktı.'))
        self.assertEqual(result['summary']['status'], 'rejected')
        self.assertEqual(result['text'], plain['text'])

    def test_summary_is_off_by_default(self):
        result, model = self.ask(summarize=False)
        self.assertEqual(len(model.payloads), 1)
        self.assertNotIn('summary', result)

    def test_only_complete_answers_are_summarised(self):
        # İki dönemin aylık trendi henüz yok ('unavailable'): özet isteği gitmez.
        result, model = self.ask(metric='sales', period=month(11), compare_to=month(10), group_by='month')
        self.assertEqual(result['status'], 'unavailable')
        self.assertEqual(len(model.payloads), 1)

    def test_summary_does_not_enter_conversation_history(self):
        model = Recorder(model_reply(**COMPARE), text_reply(GOOD), model_reply(**{**COMPARE, 'metric': 'profit'}),
                         text_reply('Kâr 400 TL.'))
        answer = tool_conversation(self.path, self.config, TODAY, transport=model, summarize=True)
        answer("Kasım satışım Ekim'e göre nasıl?", {})
        answer('Bir de kârı', {})
        history = ' '.join(str(m.get('content')) for m in model.payloads[2]['messages'])
        self.assertNotIn('4.000', history)
        self.assertNotIn(GOOD, history)


class SummarySettingTests(_InsightFile):
    def test_setting_values(self):
        for value, expected in (('on', True), ('off', False), ('0', False), ('Kapalı', False), ('', True)):
            with self.subTest(value), patch.dict(os.environ, {'SALES_SUMMARY': value}), \
                    patch('src.summary.load_env_file'):
                self.assertEqual(summary_enabled(), expected)

    def cli(self, *extra, env='on'):
        mapping = self.path.with_name('mapping.json')
        self.config.save(mapping)
        stdout = StringIO()
        replies = [model_reply(**COMPARE), text_reply(GOOD)]
        with patch('src.sales_tools.send', side_effect=replies) as send, patch('src.summary.load_env_file'), \
                patch.dict(os.environ, {'SALES_SUMMARY': env}), redirect_stdout(stdout):
            code = cli_main(['ask-ai', str(self.path), '--config', str(mapping), '--reference-date', '2026-12-08',
                             '--tools', '--question', "Kasım satışım Ekim'e göre nasıl?", *extra])
        self.assertEqual(code, 0)
        return send.call_count, stdout.getvalue()

    def test_cli_shows_summary_by_default(self):
        # Ayar varsayılan açık. Bu soru yuvalı cevapla gösterildiği için model metin yazmaz (tek istek); özet yalnızca
        # yuvalı cevabın kapsamı dışındaki sorularda istenir.
        with patch('src.sales_tools.answer_with_tools', wraps=answer_with_tools) as spy:
            calls, text = self.cli()
        self.assertTrue(spy.call_args.kwargs['summarize'])
        self.assertEqual(calls, 1)
        self.assertNotIn(GOOD, text)

    def test_cli_flag_and_setting_turn_it_off(self):
        for extra, env in ((('--no-summary',), 'on'), ((), 'off')):
            with self.subTest(extra=extra, env=env):
                calls, text = self.cli(*extra, env=env)
                self.assertEqual(calls, 1)
                self.assertNotIn(DETAILS_HEADING, text)


if __name__ == '__main__':
    unittest.main()
