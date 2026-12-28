"""Native tool calling katmanını sahte model cevaplarıyla sınar. OpenRouter çağrılmaz."""
from datetime import date
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import patch

from src.cli import main as cli_main
from src.importing import ImportConfig
from src.sales_tools import (CALL_AGAIN, GROUP_BY, METRICS, NOT_CALCULATED, _invented, answer_with_tools,
                             build_payload, choose_tools, parse_tool_calls, tool_schemas)


TODAY = date(2026, 11, 15)
LAST_MONTH = {'type': 'relative_month', 'months_ago': 1}


def _query_arguments(metric, arguments):
    """query argümanlarına metric ekle. Metin argüman bozuk JSON ise bozuk kalsın (tekrar deneme testi)."""
    if not isinstance(arguments, str):
        return {'metric': metric, **arguments}
    try:
        return json.dumps({'metric': metric, **json.loads(arguments)})
    except ValueError:
        return '{"metric": "%s", ' % metric + arguments.lstrip('{')


def model_reply(*calls, content=''):
    """OpenAI /chat/completions cevabının bu katmanın okuduğu kısmı.

    Her çağrı (metric, argümanlar) → query(metric=…, …). 'tool:ad' kayıt dışı bir araç adı gönderir.
    """
    tool_calls = []
    for index, (metric, arguments) in enumerate(calls):
        if metric.startswith('tool:'):
            name = metric.removeprefix('tool:')
        else:
            name, arguments = 'query', _query_arguments(metric, arguments)
        tool_calls.append({'id': f'call_{index}', 'type': 'function',
                           'function': {'name': name, 'arguments': arguments}})
    return {'choices': [{'finish_reason': 'tool_calls' if calls else 'stop', 'message': {
        'role': 'assistant', 'content': content, 'tool_calls': tool_calls}}]}


class ToolSchemaTests(unittest.TestCase):
    def test_single_query_tool_offers_metrics_periods_and_grouping(self):
        schemas = tool_schemas()
        self.assertEqual([item['function']['name'] for item in schemas], ['query'])
        parameters = schemas[0]['function']['parameters']
        self.assertEqual(parameters['required'], ['metric', 'period'])
        self.assertEqual(parameters['properties']['metric']['enum'], list(METRICS))
        self.assertEqual(parameters['properties']['group_by']['enum'], list(GROUP_BY))
        period = parameters['properties']['period']
        self.assertEqual(period['type'], 'object')
        self.assertIn('unspecified', period['properties']['type']['enum'])
        self.assertIn('unspecified', period['description'])

    def test_payload_carries_rules_question_and_one_tool(self):
        payload = build_payload('  Mart ayında ne sattım?  ', model='z-ai/glm-5.3-flash')
        self.assertEqual(payload['model'], 'z-ai/glm-5.3-flash')
        self.assertEqual(payload['messages'][-1], {'role': 'user', 'content': 'Mart ayında ne sattım?'})
        self.assertIn('unspecified', payload['messages'][0]['content'])
        self.assertEqual(len(payload['tools']), 1)

    def test_schema_is_much_smaller_than_five_separate_tools(self):
        # Eski tasarımda dönem şeması 5 kez tekrarlanıyordu (~6.400 token'lık istek).
        size = len(json.dumps(tool_schemas(), ensure_ascii=False))
        self.assertLess(size, 9000)


