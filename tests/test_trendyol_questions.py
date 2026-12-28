"""Yüklenmiş Trendyol verisine API'den Türkçe soru ve genel bakış. Dosyalar sentetik, modelin yerinde sahte cevap."""
from datetime import datetime, timezone
import json
from unittest.mock import patch

from fastapi.testclient import TestClient

from src.api import create_app
from src.trendyol_answers import MODEL_DOWN
from src.sales_tools import NO_PROFIT, NO_PROFIT_BUTTON, NO_RETURN_COST, NO_RETURN_COST_BUTTON, RETURN_COST_LEAD, WHICH_MONTH
from tests.test_trendyol_api import STATEMENT_HEADER, STATEMENT_ROWS, FolderCase, row, workbook

JANUARY = {'type': 'month', 'month': 1}
FEBRUARY = {'type': 'month', 'month': 2}


class QuestionCase(FolderCase):
    def setUp(self):
        super().setUp()
        self.now = datetime(2026, 3, 2, 12, tzinfo=timezone.utc)
        self.calls, self.sent = [], []
        self.app = create_app(self.folder / 'store', clock=lambda: self.now, transport=self.model)
        self.client = TestClient(self.app, base_url='http://localhost', raise_server_exceptions=False)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        self.headers = self.session()

    def model(self, payload):
        """Sahte model: self.calls'taki sorguları yazar; metinse araçsız cevap, istisnaysa bağlantı hatası."""
        self.sent.append(payload)
        if isinstance(self.calls, Exception):
            raise self.calls
        if isinstance(self.calls, str):
            return {'choices': [{'finish_reason': 'stop', 'message': {'content': self.calls}}]}
        return {'choices': [{'finish_reason': 'tool_calls', 'message': {'content': '', 'tool_calls': [
            {'id': f'c{i}', 'type': 'function', 'function': {'name': 'query', 'arguments': json.dumps(call)}}
            for i, call in enumerate(self.calls)]}}]}

    def session(self):
        return {'Authorization': 'Bearer ' + self.client.post('/v1/sessions', json={}).json()['access_token']}

    def load(self):
        # Yükleme burada aynı süreçte: ayrı süreçte okunması test_trendyol_api'de denendi.
        with (patch('src.trendyol_store.execute', lambda job, *args: job(*args)),
              patch('src.owned_datasets.execute', lambda job, *args: job(*args))):
            for path in (self.statement, self.products):
                response = self.client.post('/v1/trendyol/files', headers=self.headers, content=path.read_bytes())
                self.assertEqual(response.status_code, 200, response.text)

    def post(self, question, headers=None, **body):
        return self.client.post('/v1/trendyol/questions', headers=headers or self.headers,
                                json={'question': question, **body})

    def ask(self, question, *calls, **body):
        self.calls = list(calls)
        response = self.post(question, **body)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def overview(self, **params):
        return self.client.get('/v1/trendyol/overview', headers=self.headers, params=params)


