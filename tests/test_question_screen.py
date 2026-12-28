"""Soru ekranı: sayfa ve dosyaları API'den gelir, ekranın yolladığı istekler API'nin beklediği gibidir."""
from datetime import datetime
from pathlib import Path
import re
import tempfile
import unittest

from fastapi.testclient import TestClient

from src.api import WEB, create_app
from src.contracts_v2 import Figure, Selection
from src.query_trend import MONTH_NAMES
from src.trendyol_answers import AnswerButton, TrendyolAnswer, TrendyolQuestion
from tools.question_screen import MONTHS, add_entry, load_store, statement_rows


class PageTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.app = create_app(Path(temporary.name) / 'store')
        self.client = TestClient(self.app, base_url='http://localhost')
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    def test_the_page_and_every_file_it_uses_are_served(self):
        page = self.client.get('/')
        self.assertEqual(page.status_code, 200)
        self.assertIn('text/html', page.headers['content-type'])
        files = re.findall(r'(?:src|href)="([^"]+)"', page.text)
        self.assertEqual(len(files), 2)
        for path in files:
            self.assertEqual(self.client.get(path).status_code, 200, path)

    def test_the_page_runs_only_its_own_files(self):
        page = self.client.get('/')
        policy = page.headers['content-security-policy']
        self.assertIn("script-src 'self'", policy)
        self.assertNotIn('unsafe', policy)
        self.assertNotIn('//', ''.join(re.findall(r'(?:src|href)="([^"]+)"', page.text)))
        self.assertNotRegex(page.text, r'<script>|<style>|\son\w+=')

    def test_only_the_web_folder_is_served(self):
        for path in ('/web/../api.py', '/web/%2e%2e/api.py', '/web/..%5capi.py', '/web/'):
            self.assertEqual(self.client.get(path).status_code, 404, path)

    def test_the_page_opens_without_a_session_but_questions_need_one(self):
        self.assertEqual(self.client.post('/v1/trendyol/questions', json={'question': 'x'}).status_code, 401)

    def test_the_script_uses_real_endpoints_and_fields(self):
        script = (WEB / 'question.js').read_text(encoding='utf-8')
        paths = set(self.app.openapi()['paths'])
        used = set(re.findall(r"fetch\('([^']+)'", script))
        self.assertEqual(used, {'/v1/sessions', '/v1/trendyol/questions'})
        self.assertLessEqual(used, paths)
        self.assertIn('{ question, new_conversation: newConversation }', script)
        self.assertEqual(set(TrendyolQuestion.model_fields), {'question', 'new_conversation'})
        self.assertNotIn('innerHTML', script)  # ürün adı HTML olarak çalışmasın

    def test_the_buttons_use_the_fields_the_api_sends(self):
        script = (WEB / 'question.js').read_text(encoding='utf-8')
        self.assertLessEqual(set(re.findall(r'body\.(\w+)', script)) - {'code', 'detail'}, set(TrendyolAnswer.model_fields))
        self.assertLessEqual(set(re.findall(r'item\.(\w+)', script)) - {'disabled'}, set(AnswerButton.model_fields))
        AnswerButton(label='x', action='upload_file')  # ekranın gizlediği düğmenin adı

    def test_the_month_table_uses_the_fields_and_names_the_api_sends(self):
        script = (WEB / 'question.js').read_text(encoding='utf-8')
        self.assertLessEqual(set(re.findall(r'selection\??\.(\w+)', script)), set(Selection.model_fields))
        self.assertIn('{ label, value } of selection.answer', script)
        self.assertLessEqual({'label', 'value', 'metric'}, set(Figure.model_fields))
        self.assertIn("selection?.kind !== 'trend' || selection.answer[0]?.metric !== 'payout'", script)
        names = re.search(r'const MONTHS = \[([^\]]+)\]', script)[1]
        self.assertEqual(re.findall(r"'([^']+)'", names), list(MONTH_NAMES))

    def test_the_input_limit_is_the_api_limit(self):
        limit = int(re.search(r'maxlength="(\d+)"', self.client.get('/').text)[1])
        TrendyolQuestion(question='a' * limit)
        with self.assertRaises(ValueError):
            TrendyolQuestion(question='a' * (limit + 1))

    def test_without_files_the_answer_is_a_turkish_sentence_with_a_code(self):
        token = self.client.post('/v1/sessions').json()['access_token']  # ekran da gövdesiz yollar
        response = self.client.post('/v1/trendyol/questions', json={'question': 'x', 'new_conversation': True},
                                    headers={'Authorization': f'Bearer {token}'})
        self.assertEqual((response.status_code, response.json()['code']), (409, 'files_missing'))


class SampleStoreTests(unittest.TestCase):
    def test_rows_cover_four_months_and_never_the_future(self):
        for today in (datetime(2026, 12, 26), datetime(2027, 2, 3)):
            days = [values[0] for values in statement_rows(today)]
            self.assertLess(max(days), today)
            self.assertEqual(len({(day.year, day.month) for day in days}), MONTHS)

    def test_the_sample_store_is_ready_for_questions(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as name:
            app = create_app(Path(name) / 'store')
            token = load_store(app, Path(name), datetime(2026, 12, 26))
            add_entry(app, token)
            with TestClient(app, base_url='http://localhost') as client:
                status = client.get('/v1/trendyol', headers={'Authorization': f'Bearer {token}'}).json()
                self.assertEqual(status['status'], 'ready')
                self.assertIn(token, client.get('/deneme').text)


if __name__ == '__main__':
    unittest.main()