class ParseToolCallsTests(unittest.TestCase):
    def test_reads_structured_and_json_text_periods_and_drops_duplicates(self):
        march = {'type': 'month', 'month': 3}
        choice = parse_tool_calls(model_reply(
            ('sales', {'period': march}),
            ('sales', {'period': json.dumps(march)}),
            ('profit', json.dumps({'period': LAST_MONTH})),
        ))
        self.assertEqual(choice['calls'], [
            {'metric': 'sales', 'period': march},
            {'metric': 'profit', 'period': LAST_MONTH},
        ])

    def test_rejects_unknown_tools_and_malformed_periods(self):
        bad_replies = [
            model_reply(('tool:delete_files', {'period': LAST_MONTH})),
            model_reply(('sales', {'period': 'last_month'})),
            model_reply(('sales', {'period': {'type': 'next_week'}})),
            model_reply(('sales', {'period': LAST_MONTH, 'category': 'Mobilya'})),
            {'choices': [{'finish_reason': 'length', 'message': {'content': 'yarım'}}]},
            {'choices': []},
            {'error': {'code': 402, 'message': 'no credits'}},
        ]
        for reply in bad_replies:
            with self.subTest(reply=reply), self.assertRaises(ValueError):
                parse_tool_calls(reply)

    def test_compare_to_is_kept_and_unspecified_compare_to_is_dropped(self):
        this_month = {'type': 'relative_month', 'months_ago': 0}
        choice = parse_tool_calls(model_reply(
            ('sales', {'period': this_month, 'compare_to': json.dumps(LAST_MONTH)}),
            ('profit', {'period': LAST_MONTH, 'compare_to': {'type': 'unspecified'}}),
        ))
        self.assertEqual(choice['calls'], [
            {'metric': 'sales', 'period': this_month, 'compare_to': LAST_MONTH},
            {'metric': 'profit', 'period': LAST_MONTH},
        ])
        with self.assertRaises(ValueError):
            parse_tool_calls(model_reply(('sales', {'period': LAST_MONTH, 'compare_to': 'dün'})))
        with self.assertRaises(ValueError):
            parse_tool_calls(model_reply(('sales', {'compare_to': LAST_MONTH})))


class RetryTests(unittest.TestCase):
    BROKEN = model_reply(('sales', '{"period": {"type": "month", "month": 1'))  # yarım JSON
    GOOD = model_reply(('sales', {'period': {'type': 'month', 'month': 1}}))

    def ask(self, *replies):
        sent = []

        def transport(payload):
            sent.append(payload)
            return replies[len(sent) - 1]
        return sent, lambda: choose_tools('Ocak ayında ne sattım?', transport=transport)

    def test_broken_arguments_are_asked_once_more(self):
        sent, run = self.ask(self.BROKEN, self.GOOD)
        self.assertEqual(run()['calls'], [{'metric': 'sales', 'period': {'type': 'month', 'month': 1}}])
        self.assertEqual(len(sent), 2)

    def test_second_broken_reply_stops_without_a_third_call(self):
        sent, run = self.ask(self.BROKEN, self.BROKEN, self.GOOD)
        with self.assertRaises(ValueError):
            run()
        self.assertEqual(len(sent), 2)

    def test_good_reply_is_not_repeated(self):
        sent, run = self.ask(self.GOOD)
        run()
        self.assertEqual(len(sent), 1)


