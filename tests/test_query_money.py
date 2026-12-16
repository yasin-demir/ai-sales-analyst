"""Para ölçüleri: ekstrenin para tablosu ve query aracındaki para dalı. Hareketler elle kurulur, model sahte."""
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest

import pandas as pd

from src.sales_tools import METRICS, answer_with_tools, tool_schemas
from src.query_money import MONEY_METRICS
from src.trendyol_money_table import COLUMNS as MONEY_COLUMNS, build_money_table, write_money_table
from src.trendyol_sales_table import build_sales_table, write_sales_table
from src.trendyol_statement import COLUMNS, row_type

TODAY = date(2026, 3, 10)


def move(day, label, amount, order=None, code=None, order_day=None):
    kind, fee_type, _ = row_type(label)
    return {'date': pd.Timestamp(day), 'platform': 'trendyol', 'kind': kind, 'fee_type': fee_type,
            'amount': float(amount), 'order_id': order, 'product_code': code,
            'order_date': pd.Timestamp(order_day) if order_day else pd.NaT, 'source_label': label}


# Ocak: 2.000 TL satış, 20 TL kupon, 300 komisyon, 150 kargo, 50 platform hizmet, 10 stopaj → elde 1.470 TL.
# Banka ödemesi (400) hesaba girmez. Şubat: B iade (−500), A satış (600), 60 komisyon, 30 kargo → elde 10 TL.
MOVES = pd.DataFrame([
    move('2026-01-06', 'Satış', 1000, '1', 'A', '2026-01-05'),
    move('2026-01-07', 'Satış', 500, '2', 'B', '2026-01-06'),
    move('2026-01-21', 'Satış', 300, '3', 'A', '2026-01-20'),
    move('2026-01-21', 'Satış', 200, '3', 'C', '2026-01-20'),
    move('2026-01-06', 'Kupon', -20, '1', 'A', '2026-01-05'),
    move('2026-01-31', 'Komisyon Faturası', -300),
    move('2026-01-31', 'Kargo Fatura', -150),
    move('2026-01-31', 'Platform Hizmet Bedeli', -50),
    move('2026-01-31', 'E-ticaret Stopajı', -10),
    move('2026-01-25', 'Ödeme', -400),
    move('2026-02-03', 'İade', -500, '2', 'B', '2026-01-06'),
    move('2026-02-11', 'Satış', 600, '4', 'A', '2026-02-10'),
    move('2026-02-28', 'Komisyon Faturası', -60),
    move('2026-02-28', 'Kargo Fatura', -30),
], columns=list(COLUMNS))

PRODUCTS = pd.DataFrame([
    {'product_code': 'A', 'model_code': 'M1', 'name': 'Lamba', 'category': 'Aydınlatma'},
    {'product_code': 'B', 'model_code': 'M2', 'name': 'Vazo', 'category': 'Dekorasyon'},
])
JANUARY = {'type': 'month', 'month': 1, 'year': 2026}
FEBRUARY = {'type': 'month', 'month': 2, 'year': 2026}


def model_reply(**arguments):
    return {'choices': [{'finish_reason': 'tool_calls', 'message': {'content': '', 'tool_calls': [
        {'id': 'c1', 'type': 'function', 'function': {'name': 'query', 'arguments': json.dumps(arguments)}}]}}]}


class TableTests(unittest.TestCase):
    def test_bank_payouts_stay_out_and_products_get_names(self):
        frame = build_money_table(MOVES, PRODUCTS)
        store = frame[frame[MONEY_COLUMNS['level']] == 'mağaza']
        self.assertEqual(len(store), len(MOVES) - 1)          # Ödeme satırı yok
        self.assertAlmostEqual(store[MONEY_COLUMNS['amount']].sum(), 1470 + 10)
        product = frame[frame[MONEY_COLUMNS['level']] == 'ürün']
        self.assertEqual(set(product[MONEY_COLUMNS['product']]), {'Lamba', 'Vazo', 'C'})
        self.assertTrue(product[MONEY_COLUMNS['estimated']].any())   # sipariş dosyası yok: payı tahmini

    def test_every_money_metric_is_offered_to_the_model(self):
        offered = tool_schemas()[0]['function']['parameters']['properties']['metric']['enum']
        self.assertTrue(set(MONEY_METRICS) <= set(offered) == set(METRICS))


class EngineTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        folder = Path(directory.name)
        self.table = build_sales_table(MOVES, PRODUCTS)
        self.path = write_sales_table(self.table, folder / 'satis.csv')
        self.money = write_money_table(build_money_table(MOVES, PRODUCTS), folder / 'para.csv')

    def ask(self, question='soru', money=True, **arguments):
        return answer_with_tools(question, self.path, self.table.config, TODAY,
                                 returns_rule=self.table.returns_rule, money_path=self.money if money else None,
                                 transport=lambda payload: model_reply(**arguments))

    def test_payout_of_january_with_its_items(self):
        answer = self.ask('Ocak 2026 elime ne geçti', metric='payout', period=JANUARY)
        self.assertEqual(answer['status'], 'ok', answer.get('text'))
        self.assertIn("Trendyol'dan alacağınız (hakediş", answer['text'])
        self.assertIn('kâr değildir', answer['text'])           # kârla karışmasın
        self.assertIn('1.470 TL', answer['text'])
        self.assertIn('Stopaj', answer['text'])
        self.assertIn('işlem tarihine göre', answer['text'])

    def test_costs_are_written_as_positive_amounts(self):
        for metric, amount in (('commission', '300 TL'), ('shipping', '150 TL'), ('discounts', '20 TL'),
                               ('tax', '10 TL'), ('store_fees', '50 TL')):
            with self.subTest(metric=metric):
                answer = self.ask('Ocak 2026', metric=metric, period=JANUARY)
                self.assertEqual(answer['status'], 'ok', answer.get('text'))
                self.assertIn(f': {amount}.', answer['text'])

    def test_commission_compared_old_to_new(self):
        answer = self.ask('Şubat 2026 komisyon Ocak 2026 ya göre', metric='commission', period=FEBRUARY,
                          compare_to=JANUARY)
        self.assertEqual(answer['status'], 'ok', answer.get('text'))
        self.assertIn('Ocak 2026 300 TL → Şubat 2026 60 TL; 240 TL (%80,0) azaldı', answer['text'])
        self.assertNotIn('gün sayısı farklı', answer['text'])   # iki tam ay: 31 / 28 gün uyarısız

    def test_unequal_periods_are_flagged(self):
        answer = self.ask('Şubat başı komisyon Ocak a göre', metric='commission',
                          period={'type': 'range', 'start': {'month': 2, 'day': 1}, 'end': {'month': 2, 'day': 10},
                                  'year': 2026}, compare_to=JANUARY)
        self.assertEqual(answer['status'], 'ok', answer.get('text'))
        self.assertIn('gün sayısı farklı (10 gün / 31 gün)', answer['text'])

    def test_commission_ranked_by_product(self):
        answer = self.ask('Ocak 2026 ürünlere göre komisyon', metric='commission', period=JANUARY,
                          group_by='product')
        self.assertEqual(answer['status'], 'ok', answer.get('text'))
        text = answer['text']
        self.assertLess(text.index('Lamba'), text.index('Vazo'))
        self.assertIn('195 TL', text)                     # 300 × 1.300 / 2.000

    def test_payout_ranking_names_what_was_not_distributed(self):
        answer = self.ask('Ocak 2026 ürünlere göre elime geçen', metric='payout', period=JANUARY,
                          group_by='product')
        self.assertEqual(answer['status'], 'ok', answer.get('text'))
        self.assertIn('987,50 TL', answer['text'])        # 1.300 − 20 − 195 − 97,50
        self.assertIn('Mağaza toplamı (ekstre) 1.470 TL', answer['text'])
        self.assertIn('kâr değildir', answer['text'])

    def test_product_filter_uses_the_product_rows(self):
        answer = self.ask("Ocak 2026 Lamba'nın komisyonu", metric='commission', period=JANUARY,
                          filters={'product': ['lamba']})
        self.assertEqual(answer['status'], 'ok', answer.get('text'))
        self.assertIn(': 195 TL.', answer['text'])
        self.assertIn('tahmini', answer['text'])

    def test_monthly_shipping_trend(self):
        answer = self.ask('2026 aylık kargo', metric='shipping', period={'type': 'year', 'year': 2026},
                          group_by='month')
        self.assertEqual(answer['status'], 'ok', answer.get('text'))
        self.assertRegex(answer['text'], r'Ocak 2026\s+150 TL')
        self.assertRegex(answer['text'], r'Şubat 2026\s+30 TL')
        self.assertNotRegex(answer['text'], r'Mart 2026\s+0 TL')   # ekstrede Mart yok: sıfır ay uydurulmaz
        self.assertIn('28 Şubat 2026', answer['text'])    # kapsam notu para tablosunun son işlem gününden

    def test_store_wide_fees_have_no_product_breakdown(self):
        answer = self.ask('Ocak 2026 ürünlere göre stopaj', metric='tax', period=JANUARY, group_by='product')
        self.assertEqual(answer['status'], 'unavailable')
        self.assertIn('mağazanın geneline', answer['text'])
        self.assertEqual(answer['v2']['results'][0]['state'], 'unsupported')

    def test_region_is_not_in_the_statement(self):
        answer = self.ask('Ocak 2026 bölgelere göre komisyon', metric='commission', period=JANUARY,
                          group_by='region')
        self.assertEqual(answer['status'], 'unavailable')
        self.assertIn('bölge', answer['text'])

    def test_without_a_statement_money_questions_say_so(self):
        answer = self.ask('Ocak 2026 komisyon', money=False, metric='commission', period=JANUARY)
        self.assertEqual(answer['status'], 'unavailable')
        self.assertIn('ekstre', answer['text'])

    def test_payout_without_a_statement_points_to_profit(self):
        answer = self.ask('Ocak 2026 bana ne kaldı', money=False, metric='payout', period=JANUARY)
        self.assertEqual(answer['status'], 'unavailable')
        self.assertIn('ne kadar kazandım', answer['text'])

    def test_sales_answers_are_unchanged(self):
        answer = self.ask('Ocak 2026 satış', metric='sales', period=JANUARY)
        self.assertEqual(answer['status'], 'ok', answer.get('text'))
        self.assertIn('1.500 TL', answer['text'])         # sipariş günü esası, iade satışın ayında


if __name__ == '__main__':
    unittest.main()
