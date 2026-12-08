"""Native tool calling katmanını sahte model cevaplarıyla sınar. Ollama çağrılmaz."""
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
from src.sales_tools import TOOLS, answer_with_tools, build_payload, parse_tool_calls, tool_schemas


TODAY = date(2026, 11, 15)
LAST_MONTH = {'type': 'relative_month', 'months_ago': 1}


def model_reply(*calls, content=''):
    """Ollama /api/chat cevabının bu katmanın okuduğu kısmı."""
    return {'done': True, 'done_reason': 'stop', 'message': {
        'role': 'assistant', 'content': content,
        'tool_calls': [{'function': {'name': name, 'arguments': arguments}} for name, arguments in calls],
    }}


class ToolSchemaTests(unittest.TestCase):
    def test_every_tool_offers_the_structured_period_form(self):
        schemas = tool_schemas()
        self.assertEqual([item['function']['name'] for item in schemas], list(TOOLS))
        period = schemas[0]['function']['parameters']['properties']['period']
        self.assertEqual(period['type'], 'object')
        self.assertIn('unspecified', period['properties']['type']['enum'])
        self.assertIn('unspecified', period['description'])

    def test_payload_carries_rules_question_and_tools(self):
        payload = build_payload('  Mart ayında ne sattım?  ', model='qwen3:4b-instruct')
        self.assertEqual(payload['model'], 'qwen3:4b-instruct')
        self.assertEqual(payload['messages'][-1], {'role': 'user', 'content': 'Mart ayında ne sattım?'})
        self.assertIn('unspecified', payload['messages'][0]['content'])
        self.assertEqual(len(payload['tools']), len(TOOLS))