class InventedAnswerTests(unittest.TestCase):
    """27 Aralık 2026: model araç çağırmadan uydurma bir tablo yazdı ve tablo ekrana çıktı."""
    TABLE = model_reply(content='İşte satışlarınız:\n\n| Ay | Adet |\n|---|---|\n| Haziran 2025 | 1.000 |')
    GOOD = model_reply(('sales', {'period': {'type': 'month', 'month': 11}}))

    def ask(self, *replies, question='Son 6 ayın aylık satışı', history=()):
        sent = []

        def transport(payload):
            sent.append(payload['messages'])
            return replies[len(sent) - 1]
        return choose_tools(question, transport=transport, history=history), sent

    def test_second_request_carries_the_earlier_questions_but_not_their_calls(self):
        """Eski çağrılar da gidince model onları kopyalıyordu: satış sorulurken adet."""
        history = [{'question': 'Ay ay kaç ürün sattım?', 'reply': 'Sonuç kullanıcıya gösterildi.',
                    'calls': [{'metric': 'units', 'period': {'type': 'unspecified'}, 'group_by': 'month'}]}]
        choice, sent = self.ask(self.TABLE, self.GOOD, question='Kasım satışım', history=history)
        self.assertEqual(choice['calls'], [{'metric': 'sales', 'period': {'type': 'month', 'month': 11}}])
        self.assertEqual([message['role'] for message in sent[1]], ['system', 'user', 'system'])
        self.assertEqual(sent[1][-1]['content'], CALL_AGAIN.format(earlier='Ay ay kaç ürün sattım?'))

    def test_second_invented_or_broken_reply_gives_no_number(self):
        broken = model_reply(('sales', '{"period": {"type": "month"'))
        for replies in ((self.TABLE, self.TABLE), (self.TABLE, broken), (broken, self.TABLE)):
            with self.subTest(replies=replies):
                choice, sent = self.ask(*replies, self.GOOD)
                self.assertEqual(choice, {'calls': [], 'text': NOT_CALCULATED})
                self.assertEqual(len(sent), 2)

    def test_reason_given_the_second_time_is_kept(self):
        reason = 'İptal oranını hesaplayamıyorum: dosyanızda iptal edilen siparişler yok.'
        self.assertEqual(self.ask(self.TABLE, model_reply(content=reason))[0], {'calls': [], 'text': reason})

    def test_texts_that_look_like_a_calculated_answer(self):
        question = 'Son 6 ayın aylık satışı'
        for text in ('Kasım ayında 24 ürün sattınız.', 'Satışınız 1.400 TL.', 'İade oranınız %5.', '2025 adet sattınız.',
                     'Aylık satışınız yukarıdaki gibidir.', 'Son 6 ayın satışı ekranda gösterildi.',
                     'Kasım satışınız hesaplandı.', 'Size gösterilen sonuç budur.', 'İşte son 6 ayın trendi!', '| Ay | Satış |'):
            with self.subTest(text=text):
                self.assertTrue(_invented(question, text))
        for text in ('', 'Hangi dönemi soruyorsunuz?', "2025 Kasım'ı mı, 2026 Kasım'ı mı soruyorsunuz?",
                     'Son 6 ay için tahmin yapamıyorum: dosyanızda yalnızca geçmiş satışlar var.'):
            with self.subTest(text=text):
                self.assertFalse(_invented(question, text))


class QuestionCountTests(unittest.TestCase):
    """18 Aralık eval #75: model sort_by ile limit'i yazmıyor; sorudaki grup sayısı limit olur."""
    DROP = {'period': {'type': 'relative_month', 'months_ago': 0},
            'compare_to': {'type': 'relative_month', 'months_ago': 1}, 'group_by': 'product', 'sort_by': 'drop'}

    def limit(self, question, arguments):
        reply = model_reply(('sales', arguments))
        return choose_tools(question, transport=lambda payload: reply)['calls'][0].get('limit')

    def test_count_in_the_question_becomes_the_limit(self):
        self.assertEqual(self.limit('Geçen aya göre en çok düşen 3 ürün hangisi?', self.DROP), 3)

    def test_no_count_keeps_the_default_and_months_are_not_counts(self):
        self.assertEqual(self.limit('Geçen aya göre düşen ürünler', self.DROP), 10)
        ranking = {'period': {'type': 'last_n', 'n': 3, 'unit': 'month'}, 'group_by': 'product'}
        self.assertEqual(self.limit('Son 3 ayda en çok satan ürünler', ranking), 10)

    def test_totals_get_no_limit(self):
        self.assertIsNone(self.limit('3 ürün için geçen ay satışım', {'period': {'type': 'relative_month',
                                                                           'months_ago': 1}}))


class AnswerWithToolsTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'sales.csv'
        self.path.write_text(
            'date,sales,profit\n'
            '2026-09-01,40000,5000\n'
            '2026-10-01,50000,6000\n'
            '2026-10-31,70000,9000\n'
            '2026-11-01,999999,999999\n',
            encoding='utf-8',
        )
        self.config = ImportConfig(mapping={'date': 'date', 'sales': 'sales', 'profit': 'profit'},
                                   mapping_reviewed=True, currency='TRY')

    def ask(self, reply, question='soru'):
        return answer_with_tools(question, self.path, self.config, TODAY, transport=lambda payload: reply)

    def test_invented_year_is_dropped_before_the_calculation(self):
        reply = model_reply(('sales', {'period': {'type': 'month', 'month': 10, 'year': 2023}}))
        result = self.ask(reply, question='Ekim ayında ne kadar sattım?')
        self.assertEqual(result['tool_calls'][0]['period'], {'type': 'month', 'month': 10})
        self.assertEqual(result['results'][0]['period']['start'], '2026-10-01')
        self.assertIn('120.000', result['text'])

    def test_year_that_cannot_be_placed_asks_before_any_tool_runs(self):
        reply = model_reply(('sales', {'period': {'type': 'last_n', 'n': 3, 'unit': 'month'}}))
        result = self.ask(reply, question='2025 yılının son 3 ayında ne sattım?')
        self.assertEqual(result['status'], 'needs_clarification')
        self.assertIn('yılı', result['text'])

    def test_named_month_is_resolved_by_python_and_summed_from_the_file(self):
        result = self.ask(model_reply(('sales', {'period': {'type': 'month', 'month': 10}})))
        self.assertEqual(result['status'], 'ok')
        self.assertEqual(result['results'][0]['period']['start'], '2026-10-01')
        self.assertEqual(result['results'][0]['period']['end'], '2026-10-31')
        self.assertIn('120.000', result['text'])
        self.assertNotIn('999.999', result['text'])

    def test_missing_period_asks_instead_of_guessing(self):
        result = self.ask(model_reply(('sales', {'period': {'type': 'unspecified'}})))
        self.assertEqual(result['status'], 'needs_clarification')
        self.assertIn('Hangi dönemi', result['text'])
        self.assertNotIn('results', result)

    def test_one_invalid_period_stops_every_tool(self):
        result = self.ask(model_reply(
            ('sales', {'period': LAST_MONTH}),
            ('profit', {'period': {'type': 'year', 'year': 2027}}),
        ), question='Geçen ay satışım ve 2027 kârım?')
        self.assertEqual(result['status'], 'needs_clarification')
        self.assertIn('henüz gelmedi', result['text'])
        self.assertNotIn('results', result)

    def test_compare_to_shows_python_difference_and_percent(self):
        october, september = {'type': 'month', 'month': 10}, {'type': 'month', 'month': 9}
        result = self.ask(model_reply(('sales', {'period': october, 'compare_to': september})),
                          question="Ekim satışım Eylül'e göre nasıl?")
        self.assertEqual(result['status'], 'ok')
        rows = result['results'][0]['comparison']['rows']
        self.assertEqual(rows, [{'unit': 'TRY', 'current': 120000.0, 'previous': 40000.0,
                                 'difference': 80000.0, 'percent': 200.0}])
        self.assertTrue(result['text'].startswith('Karşılaştırma (Satış tutarı)'))
        self.assertNotIn('gün sayısı farklı', result['text'])  # iki tam ay: 31 / 30 gün sorun değil
        self.assertIn('80.000 TL arttı (%200,00)', result['text'])

    def test_unequal_period_lengths_are_flagged(self):
        result = self.ask(model_reply(('profit', {'period': {'type': 'relative_month', 'months_ago': 0},
                                                          'compare_to': LAST_MONTH})))
        comparison = result['results'][0]['comparison']
        self.assertEqual(comparison['rows'][0]['difference'], 999999.0 - 15000.0)
        self.assertIn('gün sayısı farklı (15 gün / 31 gün)', result['text'])

    def test_missing_compared_period_gives_no_difference(self):
        result = self.ask(model_reply(('sales', {'period': LAST_MONTH,
                                                           'compare_to': {'type': 'month', 'month': 8}})))
        comparison = result['results'][0]['comparison']
        self.assertEqual(comparison['status'], 'unavailable')
        # 2b: Ağustos dosyanın dışında → v2 insufficient_data; fark verilmez, dönemin kendi rakamı gösterilir.
        self.assertIn('karşılaştırılamıyor', result['text'])
        self.assertIn('fark verilmedi', result['text'])
        self.assertIn('120.000', result['text'])

    def test_reversed_comparison_order_is_fixed_by_python(self):
        result = self.ask(model_reply(('sales', {'period': {'type': 'month', 'month': 9},
                                                           'compare_to': {'type': 'month', 'month': 10}})),
                          question='Eylül ile Ekim satışlarını karşılaştır.')
        item = result['results'][0]
        self.assertEqual((item['period']['start'], item['compare_to']['start']), ('2026-10-01', '2026-09-01'))
        self.assertEqual(item['comparison']['rows'][0]['difference'], 80000.0)

    def test_same_comparison_written_in_both_orders_runs_once(self):
        september, october = {'type': 'month', 'month': 9}, {'type': 'month', 'month': 10}
        result = self.ask(model_reply(('sales', {'period': september, 'compare_to': october}),
                                      ('sales', {'period': october, 'compare_to': september})),
                          question='Eylül ile Ekim satışlarını karşılaştır.')
        self.assertEqual(len(result['results']), 1)
        self.assertEqual(result['text'].count('Karşılaştırma'), 1)

    def test_identical_compared_periods_ask_instead_of_showing_zero_change(self):
        same = {'type': 'same_days_last_month'}
        result = self.ask(model_reply(('orders', {'period': same, 'compare_to': same})))
        self.assertEqual(result['status'], 'needs_clarification')
        self.assertIn('iki dönem aynı', result['text'])

    def test_month_names_written_as_relative_months_ask_the_user(self):
        reply = model_reply(('sales', {'period': {'type': 'relative_month', 'months_ago': 0},
                                                 'compare_to': LAST_MONTH}))
        result = self.ask(reply, question="Ekim satışım Eylül'e göre nasıl?")
        self.assertEqual(result['status'], 'needs_clarification')
        self.assertIn('ayı', result['text'])
        self.assertNotIn('results', result)

    def test_month_without_records_inside_the_period_is_flagged(self):
        # Son 3 ay = Ağustos–Ekim; dosya 1 Eylül'de başlıyor: Ağustos "kayıtsız ay" değil, dosyanın dışında (2b).
        result = self.ask(model_reply(('sales', {'period': {'type': 'last_n', 'n': 3, 'unit': 'month'}})),
                          question='Son 3 ayda ne kadar sattım?')
        self.assertEqual(result['results'][0]['missing_months'], ['2026-08'])  # eski alan aynen kalır
        first, second = result['text'].split('\n\n')[:2]
        self.assertIn('160.000', first)  # cevap önce gelir (Eylül 40.000 + Ekim 120.000)
        self.assertTrue(second.startswith('Not: Dosyan 1 Eylül 2026 tarihinde başlıyor; bu sonuç Eylül – Ekim 2026'))
        self.assertNotIn('Ağustos 2026 için dosyada hiç kayıt yok', result['text'])

    def test_fully_covered_or_fully_empty_periods_get_no_note(self):
        for period in ({'type': 'month', 'month': 10}, {'type': 'month', 'month': 8}):
            with self.subTest(period=period):
                result = self.ask(model_reply(('sales', {'period': period})))
                self.assertNotIn('missing_months', result['results'][0])
                self.assertNotIn('Dikkat', result['text'])

    def test_missing_months_in_either_compared_period_are_flagged(self):
        reply = model_reply(('profit', {'period': {'type': 'last_n', 'n': 2, 'unit': 'month'},
                                                'compare_to': {'type': 'range', 'start': {'month': 6, 'day': 1},
                                                               'end': {'month': 9, 'day': 30}}}))
        result = self.ask(reply)
        self.assertEqual(result['results'][0]['missing_months'], ['2026-06', '2026-07', '2026-08'])
        # 2b: kıyas dönemi dosyanın dışına taşıyor → fark verilmez.
        self.assertIn('Haziran – Ağustos 2026 dosyanın kapsamı dışında', result['text'])
        self.assertTrue(result['text'].startswith('⚠ Eylül – Ekim 2026 ile'))
        self.assertNotIn('Karşılaştırma', result['text'])

    def test_no_note_when_the_tool_could_not_calculate(self):
        # Bu dosyada sipariş kimliği yok: sipariş sayısı hesaplanamaz, "hesaplandı" uyarısı da çıkmamalı.
        result = self.ask(model_reply(('orders', {'period': {'type': 'year_to_date'}})))
        self.assertNotEqual(result['results'][0]['answer']['status'], 'ok')
        self.assertNotIn('missing_months', result['results'][0])
        self.assertNotIn('Dikkat', result['text'])

    def test_month_runs_are_written_compactly(self):
        from src.query_trend import month_runs
        self.assertEqual(month_runs(['2025-11', '2025-12', '2026-01', '2026-03']),
                         ['Kasım 2025 – Ocak 2026', 'Mart 2026'])

    def test_text_reply_without_tools_is_returned_as_clarification(self):
        reply = model_reply(content='Ürün filtresi desteklenmiyor.')
        reply['choices'][0]['message']['tool_calls'] = None  # OpenAI araçsız cevapta null gönderir
        result = self.ask(reply)
        v2 = result.pop('v2')  # v2 zarfı ek alan; eski alanlar birebir aynı kalmalı
        self.assertEqual((v2['status'], v2['clarification']['missing'], v2['results']),
                         ('needs_clarification', 'other', []))
        self.assertEqual(result, {'status': 'needs_clarification', 'tool_calls': [],
                                  'text': 'Ürün filtresi desteklenmiyor.',
                                  'conversation': [{'question': 'soru', 'calls': [],
                                                    'reply': 'Ürün filtresi desteklenmiyor.'}]})

    def test_text_reply_that_lists_what_it_can_do_keeps_only_its_first_sentence(self):
        """18 Aralık deneme sayfası: 'İptal oranım kaç?' cevabı kurala rağmen desteklenen ölçüleri sayıyordu."""
        from src.sales_tools import _plain_refusal
        long = ('İptal oranını hesaplayamıyorum: dosyanızda iptal edilen siparişler yok. Bunun yerine şunları '
                'sorabilirsiniz:\n- satış\n- kâr\n- iade oranı')
        self.assertEqual(_plain_refusal(long),
                         'İptal oranını hesaplayamıyorum: dosyanızda iptal edilen siparişler yok.')
        ask = 'Hangi ayı soruyorsunuz? Örneğin Kasım ya da Ekim yazabilirsiniz.'
        self.assertEqual(_plain_refusal(ask), ask)


class CliToolsTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        (self.folder / 'sales.csv').write_text('date,sales\n2026-09-01,40000\n2026-10-01,50000\n', encoding='utf-8')
        ImportConfig(mapping={'date': 'date', 'sales': 'sales'}, mapping_reviewed=True,
                     currency='TRY').save(self.folder / 'mapping.json')

    def run_cli(self, *extra, reply=None):
        args = ['ask-ai', str(self.folder / 'sales.csv'), '--config', str(self.folder / 'mapping.json'),
                '--reference-date', '2026-11-15', '--question', 'Ekim Eylül farkı?', *extra]
        stdout = StringIO()
        with patch('src.sales_tools.send', return_value=reply) as send, redirect_stdout(stdout):
            code = cli_main(args)
        return code, stdout.getvalue(), send

    def test_tools_flag_answers_through_native_tool_calling(self):
        reply = model_reply(('sales', {'period': {'type': 'month', 'month': 10},
                                                 'compare_to': {'type': 'month', 'month': 9}}))
        output = self.folder / 'answer.json'
        # Özet ayrı test edilir (test_summary); burada yalnızca araç seçimi ölçülür.
        code, stdout, send = self.run_cli('--tools', '--no-summary', '--output', str(output), reply=reply)
        self.assertEqual(code, 0)
        # Dosya 1 Ekim'de bitiyor: Ekim'in kaydı olan tek günü Eylül'ün aynı günüyle kıyaslanır.
        self.assertIn("1 Ekim'de Eylül'den öndesiniz: ilk günde 10.000 TL fazla sattınız.\n1 Ekim'de 50.000 TL "
                      "sattınız.\n1 Eylül'de 40.000 TL satmıştınız.",
                      stdout)
        self.assertIn('tools', send.call_args.args[0])
        self.assertEqual(json.loads(output.read_text(encoding='utf-8'))['status'], 'ok')

    def test_tools_flag_rejects_unsupported_combinations(self):
        for extra in (['--tools', '--trendyol-returns'],
                      ['--tools', '--provider', 'ollama'], ['--provider', 'openrouter']):
            with self.subTest(extra=extra), self.assertRaises(SystemExit), redirect_stdout(StringIO()), \
                    patch('sys.stderr', StringIO()):
                self.run_cli(*extra)


if __name__ == '__main__':
    unittest.main()
