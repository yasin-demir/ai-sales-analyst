"""OpenRouter bağlantısı: ağa çıkmadan, sahte cevaplarla."""
from email.message import Message
from io import BytesIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from src.llm_openrouter import DEFAULT_OPENROUTER_MODEL, load_env_file, send
from src.sales_tools import build_payload


class _Response(BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class PayloadTests(unittest.TestCase):
    def test_payload_uses_openai_shape_default_model_and_privacy_filter(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop('OPENROUTER_MODEL', None)
            payload = build_payload('Geçen ay ne kadar sattım?')
        self.assertEqual(payload['model'], DEFAULT_OPENROUTER_MODEL)
        self.assertEqual(DEFAULT_OPENROUTER_MODEL, 'deepseek/deepseek-v4-flash')
        self.assertEqual(payload['max_tokens'], 2048)  # düşünme token'ları da bu sınıra dahil
        self.assertEqual(payload['messages'][1], {'role': 'user', 'content': 'Geçen ay ne kadar sattım?'})
        self.assertEqual([tool['function']['name'] for tool in payload['tools']], ['query'])
        self.assertEqual(payload['tool_choice'], 'auto')
        # fp4'e sıkıştıran sağlayıcılar dışarıda: değerlendirmede doğruluğu düşürdüler.
        # zdr + only: veriyi saklamayan iki ucuz sağlayıcı (Cohere, DeepInfra).
        self.assertEqual(payload['provider'], {'data_collection': 'deny', 'zdr': True,
                                               'only': ['cohere', 'deepinfra'],
                                               'sort': {'by': 'price', 'partition': 'none'},
                                               'quantizations': ['fp8', 'bf16']})
        self.assertNotIn('allow_fallbacks', payload['provider'])  # en ucuz yoksa bir üstüne geçebilsin
        for ollama_only in ('options', 'think', 'stream', 'num_ctx'):
            self.assertNotIn(ollama_only, payload)

    def test_model_comes_from_environment_when_not_given(self):
        with patch.dict(os.environ, {'OPENROUTER_MODEL': 'deepseek/deepseek-v4-flash-0731'}):
            self.assertEqual(build_payload('soru')['model'], 'deepseek/deepseek-v4-flash-0731')


class SendTests(unittest.TestCase):
    def test_reply_is_returned_unchanged_and_key_goes_only_in_the_header(self):
        reply = {'choices': [{'finish_reason': 'stop', 'message': {'content': 'merhaba'}}]}
        with patch('src.llm_openrouter.urlopen', return_value=_Response(json.dumps(reply).encode())) as opened:
            self.assertEqual(send({'model': 'm'}, api_key='sk-or-test'), reply)
        request = opened.call_args.args[0]
        self.assertEqual(request.get_header('Authorization'), 'Bearer sk-or-test')
        self.assertNotIn(b'sk-or-test', request.data)

    def test_missing_key_stops_before_any_request(self):
        with patch.dict(os.environ, {'OPENROUTER_API_KEY': ''}), \
                patch('src.llm_openrouter.load_env_file'), patch('src.llm_openrouter.urlopen') as opened:
            with self.assertRaises(ValueError):
                send({'model': 'm'})
        opened.assert_not_called()

    def test_http_error_gives_a_hint_without_the_response_body(self):
        body = BytesIO(b'{"error": "secret details sk-or-leak"}')
        error = HTTPError('https://openrouter.ai', 402, 'Payment Required', Message(), body)
        with patch('src.llm_openrouter.urlopen', side_effect=error):
            with self.assertRaises(RuntimeError) as caught:
                send({'model': 'm'}, api_key='sk-or-test')
        self.assertIn('HTTP 402', str(caught.exception))
        self.assertIn('no credits', str(caught.exception))
        self.assertNotIn('sk-or', str(caught.exception))

    def test_a_hung_request_is_sent_once_more(self):
        reply = {'choices': [{'finish_reason': 'stop', 'message': {'content': 'merhaba'}}]}
        answers = [TimeoutError(), _Response(json.dumps(reply).encode())]
        with patch('src.llm_openrouter.urlopen', side_effect=answers) as opened:
            self.assertEqual(send({'model': 'm'}, api_key='sk-or-test'), reply)
        self.assertEqual(opened.call_count, 2)

    def test_two_hung_requests_give_the_connection_error(self):
        with patch('src.llm_openrouter.urlopen', side_effect=[TimeoutError(), TimeoutError()]) as opened:
            with self.assertRaises(RuntimeError) as caught:
                send({'model': 'm'}, api_key='sk-or-test')
        self.assertEqual(opened.call_count, 2)
        self.assertIn('Cannot reach OpenRouter', str(caught.exception))


class EnvFileTests(unittest.TestCase):
    def test_env_file_is_loaded_without_overriding_existing_values(self):
        with TemporaryDirectory() as folder, patch.dict(os.environ, {'KEEP_ME': 'shell'}, clear=False):
            env = Path(folder) / '.env'
            env.write_text('# yorum\nTEST_OR_KEY= sk-or-abc \nKEEP_ME=file\nEMPTY_ONE=\n', encoding='utf-8')
            os.environ.pop('TEST_OR_KEY', None)
            load_env_file(env)
            self.assertEqual(os.environ['TEST_OR_KEY'], 'sk-or-abc')  # baştaki boşluk temizlenir
            self.assertEqual(os.environ['KEEP_ME'], 'shell')
            self.assertNotIn('EMPTY_ONE', os.environ)
            os.environ.pop('TEST_OR_KEY', None)


if __name__ == '__main__':
    unittest.main()