class QuestionTests(QuestionCase):
    def test_an_answer_has_sentences_buttons_table_and_chart_as_separate_fields(self):
        self.load()
        answer = self.ask('Ocakta en çok satan ürünler', {'metric': 'sales', 'period': JANUARY, 'group_by': 'product'})
        self.assertEqual(answer['status'], 'ok')
        self.assertIn("Ocak'ta en çok para getiren ürün Lamba", answer['text'])
        self.assertNotIn(' · ', answer['text'])  # satırlar tabloda
        self.assertEqual(answer['selection']['table']['rows'][0]['label'], 'Lamba')
        self.assertEqual(answer['selection']['chart']['type'], 'hbar')
        self.assertTrue(answer['buttons'])
        self.assertTrue(all(button['label'] and button['action'] for button in answer['buttons']))
        self.assertTrue(answer['details'])

    def test_the_model_sees_the_question_and_earlier_choices_but_no_figures_or_names(self):
        self.load()
        self.ask('Ocakta en çok satan ürünler', {'metric': 'sales', 'period': JANUARY, 'group_by': 'product'})
        self.ask('Peki Şubat?', {'metric': 'sales', 'period': FEBRUARY, 'group_by': 'product'})
        sent = json.dumps(self.sent[1]['messages'][1:], ensure_ascii=False)
        self.assertIn('Ocakta en çok satan ürünler', sent)
        for secret in ('Lamba', 'Vazo', 'BRK-1', ' TL'):
            self.assertNotIn(secret, sent)
        self.ask('Şubatta ne kadar sattım', {'metric': 'sales', 'period': FEBRUARY}, new_conversation=True)
        self.assertEqual(len(self.sent[2]['messages']), 2)  # sistem + soru

    def test_a_question_without_a_period_offers_periods_with_figures(self):
        self.load()
        self.now = datetime(2026, 2, 25, tzinfo=timezone.utc)
        answer = self.ask('Ne kadar sattım?', {'metric': 'sales', 'period': {'type': 'unspecified'}})
        self.assertEqual((answer['status'], answer['selection']), ('needs_clarification', None))
        month = next(option for option in answer['period_options'] if option['label'] == 'Bu ay')
        self.assertEqual((month['value'], month['remaining']), (300, 300))

    def test_an_answer_without_a_tool_and_a_period_the_model_misplaced(self):
        self.load()
        self.calls = 'İptal oranını hesaplayamıyorum: dosyanızda iptal edilen siparişler yok.'
        answer = self.post('İptal oranım ne?').json()
        self.assertEqual((answer['status'], answer['text']), ('needs_clarification', self.calls))
        answer = self.ask("Ocak'ta ne kadar sattım?", {'metric': 'sales', 'period': FEBRUARY})
        self.assertEqual(answer['status'], 'needs_clarification')
        self.assertIsNone(answer['selection'])

    def test_yesterday_follows_the_clock_of_turkey(self):
        self.load()
        self.now = datetime(2026, 2, 20, 21, 30, tzinfo=timezone.utc)  # Türkiye'de 21 Şubat 00.30
        answer = self.ask('Dün ne kadar sattım?', {'metric': 'sales', 'period': {'type': 'relative_day', 'days_ago': 1}})
        self.assertEqual(answer['selection']['period'], {'start': '2026-02-20', 'end': '2026-02-20'})

    def test_missing_files_stop_before_the_model(self):
        response = self.post('Ne kadar sattım?')
        self.assertEqual((response.status_code, response.json()['code']), (409, 'files_missing'))
        self.assertIn('İki dosya', response.json()['detail'])
        self.assertEqual(self.overview().status_code, 409)
        self.assertEqual(self.sent, [])

    def test_a_model_failure_is_a_turkish_503_and_the_question_is_not_logged(self):
        self.load()
        for failure in (RuntimeError('OpenRouter request failed (HTTP 429)'), ValueError('bozuk cevap: gizli soru')):
            self.calls = failure
            with self.assertLogs('src.trendyol_answers', 'ERROR') as logs:
                response = self.post('gizli soru')
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.json(), {'detail': MODEL_DOWN, 'code': 'model_unavailable'})
            self.assertNotIn('gizli', ''.join(logs.output))

    def test_a_calculation_failure_is_a_turkish_answer_and_time_limits_keep_their_status(self):
        self.load()
        self.calls = [{'metric': 'sales', 'period': JANUARY}]
        with (patch('src.trendyol_answers.execute', side_effect=KeyError('gizli ürün')),
              self.assertLogs('src.trendyol_answers', 'ERROR') as logs):
            response = self.post('Ocakta ne kadar sattım?')
        self.assertEqual((response.status_code, response.json()['code']), (422, 'not_answered'))
        self.assertNotIn('gizli', ''.join(logs.output))
        from src.resources import ComputationTimeout
        with patch('src.trendyol_answers.execute', side_effect=ComputationTimeout('x')):
            self.assertEqual(self.post('Ocakta ne kadar sattım?').status_code, 504)

    def test_waiting_for_the_model_does_not_block_other_work(self):
        self.load()
        seen = []

        def slow(payload):
            seen.append(self.overview().status_code)  # model beklenirken başka bir istek hesap yapabiliyor
            return QuestionCase.model(self, payload)
        self.app.state.datasets.trendyol_answers._transport = slow
        self.ask('Ocakta ne kadar sattım?', {'metric': 'sales', 'period': JANUARY})
        self.assertEqual(seen, [200])

    def test_data_deleted_while_the_model_was_thinking_stays_deleted(self):
        self.load()

        def deleting(payload):
            self.client.delete('/v1/trendyol', headers=self.headers)
            return QuestionCase.model(self, payload)
        self.app.state.datasets.trendyol_answers._transport = deleting
        self.calls = [{'metric': 'sales', 'period': JANUARY}]
        self.assertEqual(self.post('Ocakta ne kadar sattım?').status_code, 409)
        self.assertEqual([p for p in (self.folder / 'store' / 'trendyol').rglob('*') if p.is_file()], [])

    def test_bad_requests_and_other_sessions(self):
        self.load()
        self.assertEqual(self.post('   ').status_code, 422)
        self.assertEqual(self.post('x' * 501).status_code, 422)
        self.assertEqual(self.post('Ne kadar sattım?', headers=self.session()).status_code, 409)
        self.assertEqual(self.post('Ne kadar sattım?', headers={'X': 'y'}).status_code, 401)
        self.assertEqual(self.client.get('/v1/trendyol/overview').status_code, 401)
        self.assertEqual(self.sent, [])

    def test_a_product_with_no_sales_in_the_last_month_is_not_called_the_best_seller(self):
        sales = [('BRK-1', 1, 1, 2000), ('BRK-1', 1, 20, 1500), ('BRK-2', 2, 10, 400), ('BRK-2', 3, 1, 100)]
        self.statement = workbook(self.folder, 's', STATEMENT_HEADER, [
            row(datetime(2026, month, day), 'Satış', credit=amount, order=f'S-{i}', barcode=code,
                order_day=datetime(2026, month, day)) for i, (code, month, day, amount) in enumerate(sales)])
        self.load()
        answer = self.ask('En çok satan ürünümün aylık satışı', {
            'metric': 'sales', 'period': {'type': 'unspecified'}, 'group_by': 'month', 'breakdown': 'product', 'limit': 1})
        self.assertIn("Şubat'ta hiç satışı yok", answer['text'])
        self.assertNotIn('0 adet', answer['text'])

    def test_a_month_in_detail_is_one_short_answer(self):
        """28 Aralık: 'Bir ayı ayrıntılı göster' → 'ocak' eski uzun raporu getiriyordu (model sekize kadar hesap istiyor)."""
        self.load()
        self.ask('Şubatta ne kadar sattım', {'metric': 'sales', 'period': FEBRUARY})
        sent = len(self.sent)
        asked = self.ask('Bir ayı ayrıntılı göster')
        self.assertEqual((asked['status'], asked['text'], len(self.sent)), ('needs_clarification', WHICH_MONTH, sent))
        self.assertIn('Ocak ayını ayrıntılı göster', [button['label'] for button in asked['buttons']])
        many = [{'metric': metric, 'period': JANUARY} for metric in ('sales', 'profit', 'units', 'orders', 'returns')]
        many.append({'metric': 'sales', 'period': JANUARY, 'group_by': 'product'})
        month = self.ask('ocak', *many)
        self.assertEqual(len(self.sent), sent)  # ay adını Python okur
        self.assertEqual(month['status'], 'ok')
        self.assertIn("Ocak'ta 1.500 TL sattınız", month['text'])
        self.assertIn('alacaksınız', month['text'])
        self.assertTrue(month['selection']['table']['rows'])
        for answer in (month, self.ask('Ocak ayını ayrıntılı göster', *many, new_conversation=True)):
            self.assertEqual(answer['text'], month['text'])
            self.assertLessEqual(len(answer['text'].splitlines()), 7)
            self.assertNotRegex(answer['text'], 'Dayanak|Analiz|──')
            self.assertNotIn(NO_PROFIT, answer['text'])

    def test_many_figures_in_one_question_stay_short_and_none_is_dropped(self):
        self.load()
        calls = [{'metric': metric, 'period': JANUARY} for metric in ('sales', 'orders', 'returns')]
        answer = self.ask("Ocak'ta satışım, sipariş sayım ve iadelerim ne kadar?", *calls)
        self.assertTrue(answer['selection'])
        self.assertNotRegex(answer['text'], 'Dayanak|Analiz|──')
        self.assertRegex(answer['text'], 'sipariş')
        self.assertRegex(answer['text'], 'iade')
        answer = self.ask("Ocak'ta satışım, sipariş sayım ve kârım ne kadar?", *calls[:2], {'metric': 'profit', 'period': JANUARY})
        self.assertTrue(answer['text'].endswith(NO_PROFIT))
        self.assertNotRegex(answer['text'], 'Dayanak|Analiz|──')

    def test_the_cost_of_returns_names_the_returns_and_says_they_are_not_the_cost(self):
        self.load()
        returns = lambda period, **more: {'metric': 'returns', 'period': period, **more}  # noqa: E731
        cost = 'müşteriye geri ödenen satış parasıdır; masrafınız değildir.'
        plain = self.ask("Şubat'ta kaç iade geldi?", returns(FEBRUARY))
        self.assertNotIn('mal olduğunu', plain['text'])
        self.assertTrue(plain['selection']['answer'][0]['value'])
        for question in ("Şubat'ta iadeler bana kaça mal oldu?", 'Peki Şubat?'):  # ikincisi maliyet sorusunun takibi
            with self.subTest(question=question):
                answer = self.ask(question, returns(FEBRUARY))
                self.assertEqual(answer['text'].splitlines(), [
                    RETURN_COST_LEAD, f"{plain['text'].splitlines()[0]} Bu, {cost}"])
                self.assertTrue(answer['selection']['table']['rows'])
        compared = self.ask("Şubat'ta iadeler Ocak'a göre kaça mal oldu?", returns(FEBRUARY, compare_to=JANUARY))
        self.assertEqual(compared['text'].splitlines()[-2:], [RETURN_COST_LEAD, f'İade tutarı {cost}'])
        undated = self.ask('İadeler bana kaça mal oldu?', returns({'type': 'unspecified'}))  # dönem sorulmaz
        self.assertEqual((undated['text'], undated['selection']), (NO_RETURN_COST, None))
        self.assertEqual([button['label'] for button in undated['buttons']], [NO_RETURN_COST_BUTTON])

    def test_a_profit_question_says_what_is_missing_and_offers_the_payout(self):
        self.load()
        answer = self.ask('Ocakta kâr ettim mi?', {'metric': 'profit', 'period': JANUARY})
        self.assertEqual((answer['status'], answer['text']), ('unavailable', NO_PROFIT))
        self.assertEqual([button['label'] for button in answer['buttons']], [NO_PROFIT_BUTTON])
        both = self.ask('Ocakta satışım ve kârım?', {'metric': 'sales', 'period': JANUARY},
                        {'metric': 'profit', 'period': JANUARY})
        self.assertIn("Ocak'ta", both['text'])
        self.assertTrue(both['text'].endswith(NO_PROFIT))