class ParseToolCallsTests(unittest.TestCase):
    def test_reads_structured_and_json_text_periods_and_drops_duplicates(self):
        march = {'type': 'month', 'month': 3}
        choice = parse_tool_calls(model_reply(
            ('get_total_sales', {'period': march}),
            ('get_total_sales', {'period': json.dumps(march)}),
            ('get_net_profit', json.dumps({'period': LAST_MONTH})),
        ))
        self.assertEqual(choice['calls'], [
            {'name': 'get_total_sales', 'period': march},
            {'name': 'get_net_profit', 'period': LAST_MONTH},
        ])

    def test_rejects_unknown_tools_and_malformed_periods(self):
        bad_replies = [
            model_reply(('delete_files', {'period': LAST_MONTH})),
            model_reply(('get_total_sales', {'period': 'last_month'})),
            model_reply(('get_total_sales', {'period': {'type': 'next_week'}})),
            model_reply(('get_total_sales', {'period': LAST_MONTH, 'category': 'Mobilya'})),
            {'done': True, 'done_reason': 'length', 'message': {'content': ''}},
        ]
        for reply in bad_replies:
            with self.subTest(reply=reply), self.assertRaises(ValueError):
                parse_tool_calls(reply)

    def test_compare_to_is_kept_and_unspecified_compare_to_is_dropped(self):
        this_month = {'type': 'relative_month', 'months_ago': 0}
        choice = parse_tool_calls(model_reply(
            ('get_total_sales', {'period': this_month, 'compare_to': json.dumps(LAST_MONTH)}),
            ('get_net_profit', {'period': LAST_MONTH, 'compare_to': {'type': 'unspecified'}}),
        ))
        self.assertEqual(choice['calls'], [
            {'name': 'get_total_sales', 'period': this_month, 'compare_to': LAST_MONTH},
            {'name': 'get_net_profit', 'period': LAST_MONTH},
        ])
        with self.assertRaises(ValueError):
            parse_tool_calls(model_reply(('get_total_sales', {'period': LAST_MONTH, 'compare_to': 'dün'})))
        with self.assertRaises(ValueError):
            parse_tool_calls(model_reply(('get_total_sales', {'compare_to': LAST_MONTH})))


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
        reply = model_reply(('get_total_sales', {'period': {'type': 'month', 'month': 10, 'year': 2023}}))
        result = self.ask(reply, question='Ekim ayında ne kadar sattım?')
        self.assertEqual(result['tool_calls'][0]['period'], {'type': 'month', 'month': 10})
        self.assertEqual(result['results'][0]['period']['start'], '2026-10-01')
        self.assertIn('120.000', result['text'])

    def test_year_that_cannot_be_placed_asks_before_any_tool_runs(self):
        reply = model_reply(('get_total_sales', {'period': {'type': 'last_n', 'n': 3, 'unit': 'month'}}))
        result = self.ask(reply, question='2025 yılının son 3 ayında ne sattım?')
        self.assertEqual(result['status'], 'needs_clarification')
        self.assertIn('yılı', result['text'])

    def test_named_month_is_resolved_by_python_and_summed_from_the_file(self):
        result = self.ask(model_reply(('get_total_sales', {'period': {'type': 'month', 'month': 10}})))
        self.assertEqual(result['status'], 'ok')
        self.assertEqual(result['results'][0]['period']['start'], '2026-10-01')
        self.assertEqual(result['results'][0]['period']['end'], '2026-10-31')
        self.assertIn('120.000', result['text'])
        self.assertNotIn('999.999', result['text'])

    def test_missing_period_asks_instead_of_guessing(self):
        result = self.ask(model_reply(('get_total_sales', {'period': {'type': 'unspecified'}})))
        self.assertEqual(result['status'], 'needs_clarification')
        self.assertIn('Hangi dönemi', result['text'])
        self.assertNotIn('results', result)

    def test_one_invalid_period_stops_every_tool(self):
        result = self.ask(model_reply(
            ('get_total_sales', {'period': LAST_MONTH}),
            ('get_net_profit', {'period': {'type': 'year', 'year': 2027}}),
        ), question='Geçen ay satışım ve 2027 kârım?')
        self.assertEqual(result['status'], 'needs_clarification')
        self.assertIn('henüz gelmedi', result['text'])
        self.assertNotIn('results', result)

    def test_compare_to_shows_python_difference_and_percent(self):
        october, september = {'type': 'month', 'month': 10}, {'type': 'month', 'month': 9}
        result = self.ask(model_reply(('get_total_sales', {'period': october, 'compare_to': september})),
                          question="Ekim satışım Eylül'e göre nasıl?")
        self.assertEqual(result['status'], 'ok')
        rows = result['results'][0]['comparison']['rows']
        self.assertEqual(rows, [{'unit': 'TRY', 'current': 120000.0, 'previous': 40000.0,
                                 'difference': 80000.0, 'percent': 200.0}])
        self.assertTrue(result['text'].startswith('Karşılaştırma (Satış tutarı)'))
        self.assertNotIn('gün sayısı farklı', result['text'])  # iki tam ay: 31 / 30 gün sorun değil
        self.assertIn('80.000 TL arttı (%200,00)', result['text'])

    def test_unequal_period_lengths_are_flagged(self):
        result = self.ask(model_reply(('get_net_profit', {'period': {'type': 'relative_month', 'months_ago': 0},
                                                          'compare_to': LAST_MONTH})))
        comparison = result['results'][0]['comparison']
        self.assertEqual(comparison['rows'][0]['difference'], 999999.0 - 15000.0)
        self.assertIn('gün sayısı farklı (15 gün / 31 gün)', result['text'])

    def test_missing_compared_period_gives_no_difference(self):
        result = self.ask(model_reply(('get_total_sales', {'period': LAST_MONTH,
                                                           'compare_to': {'type': 'month', 'month': 8}})))
        comparison = result['results'][0]['comparison']
        self.assertEqual(comparison['status'], 'unavailable')
        self.assertIn('fark hesaplanmadı', result['text'])
        self.assertIn('120.000', result['text'])

    def test_reversed_comparison_order_is_fixed_by_python(self):
        result = self.ask(model_reply(('get_total_sales', {'period': {'type': 'month', 'month': 9},
                                                           'compare_to': {'type': 'month', 'month': 10}})),
                          question='Eylül ile Ekim satışlarını karşılaştır.')
        item = result['results'][0]
        self.assertEqual((item['period']['start'], item['compare_to']['start']), ('2026-10-01', '2026-09-01'))
        self.assertEqual(item['comparison']['rows'][0]['difference'], 80000.0)

    def test_same_comparison_written_in_both_orders_runs_once(self):
        september, october = {'type': 'month', 'month': 9}, {'type': 'month', 'month': 10}
        result = self.ask(model_reply(('get_total_sales', {'period': september, 'compare_to': october}),
                                      ('get_total_sales', {'period': october, 'compare_to': september})),
                          question='Eylül ile Ekim satışlarını karşılaştır.')
        self.assertEqual(len(result['results']), 1)
        self.assertEqual(result['text'].count('Karşılaştırma'), 1)

    def test_identical_compared_periods_ask_instead_of_showing_zero_change(self):
        same = {'type': 'same_days_last_month'}
        result = self.ask(model_reply(('get_order_count', {'period': same, 'compare_to': same})))
        self.assertEqual(result['status'], 'needs_clarification')
        self.assertIn('iki dönem aynı', result['text'])

    def test_month_names_written_as_relative_months_ask_the_user(self):
        reply = model_reply(('get_total_sales', {'period': {'type': 'relative_month', 'months_ago': 0},
                                                 'compare_to': LAST_MONTH}))
        result = self.ask(reply, question="Ekim satışım Eylül'e göre nasıl?")
        self.assertEqual(result['status'], 'needs_clarification')
        self.assertIn('ayı', result['text'])
        self.assertNotIn('results', result)

    def test_text_reply_without_tools_is_returned_as_clarification(self):
        reply = model_reply(content='Ürün filtresi desteklenmiyor.')
        reply['message']['tool_calls'] = []
        result = self.ask(reply)
        self.assertEqual(result, {'status': 'needs_clarification', 'tool_calls': [],
                                  'text': 'Ürün filtresi desteklenmiyor.'})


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
                '--reference-date', '2026-11-15', '--provider', 'ollama', '--question', 'Ekim Eylül farkı?', *extra]
        stdout = StringIO()
        with patch('src.sales_tools._send', return_value=reply) as send, redirect_stdout(stdout):
            code = cli_main(args)
        return code, stdout.getvalue(), send

    def test_tools_flag_answers_through_native_tool_calling(self):
        reply = model_reply(('get_total_sales', {'period': {'type': 'month', 'month': 10},
                                                 'compare_to': {'type': 'month', 'month': 9}}))
        output = self.folder / 'answer.json'
        code, stdout, send = self.run_cli('--tools', '--output', str(output), reply=reply)
        self.assertEqual(code, 0)
        self.assertIn('10.000 TL arttı (%25,00)', stdout)
        self.assertIn('tools', send.call_args.args[0])
        self.assertEqual(json.loads(output.read_text(encoding='utf-8'))['status'], 'ok')

    def test_tools_flag_rejects_unsupported_combinations(self):
        for extra in (['--tools', '--interactive'], ['--tools', '--one-row-per-order']):
            with self.subTest(extra=extra), self.assertRaises(SystemExit), redirect_stdout(StringIO()), \
                    patch('sys.stderr', StringIO()):
                self.run_cli(*extra)


if __name__ == '__main__':
    unittest.main()
