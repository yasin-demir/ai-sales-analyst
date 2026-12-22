"""P2 sohbet hafızası: takip soruları önceki turların query argümanlarıyla birlikte modele gider.

Model çağrılmaz; sahte transport her isteği kaydeder ve sıradaki cevabı döndürür.
"""
from contextlib import redirect_stdout
from datetime import date
from io import StringIO
import json
from unittest.mock import patch

from src.cli import main as cli_main
from src.sales_tools import (FOLLOW_UP_RULES, MAX_TURNS, RESULT_ASKED, RESULT_SHOWN, SYSTEM_PROMPT,
                             answer_with_tools, build_payload, history_messages, tool_conversation)
from test_query_breakdown import _SalesFile, model_reply

TODAY = date(2026, 12, 8)
TOP3_NOVEMBER = {'metric': 'sales', 'period': {'type': 'month', 'month': 11}, 'group_by': 'product', 'limit': 3}


def text_reply(text):
    return {'choices': [{'finish_reason': 'stop', 'message': {'content': text}}]}


class Recorder:
    """Sahte model: gönderilen her payload'ı saklar, cevapları sırayla verir."""

    def __init__(self, *replies):
        self.replies, self.payloads = list(replies), []

    def __call__(self, payload):
        self.payloads.append(payload)
        return self.replies.pop(0)

    def messages(self, index=-1):
        return self.payloads[index]['messages']


class HistoryMessageTests(_SalesFile):
    def test_follow_up_carries_the_previous_question_and_arguments_but_no_numbers(self):
        model = Recorder(model_reply(**TOP3_NOVEMBER), model_reply(**{**TOP3_NOVEMBER, 'period': {
            'type': 'month', 'month': 10}}))
        first = answer_with_tools("Kasım'da en çok satan 3 ürün", self.path, self.config, TODAY, transport=model)
        second = answer_with_tools('Peki Ekim?', self.path, self.config, TODAY, transport=model,
                                   history=first['conversation'])

        self.assertEqual([m['role'] for m in model.messages(0)], ['system', 'user'])
        roles = [m['role'] for m in model.messages(1)]
        self.assertEqual(roles, ['system', 'user', 'assistant', 'tool', 'user'])
        user, assistant, tool, question = model.messages(1)[1:]
        self.assertEqual(user['content'], "Kasım'da en çok satan 3 ürün")
        sent = json.loads(assistant['tool_calls'][0]['function']['arguments'])
        self.assertEqual((sent['metric'], sent['period'], sent['group_by'], sent['limit']),
                         ('sales', {'type': 'month', 'month': 11}, 'product', 3))
        self.assertEqual(tool, {'role': 'tool', 'tool_call_id': assistant['tool_calls'][0]['id'],
                                'content': RESULT_SHOWN})
        self.assertEqual(question['content'], 'Peki Ekim?')
        # Gizlilik: cevaptaki rakamlar ve ürün adları modele geri gitmez.
        payload_text = json.dumps(model.messages(1)[1:], ensure_ascii=False)  # şema örnekleri hariç
        for secret in ('2.000', '2000', 'Masa', 'Lamba', 'TL'):
            self.assertNotIn(secret, payload_text)
        self.assertEqual(second['status'], 'ok')
        self.assertEqual(second['results'][0]['period']['start'], '2026-10-01')

    def test_clarification_turn_is_kept_so_a_short_answer_completes_it(self):
        model = Recorder(text_reply('Hangi dönemi istiyorsun?'),
                         model_reply(metric='margin', period={'type': 'relative_month', 'months_ago': 1}))
        first = answer_with_tools('Kâr marjım ne?', self.path, self.config, TODAY, transport=model)
        self.assertEqual(first['status'], 'needs_clarification')
        second = answer_with_tools('Geçen ay', self.path, self.config, TODAY, transport=model,
                                   history=first['conversation'])
        self.assertEqual(model.messages(1)[1:3], [{'role': 'user', 'content': 'Kâr marjım ne?'},
                                                 {'role': 'assistant', 'content': 'Hangi dönemi istiyorsun?'}])
        self.assertEqual(second['status'], 'ok')

    def test_python_side_clarification_sends_no_file_labels(self):
        model = Recorder(model_reply(metric='sales', period={'type': 'month', 'month': 11},
                                     filters={'region': ['Trabzon']}))
        result = answer_with_tools("Trabzon'da Kasım satışı", self.path, self.config, TODAY, transport=model)
        self.assertEqual(result['status'], 'needs_clarification')
        turn = result['conversation'][-1]
        self.assertEqual(turn['reply'], RESULT_ASKED)            # mesajdaki 'Ankara, İzmir…' önerileri gitmez
        self.assertNotIn('Ankara', json.dumps(history_messages(result['conversation']), ensure_ascii=False))

    def test_follow_up_rules_are_sent_only_with_history(self):
        # Her istekte gönderildiklerinde tek soruların çoğu araçsız döndü (eval 45/83); tek soru eskisiyle aynı kalmalı.
        single = build_payload('Geçen ay ne kadar sattım?')['messages']
        self.assertEqual(single[0]['content'], SYSTEM_PROMPT)
        turn = [{'question': 'Geçen ay ne kadar sattım?', 'calls': [], 'reply': 'cevap'}]
        follow_up = build_payload('Peki Ekim?', history=turn)['messages']
        self.assertEqual(follow_up[0]['content'], SYSTEM_PROMPT + FOLLOW_UP_RULES)

    def test_only_the_last_turns_are_sent(self):
        turns = [{'question': f'soru {n}', 'calls': [], 'reply': 'cevap'} for n in range(5)]
        sent = [m['content'] for m in history_messages(turns) if m['role'] == 'user']
        self.assertEqual(sent, [f'soru {n}' for n in range(5 - MAX_TURNS, 5)])

    def test_year_from_an_earlier_question_is_kept_in_a_follow_up(self):
        model = Recorder(model_reply(metric='sales', period={'type': 'month', 'month': 11, 'year': 2026}),
                         model_reply(metric='profit', period={'type': 'month', 'month': 11, 'year': 2026}))
        first = answer_with_tools('2026 Kasım satışım', self.path, self.config, TODAY, transport=model)
        second = answer_with_tools('Bir de kârı', self.path, self.config, TODAY, transport=model,
                                   history=first['conversation'])
        self.assertEqual(second['tool_calls'][0]['period'].get('year'), 2026)  # silinmedi

    def test_a_year_nowhere_in_the_conversation_is_still_removed(self):
        model = Recorder(model_reply(metric='sales', period={'type': 'month', 'month': 11}),
                         model_reply(metric='profit', period={'type': 'month', 'month': 11, 'year': 2024}))
        first = answer_with_tools('Kasım satışım', self.path, self.config, TODAY, transport=model)
        second = answer_with_tools('Bir de kârı', self.path, self.config, TODAY, transport=model,
                                   history=first['conversation'])
        self.assertNotIn('year', second['tool_calls'][0]['period'])

    def test_month_check_looks_only_at_the_new_question(self):
        model = Recorder(model_reply(**TOP3_NOVEMBER),
                         model_reply(**{**TOP3_NOVEMBER, 'period': {'type': 'month', 'month': 10}}))
        first = answer_with_tools("Kasım'da en çok satan 3 ürün", self.path, self.config, TODAY, transport=model)
        second = answer_with_tools('Peki Ekim?', self.path, self.config, TODAY, transport=model,
                                   history=first['conversation'])
        self.assertEqual(second['status'], 'ok')                # Kasım artık kullanılmasa da hata yok