class EarlierOrdersTests(QuestionCase):
    """Ocak'ta başlayan ekstrede, Aralık'ta verilmiş siparişlerin Ocak'ta işlenen satırları."""

    def setUp(self):
        super().setUp()
        order = {'order': 'E-1', 'order_day': datetime(2025, 12, 20)}
        self.statement = workbook(self.folder, 'e', STATEMENT_HEADER, [
            *STATEMENT_ROWS, row(datetime(2026, 1, 6), 'Satış', credit=900, barcode='BRK-1', **order),
            row(datetime(2026, 1, 9), 'İade', debit=900, barcode='BRK-1', **order)])
        self.load()

    def test_the_half_month_before_the_statement_is_not_a_month_of_sales(self):
        trend = self.ask('Aylık satışım', {'metric': 'sales', 'period': {'type': 'unspecified'}, 'group_by': 'month'})
        self.assertNotIn('2025-12', json.dumps(trend['selection']))
        december = self.ask('Aralık 2025 satışım', {'metric': 'sales', 'period': {'type': 'month', 'month': 12, 'year': 2025}})
        self.assertEqual(december['status'], 'unavailable')
        found = self.overview().json()
        self.assertEqual((found['months'], found['sales']['amount']), (['2026-01', '2026-02'], 1800.5))
        self.assertTrue(any("1 Ocak 2026'dan önce verilmiş siparişlerden 900 TL" in note for note in found['notes']), found['notes'])

    def test_its_return_still_counts_on_the_day_it_came_back_and_the_totals_match(self):
        back = self.ask('Ocakta kaç iade geldi', {'metric': 'returns', 'period': JANUARY})
        self.assertIn(900, [row['returned_sales'] for row in back['selection']['table']['rows']]
                      + [figure['value'] for figure in back['selection']['answer']])
        check = self.client.get('/v1/trendyol', headers=self.headers).json()['check']
        self.assertTrue(check['matches'])
        self.assertIn('2.700,50 TL satış', check['text'])


