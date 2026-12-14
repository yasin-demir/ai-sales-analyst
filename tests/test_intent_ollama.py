"""Offline local-provider contract checks, before connecting it to analytics."""
import json
import contextlib
from datetime import date
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from src.intent_ollama import (
    answer_natural_language, interpret_question, _send,
    CURRENT_RETURNS, PRODUCT_EXPENSE, PRODUCT_PROFIT, PRODUCT_QUANTITY, PRODUCT_RETURNS,
)
from src.sales_assistant import READY


def response(decision=READY):
    return {'done': True, 'done_reason': 'stop', 'message': {'content': json.dumps({'decision': decision})}}


class OllamaTests(unittest.TestCase):
    def test_local_cli_reaches_analytics_without_key_or_cloud_fallback(self):
        from src.cli import main
        examples = Path(__file__).resolve().parents[1] / 'examples'
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {}, clear=True), \
                patch('src.intent_ollama._send', return_value=response()) as local, \
                patch('src.intent_ai._send') as cloud, contextlib.redirect_stdout(io.StringIO()) as stdout:
            output = Path(directory) / 'answer.json'
            code = main(['ask-ai', str(examples / 'completed_months_sales.csv'),
                         '--config', str(examples / 'completed_months_mapping.json'),
                         '--reference-date', '2026-11-06', '--provider', 'ollama',
                         '--question', 'Son iki tamamlanmış ayı karşılaştır', '--output', str(output)])
            self.assertEqual(code, 0)
            self.assertIn('%20,00', stdout.getvalue())
            self.assertIn('%25,00', stdout.getvalue())
            self.assertEqual(json.loads(output.read_text(encoding='utf-8'))['status'], 'ok')
            local.assert_called_once()
            cloud.assert_not_called()

    def test_without_api_key_and_bounded_memory_payload(self):
        calls = []
        with patch.dict(os.environ, {}, clear=True):
            result = interpret_question('Son iki tamamlanmış ayı karşılaştır',
                                        transport=lambda payload: calls.append(payload) or response())
        self.assertEqual(result, READY)
        self.assertEqual(calls[0]['model'], 'qwen3:4b-instruct')
        self.assertFalse(calls[0]['think'])
        self.assertFalse(calls[0]['stream'])
        self.assertEqual(calls[0]['options']['num_ctx'], 4096)
        self.assertEqual(calls[0]['format']['type'], 'object')

    def test_local_model_intent_reaches_sales_driver_breakdown(self):
        examples=Path(__file__).resolve().parents[1]/'examples'
        from src.importing import ImportConfig
        result=answer_natural_language(examples/'order_change_sales.csv',
            ImportConfig.load(examples/'order_change_mapping.json'),
            'Son iki tamamlanmış ayda satış artışı sipariş sayısından mı geldi?',
            date(2026,3,5),transport=lambda *_:response())
        self.assertEqual(result['status'],'ok')
        self.assertIn('Sipariş sayısı katkısı: -250,00 TRY',result['text'])
        self.assertIn('ortalama sipariş tutarı katkısı: +450,00 TRY',result['text'])

    def test_interactive_cli_preserves_period_and_matches_a_barcode_across_name_changes(self):
        from src.cli import main
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'sales.csv'
            source.write_text(
                'date,sales,profit,barcode,name,quantity\n'
                '2026-09-10,100,30,001,Babet eski,3\n'
                '2026-09-12,100,20,002,Topuklu,2\n'
                '2026-10-10,100,10,001,Babet yeni,1\n'
                '2026-10-12,100,25,002,Topuklu,2\n'
                '2026-11-10,500,500,001,Babet yeni,8\n', encoding='utf-8')
            config = Path(directory) / 'mapping.json'
            config.write_text(json.dumps({'mapping': {
                'date': 'date', 'sales': 'sales', 'profit': 'profit',
                'product_id': 'barcode', 'product': 'name', 'quantity': 'quantity',
            }, 'mapping_reviewed': True, 'currency': 'TRY'}), encoding='utf-8')
            output = Path(directory) / 'answer.json'
            intro = {'done': True, 'message': {'content': json.dumps({'intro': 'İşte hesabın dayanağı.'})}}
            with patch('src.intent_ollama._send', side_effect=[
                response(), response(PRODUCT_PROFIT), intro, response(PRODUCT_QUANTITY), intro,
            ]) as ollama, patch('builtins.input', side_effect=['Peki hangi ürünlerde?', 'Evet, adedine bakalım', '']), \
                    contextlib.redirect_stdout(io.StringIO()) as stdout:
                status = main(['ask-ai', str(source), '--config', str(config), '--provider', 'ollama',
                               '--reference-date', '2026-11-06', '--interactive',
                               '--question', 'Son iki tamamlanmış ayı karşılaştır.', '--output', str(output)])
            self.assertEqual(status, 0)
            text = stdout.getvalue()
            self.assertIn('İşte hesabın dayanağı.', text)
            self.assertIn('001: 30,00 → 10,00 TRY; fark -20,00 TRY.', text)
            self.assertIn('Diğer ürünlerin toplam farkı: +5,00 TRY', text)
            self.assertIn('net satış adedi 3 → 1', text)
            self.assertNotIn('Babet yeni', text)
            data = json.loads(output.read_text(encoding='utf-8'))
            self.assertEqual(data['periods']['baseline_start'], '2026-09-01')
            self.assertEqual(data['periods']['current_end'], '2026-10-31')
            self.assertEqual(data['change'], -2)
            self.assertIn('Kâr farkı en çok hangi ürünlerden geldi, bakalım mı?', text)
            self.assertIn('Net kârın Eylül ayında 50 TL, Ekim ayında 35 TL oldu. Böylece önceki aya göre 15 TL azaldı.', text)
            self.assertIn('Satış toplamın iki ayda da 200 TL oldu.', text)
            self.assertRegex(text, r'Ay +Toplam satış +Net kâr\n')
            self.assertRegex(text, r'Eylül 2026 +200 TL +50 TL\n')
            self.assertRegex(text, r'Ekim 2026 +200 TL +35 TL\n')
            self.assertLess(text.index('Net kârın Eylül ayında'), text.index('Dosyadaki aylık toplamlar'))
            self.assertNotIn('eksiksiz kapsadığı', text)
            self.assertNotIn('Period lengths differ', text)
            self.assertNotIn('Sales-change drivers are unavailable', text)
            self.assertIn('Önceki doğrulanmış yanıttaki öneri: product_profit_change.',
                          ollama.call_args_list[1].args[0]['messages'][0]['content'])
            self.assertIn('Önceki doğrulanmış yanıttaki öneri: product_quantity.',
                          ollama.call_args_list[3].args[0]['messages'][0]['content'])
            self.assertNotIn('Babet yeni', ollama.call_args_list[2].args[0]['messages'][-1]['content'])

    def test_category_profit_followup_explains_differences_in_the_same_period(self):
        from src.importing import ImportConfig

        config = ImportConfig(mapping={'date': 'date', 'sales': 'sales', 'profit': 'Profit', 'category': 'category',
                                       'product': 'product'},
                              mapping_reviewed=True, currency='TRY')
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'sales.csv'
            source.write_text('date,sales,Profit,category,product\n2026-09-01,40000,10000,A,A1\n2026-09-02,60000,2000,B,B1\n'
                              '2026-10-01,50000,1000,A,A1\n2026-10-02,70000,3000,B,B1\n'
                              '2026-11-01,99999,99999,A,A2\n', encoding='utf-8')
            initial = answer_natural_language(source, config, 'Son iki tamamlanmış ayda kâr nasıl değişti?',
                                              date(2026, 11, 28), transport=lambda _: response())
            followup = answer_natural_language(source, config, 'kategoriler', date(2026, 11, 28), previous=initial)
            products = answer_natural_language(source, config, 'ürünler', date(2026, 11, 28), previous=followup)
        self.assertIn('8.000 TL azaldı', initial['text'])
        self.assertIn('“Profit” tutarlarını', initial['text'])
        self.assertIn('Yorum: Satış artarken kâr düştü.', initial['text'])
        self.assertIn('%12,00 seviyesinden %3,33 seviyesine düştü', initial['text'])
        self.assertIn('Sonraki adım: Kâr farkının hangi kategorilerde', initial['text'])
        self.assertEqual(followup['periods'], initial['periods'])
        self.assertEqual(followup['results'][0]['change'], -8000)
        self.assertEqual(followup['results'][0]['categories'][0]['category'], 'A')
        self.assertEqual(followup['results'][0]['categories'][0]['change'], -9000)
        self.assertEqual(followup['results'][0]['remaining_change'], 1000)
        self.assertEqual(products['category'], 'A')
        self.assertEqual(products['periods'], initial['periods'])
        self.assertEqual([row['product'] for row in products['results'][0]['products']], ['A1'])
        self.assertIn('En büyük kâr düşüşü A1 ürününde', products['text'])

    def test_product_answer_explains_missing_product_mapping(self):
        from src.importing import ImportConfig
        examples = Path(__file__).resolve().parents[1] / 'examples'
        config = ImportConfig.load(examples / 'completed_months_mapping.json')
        config.mapping.pop('product', None)
        config.mapping.pop('product_id', None)
        result = answer_natural_language(examples / 'completed_months_sales.csv', config,
                                         'Son iki tamamlanmış ayda kâr hangi ürünlerde düştü?',
                                         date(2026, 11, 6), transport=lambda _: response(PRODUCT_PROFIT))
        self.assertEqual(result['status'], 'unavailable')
        self.assertIn('ürün kimliği veya ürün adı gerekli', result['text'])
        with self.assertRaises(ValueError):
            interpret_question('Evet', transport=lambda _: response(PRODUCT_QUANTITY))

    def test_expense_question_explains_total_and_share_leaders_with_different_sales(self):
        from src.importing import ImportConfig
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'products.csv'
            path.write_text('date,order_id,product_id,quantity,sales,product_cost,commission,shipping_cost\n'
                            '2026-02-08,O1,A,100,40000,26000,4000,2000\n'
                            '2026-02-10,O2,B,120,24000,12000,2400,2760\n'
                            '2026-03-01,O3,B,150,42000,10000,1000,1000\n', encoding='utf-8')
            columns = ('date', 'order_id', 'product_id', 'quantity', 'sales',
                       'product_cost', 'commission', 'shipping_cost')
            config = ImportConfig(mapping={name: name for name in columns}, mapping_reviewed=True, currency='TRY',
                                  contribution={name: 'line' for name in columns[-3:]})
            result = answer_natural_language(path, config, 'Geçen ay masraflar çıkınca üründen ne kaldı?',
                                             date(2026, 3, 5), transport=lambda _: response(PRODUCT_EXPENSE))
            detail = answer_natural_language(path, config, 'giderler', date(2026, 3, 5), previous=result)
        self.assertEqual(result['status'], 'ok')
        self.assertEqual(result['period'], {'start': '2026-02-01', 'end': '2026-02-28'})
        self.assertEqual([row['result'] for row in result['products']], [8000, 6840])
        self.assertIn('En çok para bırakan ürün\nA ürününden giderler çıktıktan sonra 8.000 TL kaldı.', result['text'])
        self.assertIn('Satışına göre daha çok para bırakan ürün\nB ürününden 6.840 TL kaldı.', result['text'])
        self.assertIn('Satış parasının %28,50 kadarı sende kaldı. A ürününde bu pay %20.', result['text'])
        self.assertRegex(result['text'], r'B +24.000 TL +12.000 TL +2.400 TL +2.760 TL +6.840 TL +%28,50')
        self.assertNotIn('100 TL', result['text'])
        self.assertNotIn('İki ürün de', result['text'])
        self.assertEqual(detail['period'], result['period'])
        self.assertRegex(detail['text'], r'Ürün maliyeti +38.000 TL')

    def test_expense_followup_keeps_period_and_allocates_shared_shipping_once(self):
        from src.importing import ImportConfig
        examples = Path(__file__).resolve().parents[1] / 'examples'
        path = examples / 'pilot_profitability.csv'
        config = ImportConfig.load(examples / 'pilot_profitability_mapping.json')
        initial = answer_natural_language(path, config, 'Son iki tamamlanmış ayı karşılaştır.',
                                              date(2026, 3, 5), transport=lambda _: response())
        self.assertEqual(initial['next_analysis'], PRODUCT_EXPENSE['analysis'])
        prompts = []
        result = answer_natural_language(
            path, config, 'Peki kargo ve komisyon çıkınca ne kaldı?', date(2026, 4, 5),
            previous=initial, transport=lambda payload: prompts.append(payload) or response(PRODUCT_EXPENSE),
        )
        self.assertEqual(result['period'], {'start': '2026-02-01', 'end': '2026-02-28'})
        self.assertEqual(sum(row['shipping_cost'] for row in result['products']), 5520)
        self.assertEqual(result['products'][0]['result'], 6840)
        self.assertIn('SKU-B ürününden giderler çıktıktan sonra 6.840 TL kaldı. '
                      'Satıştan kalan payı da %28,50 ile en yüksek.', result['text'])
        self.assertIn('İki ürün de 24.000 TL satış yaptı. SKU-B ürününden, SKU-A ürününe göre '
                      '4.440 TL daha fazla kaldı. SKU-B için ürün maliyeti 3.840 TL ve komisyon 600 TL daha düşük.',
                      result['text'])
        self.assertNotIn('Satışına göre daha çok para bırakan ürün', result['text'])
        self.assertIn('Önceki cevap son tamamlanmış ayı kapsıyor', prompts[0]['messages'][0]['content'])
        self.assertEqual(answer_natural_language(
            'missing.csv', ImportConfig(), 'Masraflar çıkınca ürünlerden ne kaldı?',
            date(2026, 3, 5), transport=lambda _: response(PRODUCT_EXPENSE),
        )['status'], 'unavailable')

    def test_returns_cli_shows_amount_and_row_count_without_inventing_units(self):
        from src.cli import main
        examples = Path(__file__).resolve().parents[1] / 'examples'
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'returns.json'
            with patch('src.intent_ollama._send', return_value=response(PRODUCT_RETURNS)) as model, \
                    contextlib.redirect_stdout(io.StringIO()) as stdout:
                status = main(['ask-ai', str(examples / 'returns_multi_currency.csv'),
                               '--config', str(examples / 'returns_mapping.json'),
                               '--returns-rule', str(examples / 'returns_negative_sales_rule.json'),
                               '--provider', 'ollama', '--reference-date', '2026-03-05',
                               '--question', 'Geçen ay hangi ürünlerden iade geldi?', '--output', str(output)])
            self.assertEqual(status, 0)
            self.assertIn('1 iade satırı', stdout.getvalue())
            self.assertIn('Dosyada iade adedi bilgisi yok.', stdout.getvalue())
            self.assertIn('100 TL', stdout.getvalue())
            self.assertNotIn('USD', stdout.getvalue())
            model.assert_called_once()
            data = json.loads(output.read_text(encoding='utf-8'))
            self.assertEqual(data['period'], {'start': '2026-02-01', 'end': '2026-02-28'})
            self.assertEqual(data['products'][0]['quantity'], None)
            self.assertRegex(stdout.getvalue(), r'4 +02\.02\.2026 +B +-100 TL')
            self.assertEqual(data['source_rows'], [{
                'record': 4, 'date': '2026-02-02', 'product': 'B', 'sales': -100.0, 'currency': 'TRY',
            }])

    def test_returns_and_cancellations_highlight_the_leader_and_offer_daily_records(self):
        from src.importing import ImportConfig
        from src.returns import product_returns_answer

        config = ImportConfig(mapping={'date': 'date', 'sales': 'sales', 'product': 'product', 'quantity': 'quantity'},
                             mapping_reviewed=True, currency='TRY')
        period = {'start': '2026-11-01', 'end': '2026-11-02'}
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'records.csv'
            source.write_text('date,sales,product,quantity\n2026-11-01,30,A,3\n2026-11-02,10,B,1\n',
                              encoding='utf-8')
            for event, label in (('return', 'iade'), ('cancellation', 'iptal')):
                with self.subTest(event=event):
                    listing = product_returns_answer(source, config, period, {'method': 'all_rows', 'event': event},
                                                     event=event)
                    detail = answer_natural_language(source, config, 'günlük', date(2026, 11, 2),
                                                     previous=listing)
                    self.assertIn(f'En yüksek {label} sayısı A ürününde (3 adet)', listing['text'])
                    self.assertEqual(detail['period'], period)
                    self.assertIn(f'gün gün {label} kayıtları', detail['text'])
                    self.assertRegex(detail['text'], r'2026-11-01 +TL +1 +30 TL')

    def test_status_marker_keeps_alignment_after_row_exclusion_and_respects_reference_day(self):
        from src.importing import ImportConfig
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'returns.csv'
            path.write_text('date,sales,product_id,quantity,status\n'
                            'bad,99,X,5,İADE\n'
                            '2026-02-01,-20,A,-2,İADE\n'
                            '2026-02-02,-3,A,1,DÜZELTME\n'
                            '2026-02-07,50,B,3,İade\n'
                            '2026-02-02,12,B,1,Satış\n', encoding='utf-8')
            config = ImportConfig(mapping={key: key for key in ('date', 'sales', 'product_id', 'quantity')},
                                  mapping_reviewed=True, allow_returns=True, currency='TRY', invalid_rows='exclude')
            result = answer_natural_language(
                path, config, 'Bu ay hangi ürünlerden iade geldi?', date(2026, 2, 5),
                returns_rule={'method': 'status', 'column': 'status', 'values': ['iade']},
                transport=lambda _: response(CURRENT_RETURNS),
            )
            self.assertEqual(result['status'], 'ok')
            self.assertEqual(result['period']['end'], '2026-02-05')
            self.assertEqual(result['products'], [{
                'product': 'A', 'label': 'A', 'currency': 'TRY', 'return_rows': 1, 'amount': 20.0, 'quantity': 2,
            }])
            self.assertIn('2 adet iade', result['text'])
            self.assertIn('1 dosya satırı hesaba katılmadı', result['text'])
            self.assertEqual(result['source_rows'][0]['record'], 2)
            self.assertEqual(result['source_rows'][0]['marker'], 'İADE')
            for method, expected_amount in [('negative_quantity', 20), ('all_rows', 35)]:
                with self.subTest(method=method):
                    result = answer_natural_language(
                        path, config, 'Bu ay hangi ürünlerden iade geldi?', date(2026, 2, 5),
                        returns_rule={'method': method}, transport=lambda _: response(CURRENT_RETURNS),
                    )
                    self.assertEqual(sum(row['amount'] for row in result['products']), expected_amount)
            result = answer_natural_language(path, config, 'Bu ay hangi ürünlerden iade geldi?',
                                             date(2026, 2, 5), transport=lambda _: response(CURRENT_RETURNS))
            self.assertEqual(result['status'], 'unavailable')
            self.assertIn('--returns-rule', result['text'])

    def test_cancellation_rule_keeps_cancellations_separate_from_returns(self):
        from src.cli import main

        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            path = folder / 'transactions.csv'
            path.write_text(
                'date,sales,product_id,quantity,status\n'
                '2026-02-01,-20,A,-2,C\n'
                '2026-02-02,-30,B,-3,İade\n'
                '2026-03-02,-5,A,-1,C\n',
                encoding='utf-8',
            )
            config = folder / 'mapping.json'
            config.write_text(json.dumps({
                'mapping': {field: field for field in ('date', 'sales', 'product_id', 'quantity')},
                'mapping_reviewed': True, 'allow_returns': True, 'currency': 'TRY',
            }), encoding='utf-8')
            rule = folder / 'cancellations.json'
            rule.write_text(json.dumps({'method': 'status', 'column': 'status', 'values': ['C'],
                                        'event': 'cancellation'}), encoding='utf-8')
            output = folder / 'answer.json'
            command = ['ask-ai', str(path), '--config', str(config), '--returns-rule', str(rule),
                       '--output', str(output), '--provider', 'ollama', '--reference-date', '2026-03-05', '--question']
            responses = [
                response({**PRODUCT_RETURNS, 'analysis': 'product_cancellations'}),
                response(PRODUCT_RETURNS),
            ]
            with patch('src.intent_ollama._send', side_effect=responses), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main([*command, 'Geçen ay hangi ürünler iptal edildi?']), 0)
                cancellations = json.loads(output.read_text(encoding='utf-8'))
                self.assertEqual(main([*command, 'Geçen ay hangi ürünlerden iade geldi?']), 2)
                returns = json.loads(output.read_text(encoding='utf-8'))
            self.assertEqual(cancellations['event'], 'cancellation')
            self.assertIn('iptal kayıtlarında 2 adet', cancellations['text'])
            self.assertIn('İptal kaydının dayanağı', cancellations['text'])
            self.assertNotIn('iade', cancellations['text'])
            self.assertEqual([row['product'] for row in cancellations['products']], ['A'])
            self.assertEqual(cancellations['source_rows'][0]['marker'], 'C')
            self.assertEqual(returns['status'], 'unavailable')
            self.assertEqual(returns['products'], [])
            self.assertIn('iade bilgisi gerekli', returns['text'])

    def test_trendyol_xlsx_alone_counts_deliveries_and_requests_in_different_months(self):
        from datetime import datetime
        from openpyxl import Workbook
        from src.cli import main
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'trendyol-iade.xlsx'
            workbook = Workbook()
            sheet = workbook.active
            sheet.append(['Barkod', 'Sipariş Numarası', 'İade Kargo Kodu', 'Sipariş Tarihi',
                          'İade Talep Tarihi', 'İade Satıcıya Teslim Edilme Tarihi'])
            sheet.append(['00123', '00045', 'K1', '24.02.2026 10:00',
                          '26.02.2026 13:25', datetime(2026, 3, 2, 9, 15)])
            sheet.append(['00124', '00046', 'K2', '22.02.2026 10:00', '28.02.2026 09:00', None])
            sheet.append(['00123', '00047', 'K3', '01.03.2026 10:00', '03.03.2026 09:00', '05.03.2026 14:30'])
            sheet.append(['00125', '00048', 'K4', '01.03.2026 10:00', '03.03.2026 09:00', '06.03.2026 10:00'])
            workbook.save(path)
            output = Path(directory) / 'answer.json'
            command = ['ask-ai', str(path), '--trendyol-returns', '--provider', 'ollama',
                       '--reference-date', '2026-03-05', '--output', str(output), '--question']
            with patch('src.intent_ollama._send', side_effect=[
                response({'status': 'ready', 'date_basis': 'received', 'period_rule': 'month_to_date'}),
                response({'status': 'ready', 'date_basis': 'requested', 'period_rule': 'last_complete_month'}),
            ]), contextlib.redirect_stdout(io.StringIO()) as stdout:
                self.assertEqual(main([*command, 'Bu ay hangi ürünlerden iade geldi?']), 0)
                delivered = json.loads(output.read_text(encoding='utf-8'))
                self.assertEqual(main([*command, 'Geçen ay hangi ürünler için talep açıldı?']), 0)
                requested = json.loads(output.read_text(encoding='utf-8'))

            self.assertEqual(delivered['period'], {'start': '2026-03-01', 'end': '2026-03-05'})
            self.assertEqual([row['order_id'] for row in delivered['source_rows']], ['00045', '00047'])
            self.assertEqual([row['date'] for row in delivered['source_rows']], ['2026-03-02', '2026-03-05'])
            self.assertEqual(delivered['products'], [
                {'product_id': '00123', 'product': None, 'records': 2, 'quantity': None},
            ])
            self.assertEqual([row['order_id'] for row in requested['source_rows']], ['00045', '00046'])
            self.assertIn('Adedi dosyada belli olmayan iadeler kayıt olarak sayıldı.', stdout.getvalue())
            self.assertNotIn('İade tutarı', stdout.getvalue())

    def test_trendyol_return_list_uses_quantity_only_when_every_record_has_it(self):
        from openpyxl import Workbook
        from src.trendyol_returns import trendyol_returns_answer

        period = {'start': '2026-03-01', 'end': '2026-03-05'}
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'returns.xlsx'
            book = Workbook()
            sheet = book.active
            sheet.append(['Barkod', 'Sipariş Numarası', 'İade Satıcıya Teslim Edilme Tarihi', 'İade Adedi'])
            sheet.append(['A', 'O1', '01.03.2026', 1])
            sheet.append(['A', 'O2', '02.03.2026', 1])
            sheet.append(['B', 'O3', '03.03.2026', 5])
            book.save(source)
            quantities = trendyol_returns_answer(source, period, 'received')
            sheet['D4'] = None
            book.save(source)
            records = trendyol_returns_answer(source, period, 'received')
            details = answer_natural_language(source, None, 'Evet', date(2026, 3, 5),
                                             previous=records, trendyol_returns=True)
        self.assertEqual(quantities['ranking'], 'quantity')
        self.assertIn('En çok iade B ürününde (5 adet)', quantities['text'])
        self.assertEqual(records['ranking'], 'records')
        self.assertIn('En çok iade A ürününde (2 kayıt)', records['text'])
        self.assertEqual(details['date_basis'], 'received')
        self.assertIn('03.03.2026', details['text'])

    def test_trendyol_matches_previous_period_to_only_unambiguous_sales(self):
        from openpyxl import Workbook
        from src.cli import main
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            returns = folder / 'trendyol-returns.xlsx'
            sales = folder / 'sales.xlsx'
            output = folder / 'answer.json'
            book = Workbook()
            sheet = book.active
            sheet.append(['Barkod', 'Sipariş Numarası', 'İade Satıcıya Teslim Edilme Tarihi'])
            sheet.append(['00123', '00045', '02.03.2026'])
            sheet.append(['00124', '00046', '03.03.2026'])
            sheet.append(['00125', '00047', '04.03.2026'])
            sheet.append(['00126', '00048', '01.04.2026'])
            book.save(returns)
            book = Workbook()
            sheet = book.active
            sheet.append(['Sipariş No', 'Barkod', 'Sipariş Tarihi', 'Adet'])
            sheet.append(['00045', '00123', '24.02.2026', 1])
            sheet.append(['00047', '00125', '25.02.2026', 1])
            sheet.append(['00047', '00125', '26.02.2026', 1])
            sheet.append(['00046', '00000', '27.02.2026', 1])
            book.save(sales)

            with patch('src.intent_ollama._send', side_effect=[
                response({'status': 'ready', 'date_basis': 'received', 'period_rule': 'last_complete_month'}),
                response({'status': 'ready', 'action': 'match_sales', 'date_basis': 'requested',
                          'period_rule': 'previous_period'}),
            ]), patch('builtins.input', side_effect=['Peki bunlar hangi siparişlerime ait?', '']), \
                    contextlib.redirect_stdout(io.StringIO()) as stdout:
                status = main(['ask-ai', str(returns), '--trendyol-returns', '--provider', 'ollama',
                               '--sales-file', str(sales), '--interactive', '--reference-date', '2026-04-05',
                               '--question', 'Geçen ay hangi ürünlerden iade geldi?', '--output', str(output)])
            self.assertEqual(status, 0)
            result = json.loads(output.read_text(encoding='utf-8'))
            self.assertIn('hangi satışlara ait olduğunu da göstereyim mi', stdout.getvalue())
            self.assertRegex(stdout.getvalue(), r'00047 +00125 +— +04\.03\.2026 +2, 3 +3 +Birden fazla aday')
            self.assertIn('Satış bulunamadı', stdout.getvalue())
            self.assertEqual(result['period'], {'start': '2026-03-01', 'end': '2026-03-31'})
            self.assertEqual(result['date_basis'], 'received')
            self.assertEqual([row['status'] for row in result['matches']], ['matched', 'not_found', 'ambiguous'])
            self.assertEqual(result['matches'][0]['sale_date'], '2026-02-24')
            self.assertEqual(result['matches'][2]['candidate_records'], [2, 3])
            issues = answer_natural_language(returns, None, 'eşleşmeyenler', date(2026, 4, 5),
                                             previous=result, trendyol_returns=True, sales_file=sales)
            self.assertEqual(issues['period'], result['period'])
            self.assertIn('eşleşmeyen 2 iade kaydı', issues['text'])
            self.assertNotIn('00045', issues['text'])

    def test_trendyol_line_identity_disambiguates_a_duplicate_order_barcode(self):
        from openpyxl import Workbook
        from src.trendyol_returns import match_trendyol_sales, trendyol_returns_answer
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            returns = folder / 'returns.xlsx'
            sales = folder / 'sales.xlsx'
            book = Workbook()
            page = book.active
            page.append(['Barkod', 'Sipariş Numarası', 'İade Satıcıya Teslim Edilme Tarihi', 'orderLineItemId'])
            page.append(['00123', '00045', '03.03.2026', 'K2'])
            page.append(['00123', '00045', '03.03.2026', 'K9'])
            page.append(['00123', '00045', '03.03.2026', 'K3'])
            book.save(returns)
            book = Workbook()
            page = book.active
            page.append(['Sipariş No', 'Barkod', 'Sipariş Tarihi', 'Sipariş Kalem Kimliği'])
            page.append(['00045', '00123', '24.02.2026', 'K1'])
            page.append(['00045', '00123', '25.02.2026', 'K2'])
            page.append(['00045', '00123', '05.03.2026', 'K3'])
            book.save(sales)
            period = {'start': '2026-03-01', 'end': '2026-03-05'}
            received = trendyol_returns_answer(returns, period, 'received')
            result = match_trendyol_sales(received, sales)
            self.assertEqual([row['status'] for row in result['matches']], ['matched', 'not_found', 'date_conflict'])
            self.assertEqual(result['matches'][0]['sale_record'], 2)
            self.assertEqual(result['matches'][0]['sale_date'], '2026-02-25')
            self.assertIn('--sales-file', match_trendyol_sales(received, None)['text'])

    def test_trendyol_return_rate_cannot_turn_into_a_deliveries_summary(self):
        delivery = {'status': 'ready', 'date_basis': 'received', 'period_rule': 'month_to_date'}
        result = answer_natural_language(
            'missing.xlsx', None, 'Bu ay sattıklarımın yüzde kaçı iade edildi?', date(2026, 3, 5),
            trendyol_returns=True, transport=lambda _: response(delivery),
        )
        self.assertEqual(result['status'], 'needs_clarification')
        self.assertIn('iade oranını', result['text'])

    def test_trendyol_return_rate_counts_deliveries_up_to_reference_day_for_the_sale_month(self):
        from openpyxl import Workbook
        from src.cli import main
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            sales = folder / 'sales.xlsx'
            returns = folder / 'returns.xlsx'
            output = folder / 'answer.json'
            book = Workbook()
            sheet = book.active
            sheet.append(['Sipariş No', 'Barkod', 'Sipariş Tarihi', 'Adet', 'Durum'])
            sheet.append(['S1', 'BAB38', '05.03.2026', 20, 'Teslim Edildi'])
            sheet.append(['S2', 'BAB38', '18.02.2026', 10, 'Teslim Edildi'])
            sheet.append(['S3', 'BAB38', '12.03.2026', 3, 'İptal Edildi'])
            book.save(sales)
            book = Workbook()
            sheet = book.active
            sheet.append(['Sipariş Numarası', 'Barkod', 'Sipariş Tarihi',
                          'İade Satıcıya Teslim Edilme Tarihi', 'İade Adedi'])
            sheet.append(['S1', 'BAB38', '05.03.2026', '12.03.2026', 1])
            sheet.append(['S1', 'BAB38', '05.03.2026', '03.04.2026', 1])
            sheet.append(['S1', 'BAB38', '05.03.2026', '07.04.2026', 4])
            sheet.append(['S1', 'BAB38', '05.03.2026', None, 3])
            sheet.append(['S2', 'BAB38', '18.02.2026', '15.03.2026', 2])
            book.save(returns)
            decision = {'status': 'ready', 'action': 'return_rate', 'date_basis': 'received',
                        'period_rule': 'last_complete_month'}
            with patch('src.intent_ollama._send', return_value=response(decision)), \
                    contextlib.redirect_stdout(io.StringIO()) as stdout:
                status = main(['ask-ai', str(returns), '--provider', 'ollama', '--trendyol-returns',
                               '--sales-file', str(sales), '--reference-date', '2026-04-05',
                               '--question', 'Geçen ay sattıklarımın yüzde kaçı iade edildi?', '--output', str(output)])
            result = json.loads(output.read_text(encoding='utf-8'))
            self.assertEqual(status, 0, stdout.getvalue())
            self.assertEqual((result['sold'], result['returned'], result['rate_percent']), (20, 2, 10))
            self.assertEqual(result['as_of'], '2026-04-05')
            self.assertEqual([row['return_date'] for row in result['source_rows']], ['2026-03-12', '2026-04-03'])
            self.assertIn('1 iptal kaydı', stdout.getvalue())
            self.assertIn('En çok iade BAB38 barkodunda (2/20 adet, %10)', stdout.getvalue())
            details = answer_natural_language(returns, None, 'siparişler', date(2026, 4, 5), previous=result,
                                               trendyol_returns=True, sales_file=sales)
            self.assertEqual(details['as_of'], result['as_of'])
            self.assertIn('2 eşleşmiş iade kaydı', details['text'])
            self.assertNotIn('S2', details['text'])

    def test_trendyol_return_rate_explains_missing_quantities_and_unsafe_matches(self):
        from openpyxl import Workbook
        from src.trendyol_return_rate import trendyol_return_rate
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            sales = folder / 'sales.xlsx'
            returns = folder / 'returns.xlsx'
            period = {'start': '2026-03-01', 'end': '2026-03-31'}
            book = Workbook()
            sheet = book.active
            sheet.append(['Sipariş No', 'Barkod', 'Sipariş Tarihi', 'Adet'])
            sheet.append(['S1', 'BAB38', '05.03.2026', 2])
            book.save(sales)
            header = ['Sipariş Numarası', 'Barkod', 'İade Satıcıya Teslim Edilme Tarihi']
            cases = [
                (header, [['S1', 'BAB38', '10.03.2026']], 'İade Adedi sütunu gerekli'),
                ([*header, 'İade Adedi'], [['S1', 'BAB38', '10.03.2026', None]], 'iade adedi eksik'),
                ([*header, 'İade Adedi'], [['S9', 'BAB38', '10.03.2026', 1]], 'özgün satış tek ve tutarlı'),
                ([*header, 'İade Adedi'], [['S1', 'BAB38', '10.03.2026', 3]], 'iade adedi satılan adedi aşıyor'),
                ([*header, 'İade Adedi'], [['S1', 'BAB38', '10.03.2026', 1]] * 2, 'aynı kayıt tekrarlanıyor'),
            ]
            for columns, rows, expected in cases:
                with self.subTest(expected=expected):
                    book = Workbook()
                    sheet = book.active
                    sheet.append(columns)
                    for row in rows:
                        sheet.append(row)
                    book.save(returns)
                    result = trendyol_return_rate(returns, sales, period, date(2026, 4, 5))
                    self.assertEqual(result['status'], 'unavailable')
                    self.assertIn(expected, result['text'])
                    self.assertNotIn('rate_percent', result)

    def test_trendyol_xlsx_flags_unreadable_delivery_dates_and_reads_explicit_quantity(self):
        from openpyxl import Workbook
        from src.trendyol_returns import trendyol_returns_answer
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'trendyol-iade.xlsx'
            book = Workbook()
            page = book.active
            page.append(['Barkod', 'Sipariş Numarası', 'İade Satıcıya Teslim Edilme Tarihi', 'İade Adedi'])
            page.append(['00123', '00045', '02.03.2026', 3])
            page.append(['00124', '00046', 'okunamıyor', 1])
            book.save(path)
            period = {'start': '2026-03-01', 'end': '2026-03-05'}
            result = trendyol_returns_answer(path, period, 'received')
            self.assertEqual(result['status'], 'partial')
            self.assertEqual(result['invalid_source_rows'], [2])
            self.assertEqual(result['products'][0]['quantity'], 3)
            missing = trendyol_returns_answer(path, period, 'requested')
            self.assertEqual(missing['status'], 'unavailable')
            self.assertIn('İade Talep Tarihi', missing['text'])

    def test_clarification_and_unsupported_are_preserved(self):
        for decision in ({'status': 'needs_clarification', 'question': 'Hangi dönem?'},
                         {'status': 'unsupported', 'message': 'Bu kapsam desteklenmiyor.'}):
            self.assertEqual(interpret_question('Soru', transport=lambda *_: response(decision)), decision)

    def test_invalid_and_truncated_outputs_fail_closed(self):
        for bad in ({}, {'done': False}, {'done': True, 'done_reason': 'length'},
                    {'done': True, 'message': {'content': 'not json'}},
                    response({**READY, 'filters': {}}),
                    {'done': True, 'message': {'content': '[]'}}):
            with self.subTest(response=bad), self.assertRaises(ValueError):
                interpret_question('Soru', transport=lambda *_: bad)

    def test_invalid_input_and_cloud_model_blocked_before_transport(self):
        for question, model in [('', 'qwen3:4b'), ('x' * 4001, 'qwen3:4b'),
                                ('Soru', 'model:cloud'), ('Soru', 'model-cloud'), ('Soru', '')]:
            with self.subTest(model=model), self.assertRaises(ValueError):
                interpret_question(question, model=model, transport=lambda *_: self.fail('Unexpected network call'))

    def test_http_destination_is_loopback_without_authentication_or_proxy(self):
        with patch('src.intent_ollama.build_opener') as factory:
            factory.return_value.open.return_value.__enter__.return_value.read.return_value = b'{}'
            self.assertEqual(_send({'model': 'qwen3:4b'}), {})
            request = factory.return_value.open.call_args.args[0]
            self.assertEqual(request.full_url, 'http://127.0.0.1:11434/api/chat')
            self.assertIsNone(request.get_header('Authorization'))
            self.assertEqual(factory.call_args.args[0].proxies, {})


if __name__ == '__main__':
    unittest.main()