class ToolConversationTests(_SalesFile):
    def test_history_follows_every_turn_and_model_errors_do_not_end_the_chat(self):
        model = Recorder(model_reply(**TOP3_NOVEMBER), {'error': 'down'}, {'error': 'down'},
                         model_reply(**{**TOP3_NOVEMBER, 'metric': 'profit'}))
        answer = tool_conversation(self.path, self.config, TODAY, transport=model)
        self.assertEqual(answer("Kasım'da en çok satan 3 ürün", {})['status'], 'ok')
        failed = answer('Peki Ekim?', {})
        self.assertEqual(failed['status'], 'error')
        self.assertEqual(answer('Bir de kâra göre', {})['status'], 'ok')
        users = [m['content'] for m in model.messages() if m['role'] == 'user']
        self.assertEqual(users, ["Kasım'da en çok satan 3 ürün", 'Bir de kâra göre'])  # hatalı tur geçmişe girmez

    def test_cli_interactive_tools_session(self):
        replies = [model_reply(**TOP3_NOVEMBER),
                   model_reply(**{**TOP3_NOVEMBER, 'period': {'type': 'month', 'month': 10}})]
        mapping = self.path.with_name('mapping.json')
        self.config.save(mapping)
        stdout = StringIO()
        with patch('src.sales_tools.send', side_effect=replies) as send, \
                patch('builtins.input', side_effect=['sorular', 'Peki Ekim?', '']), redirect_stdout(stdout):
            code = cli_main(['ask-ai', str(self.path), '--config', str(mapping), '--reference-date', '2026-12-08',
                             '--tools', '--interactive', '--no-summary', '--question', "Kasım'da en çok satan 3 ürün"])
        self.assertEqual(code, 0)
        self.assertEqual(send.call_count, 2)  # --no-summary: özet isteği gitmez
        self.assertEqual(len(send.call_args.args[0]['messages']), 5)
        text = stdout.getvalue()
        self.assertIn('Peki Ekim?', text)                       # yeni beynin örnek soruları
        self.assertIn("Ekim'de en çok para getiren ürün Lamba oldu", text)  # ikinci tur önceki sorunun argümanlarıyla; Ekim'de 2 ürün var