class OverviewTests(QuestionCase):
    def test_the_whole_statement(self):
        self.load()
        found = self.overview().json()
        status = self.client.get('/v1/trendyol', headers=self.headers).json()
        self.assertIn('1.800,50 TL satış ve 500,50 TL iade', status['check']['text'])
        self.assertEqual((found['sales']['amount'], found['sales']['remaining']), (1800.5, 1300))
        self.assertEqual(found['sales']['returned']['sales'], 500.5)
        self.assertEqual(found['months'], ['2026-01', '2026-02'])
        self.assertEqual(found['unfinished_month'], '2026-02')
        self.assertEqual(round(sum(row['sales'] for row in found['monthly']), 2), 1800.5)
        self.assertEqual(self.sent, [])  # modele gitmez

    def test_the_flow_adds_up_to_the_payout(self):
        self.load()
        payout = self.overview().json()['payout']
        self.assertAlmostEqual(sum(row['amount'] for row in payout['flow']), payout['amount'], 2)
        kept = sum(row['amount'] for row in payout['flow'] if row['label'] in ('sales', 'returns'))
        self.assertAlmostEqual(kept - payout['deductions'], payout['amount'], 2)
        self.assertEqual(payout['deduction_rate'], round(payout['deductions'] * 100 / kept, 1))

    def test_a_month_shows_the_same_figures_as_the_answers(self):
        self.load()
        found = self.overview(month='2026-01').json()
        figure = lambda *calls: self.ask('Ocak', *calls)['selection']['answer'][0]['value']  # noqa: E731
        self.assertEqual(found['sales']['amount'], figure({'metric': 'sales', 'period': JANUARY}))
        self.assertEqual(found['sales']['units'], figure({'metric': 'units', 'period': JANUARY}))
        self.assertEqual(found['sales']['orders'], figure({'metric': 'orders', 'period': JANUARY}))
        self.assertEqual(found['sales']['return_rate'], figure({'metric': 'return_rate', 'period': JANUARY}))
        self.assertEqual(found['payout']['amount'], figure({'metric': 'payout', 'period': JANUARY}))
        self.assertEqual(found['top_products']['rows'][0]['label'], 'Lamba')
        self.assertEqual(len(found['monthly']), 2)  # aylık seyir her zaman dosyanın tamamı

    def test_a_month_outside_the_file(self):
        self.load()
        response = self.overview(month='2025-03')
        self.assertEqual((response.status_code, response.json()['code']), (404, 'unknown_month'))
        self.assertEqual(self.overview(month='Mart').status_code, 422)
