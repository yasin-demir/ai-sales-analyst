"""Kısa takip komutları ve terminaldeki cevap geçmişi."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from src.cli import main
from src.conversation import run_conversation
from src.intent_ollama import CURRENT_PROFIT


class ConversationTests(unittest.TestCase):
    def test_cli_can_open_without_a_question_and_navigate_cached_answers(self):
        examples = Path(__file__).resolve().parents[1] / 'examples'
        response = {'done': True, 'done_reason': 'stop',
                    'message': {'content': json.dumps({'decision': CURRENT_PROFIT})}}
        commands = ['sorualr', 'Bu ay bana ne kadar kaldı?', 'yardm', 'zararlr', 'ger', 'ileri', 'özet',
                    'tekrar', 'Eved!', 'ileri', '']
        with TemporaryDirectory() as directory:
            output = Path(directory) / 'answer.json'
            with patch('src.intent_ollama._send', return_value=response) as model, \
                    patch('builtins.input', side_effect=commands), redirect_stdout(StringIO()) as stdout:
                code = main(['ask-ai', str(examples / 'pilot_profitability.csv'),
                             '--config', str(examples / 'pilot_profitability_mapping.json'),
                             '--reference-date', '2026-02-28', '--provider', 'ollama', '--interactive',
                             '--output', str(output)])
            answer = json.loads(output.read_text(encoding='utf-8'))
        self.assertEqual(code, 0)
        model.assert_called_once()
        text = stdout.getvalue()
        self.assertIn('Örnek başlangıç soruları', text)
        self.assertIn('Bu ay ne kadar satış yaptım?', text)
        self.assertIn('Bu cevapta kısa takip önerisi yok.', text)
        self.assertIn('Bu cevapta kullanılabilen takip: zararlar, devam, göster veya evet.', text)
        self.assertIn('Ürün zararlarını göster', text)
        self.assertEqual(text.count('Giderlerden sonra kalan tutarın 9.240 TL.'), 4)
        self.assertEqual(text.count('döneminde ürün zararı.'), 3)
        self.assertIn('İleride kayıtlı bir cevap yok.', text)
        self.assertEqual(answer['period'], {'start': '2026-02-01', 'end': '2026-02-28'})
        self.assertIn('ürün zararı', answer['text'])

    def test_summary_returns_to_the_current_inquiry_and_failed_questions_keep_forward_history(self):
        calls = []

        def answer(question, previous):
            calls.append((question, previous.get('text')))
            if question == 'Bilinmiyor':
                return {'status': 'unsupported', 'text': 'Desteklenmiyor.'}
            return {'status': 'ok', 'text': question, 'followed_suggestion': question.endswith('ayrıntısı')}

        commands = ['İlk ayrıntısı', 'İkinci soru', 'İkinci ayrıntısı', 'özet', 'Bilinmiyor',
                    'ileri', 'özet', 'Yeni soru', 'ileri', '']
        with patch('builtins.input', side_effect=commands), redirect_stdout(StringIO()) as stdout:
            last = run_conversation('İlk soru', answer)
        self.assertEqual(calls, [('İlk soru', None), ('İlk ayrıntısı', 'İlk soru'), ('İkinci soru', 'İlk ayrıntısı'),
                                 ('İkinci ayrıntısı', 'İkinci soru'), ('Bilinmiyor', 'İkinci soru'),
                                 ('Yeni soru', 'İkinci soru')])
        self.assertEqual(last['text'], 'Yeni soru')
        self.assertEqual(stdout.getvalue().count('İkinci ayrıntısı'), 2)
        self.assertIn('İleride kayıtlı bir cevap yok.', stdout.getvalue())

    def test_an_unavailable_shortcut_is_explained_without_calling_ollama(self):
        from src.intent_ollama import answer_natural_language
        from datetime import date

        for command in ('giderler', 'eved'):
            with self.subTest(command=command), patch('src.intent_ollama._send') as model:
                reply = answer_natural_language('missing.csv', None, command, date(2026, 11, 28))
                self.assertEqual(reply['status'], 'needs_clarification')
                self.assertIn('yardım', reply['text'])
                model.assert_not_called()

    def test_ambiguous_typo_requests_a_choice_without_changing_history(self):
        answer = unittest.mock.Mock(return_value={'status': 'ok', 'text': 'İlk cevap'})
        with patch('builtins.input', side_effect=['leri', 'tekrar', '']), redirect_stdout(StringIO()) as stdout:
            last = run_conversation('İlk soru', answer)
        answer.assert_called_once_with('İlk soru', {})
        self.assertIn('Hangi kısa komutu kastettin? “geri”, “ileri”', stdout.getvalue())
        self.assertEqual(stdout.getvalue().count('İlk cevap'), 2)
        self.assertEqual(last['text'], 'İlk cevap')
