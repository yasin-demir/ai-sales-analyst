"""Para ölçüleri: ekstrenin para tablosu ve query aracındaki para dalı. Hareketler elle kurulur, model sahte."""
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest

import pandas as pd

from src.answer_writer import _payout_row_lines
from src.money_selection import _payout_ranking
from src.contracts_v2 import Figure
from src.sales_tools import METRICS, answer_with_tools, tool_schemas
from src.query_money import MONEY_METRICS, money_result
from src.trendyol_money_table import COLUMNS as MONEY_COLUMNS, build_money_table, read_money_table, write_money_table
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

    def ask(self, question='soru', money=True, present=False, **arguments):
        return answer_with_tools(question, self.path, self.table.config, TODAY,
                                 returns_rule=self.table.returns_rule, money_path=self.money if money else None,
                                 transport=lambda payload: model_reply(**arguments), present=present)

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

    def test_a_month_the_statement_covers_without_that_item_counts_as_zero(self):
        text = self.ask(metric='discounts', period=FEBRUARY, present=True, compare_to=JANUARY)['text']
        self.assertEqual(text.splitlines()[0], "Şubat'ta kupon ve indirimleriniz yok; Ocak'ta 20,00 TL idi.")
        text = self.ask(metric='payout', period=FEBRUARY, present=True, filters={'product': ['Vazo']})['text']
        self.assertIn("Şubat'ta Vazo ürününde Trendyol'dan alacağınız yok", text.splitlines()[0])
        april = {'type': 'month', 'month': 4, 'year': 2025}  # ekstrede hiç yok: 0 denmez
        self.assertNotIn('selection', self.ask(metric='discounts', period=JANUARY, present=True, compare_to=april))

    def test_the_receipt_says_why_its_sales_differ_from_the_sales_answer(self):
        line = 'satış cevabındaki rakam sipariş gününe göre sayılır.'
        same = self.ask(metric='payout', period=JANUARY, present=True)
        self.assertNotIn(line, same['text'])  # iki rakam aynı: cümle boşuna uzatmaz
        moves = pd.concat([MOVES, pd.DataFrame([move('2026-02-02', 'Satış', 700, '9', 'A', '2026-01-31')])],
                          ignore_index=True)
        folder = self.money.parent
        table = build_sales_table(moves, PRODUCTS)
        self.path = write_sales_table(table, folder / 'satis2.csv')
        self.money = write_money_table(build_money_table(moves, PRODUCTS), folder / 'para2.csv')
        text = self.ask(metric='payout', period=FEBRUARY, present=True)['text'].splitlines()
        self.assertIn(f"Buradaki satış, ekstreye Şubat'ta geçen siparişlerdir; {line}", text)  # 1.300, sipariş günü 600
        self.assertIn('Satış · 1.300,00 TL', text)
        text = self.ask(metric='payout', period=FEBRUARY, compare_to=JANUARY, present=True)['text']
        self.assertIn(f'Buradaki satışlar, ekstreye o dönemde geçen siparişlerdir; {line}', text)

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
                          group_by='product', present=True)
        self.assertEqual(answer['status'], 'ok', answer.get('text'))
        lines = answer['text'].splitlines()
        self.assertEqual(lines[:3], ["6–31 Ocak'ta Trendyol'dan 1.470,00 TL alacaksınız.",
                                     'En çok para bırakan ürününüz Lamba: 987,50 TL.',   # 1.300 − 20 − 195 − 97,50
                                     "Bu satışlardan 1'i sonradan iade edildi; 500,00 TL sonraki hesaplardan düşüldü."])
        self.assertEqual(lines[3], "Bu, Trendyol'un kesintilerinden sonra size kalan para; ürünleri kaça aldığınız "
                                   'henüz düşülmedi. Ürün rakamları yaklaşıktır.')
        self.assertEqual(lines[-1], 'Ürüne bağlanamayan kesintiler · −60,00 TL')
        table = answer['selection']['table']
        self.assertEqual(table['unassigned'], -60)
        self.assertEqual({row['label']: (row['sold'], row['returned'], row['returned_later']) for row in table['rows']},
                         {'Lamba': (2, 0, 0), 'Vazo': (1, 0, 1), 'C': (1, 0, 0)})   # Vazo Şubat'ta iade edildi
        self.assertIn('Aradaki −60,00 TL tek bir ürüne bağlanamadı', answer['details'])   # hizmet bedeli ve stopaj
        self.assertIn('satışlarınıza göre paylaştırdık', answer['details'])

    def test_payout_ranking_sends_every_product_and_names_the_negative_one(self):
        answer = self.ask('Şubat 2026 ürünlere göre elime geçen', metric='payout', period=FEBRUARY,
                          group_by='product', present=True)
        table = answer['selection']['table']
        self.assertEqual((table['type'], table['total']), ('payout_products', 10))
        self.assertEqual([row['label'] for row in table['rows']], ['Lamba', 'Vazo'])
        self.assertLess(table['rows'][-1]['amount'], 0)      # Ocak'ta satıldı, Şubat'ta iade edildi
        self.assertEqual([table['rows'][-1][key] for key in ('sold', 'returned', 'returned_later')], [0, 1, 0])
        self.assertNotIn('sonradan', answer['text'])
        self.assertRegex(answer['text'].splitlines()[1], r'^1 ürün eksiye düştü: Vazo, −\d')
        self.assertIn('zarar ettiğiniz anlamına gelmez', answer['details'])

    def test_payout_ranking_keeps_the_negative_product_behind_ten_others(self):
        moves = pd.DataFrame([move('2026-02-03', 'İade', -500, 'x', 'B', '2026-01-06')] + [
            move('2026-02-11', 'Satış', 100 + n, str(n), f'P{n}', '2026-02-10') for n in range(12)],
            columns=list(COLUMNS))
        with TemporaryDirectory() as folder:
            frame = read_money_table(write_money_table(build_money_table(moves, PRODUCTS), Path(folder) / 'para.csv'))
        period = {'start': '2026-02-01', 'end': '2026-02-28'}
        def labels(limit):
            item = {'request': {'group_by': 'product', 'limit': limit}, 'metric': 'payout'}
            return [figure.label for figure in _payout_ranking(item, frame, period, period).answer]
        self.assertEqual((len(labels(10)), labels(10)[-1]), (13, 'Vazo'))   # 10: sayı söylenmedi, hepsi gelir
        self.assertEqual(labels(3), ['P11', 'P10', 'P9'])

    def test_a_money_table_without_counts_says_nothing_about_them(self):
        old = pd.read_csv(self.money, encoding='utf-8-sig').drop(columns=['Adet', 'Satış Günü'])
        old.to_csv(self.money, index=False, encoding='utf-8-sig')
        answer = self.ask(metric='payout', period=JANUARY, group_by='product', present=True)
        self.assertIsNone(answer['selection']['table']['rows'][0]['sold'])
        self.assertNotIn('sonradan', answer['text'])

    def test_a_statement_without_returns_builds_a_table(self):
        frame = build_money_table(MOVES[MOVES['kind'] != 'return'], PRODUCTS)
        self.assertEqual(frame['Adet'].sum(), 5)
        self.assertTrue(frame['Satış Günü'].isna().all())

    def test_sentences_use_short_names_and_the_table_keeps_the_full_one(self):
        long = {'Lamba': 'Mira Parlak Gümüş Yandan Tokalı Kalın Topuklu Ayakkabı',
                'Vazo': 'Mira Parlak Gold Yandan Tokalı Kalın Topuklu Ayakkabı'}
        products = PRODUCTS.assign(name=PRODUCTS['name'].map(long))
        write_money_table(build_money_table(MOVES, products), self.money)
        write_sales_table(build_sales_table(MOVES, products), self.path)
        payout = self.ask(metric='payout', period=JANUARY, group_by='product', present=True)
        self.assertEqual(payout['text'].splitlines()[1], 'En çok para bırakan ürününüz Mira Parlak Gümüş: 987,50 TL.')
        self.assertEqual(payout['selection']['table']['rows'][0]['label'], long['Lamba'])
        self.assertIn(f"{long['Lamba']} · 987,50 TL", payout['text'])
        sales = self.ask(metric='sales', period=JANUARY, group_by='product', present=True)
        self.assertIn('Mira Parlak Gümüş oldu', sales['text'].splitlines()[0])
        self.assertEqual(sales['selection']['answer'][0]['label'], long['Lamba'])

    def test_no_negative_product_is_said_plainly(self):
        answer = self.ask('Ocak 2026 eksiye düşen ürünler', metric='payout', period=JANUARY, group_by='product',
                          only='negative')
        self.assertIn('eksiye düşen ürün yok', answer['text'])

    def test_a_long_payout_list_keeps_both_ends_in_the_text(self):
        rows = [Figure(metric='payout', label=f'Ürün {n}', value=60 - 10 * n) for n in range(12)]
        lines = _payout_row_lines(rows, 'TL')
        self.assertEqual(len(lines), 11)
        self.assertEqual(lines[5], 'Diğer 2 ürün · 10,00 TL')   # 10 + 0
        self.assertEqual(lines[-1], 'Ürün 11 · −50,00 TL')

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

    def test_payout_points_to_profit_only_when_profit_can_be_calculated(self):
        period = {'start': '2026-01-01', 'end': '2026-01-31'}
        for money, extra in ((None, {}), (self.money, {}), (self.money, {'group_by': 'product'}),
                             (self.money, {'group_by': 'month'})):
            for has_profit in (True, False):
                with self.subTest(statement=money is not None, has_profit=has_profit, **extra):
                    text = money_result(money, 'payout', period, has_profit=has_profit, **extra)['answer']['text']
                    self.assertEqual('ne kadar kazandım' in text, has_profit)

    def test_a_trendyol_payout_does_not_point_to_profit(self):
        for money in (True, False):   # ekstrede alış fiyatı yok: kâr sorusu "hesaplayamıyorum" der
            for extra in ({}, {'group_by': 'product'}, {'group_by': 'month'}):
                with self.subTest(statement=money, **extra):
                    answer = self.ask('Ocak 2026 bana ne kaldı', money=money, metric='payout', period=JANUARY, **extra)
                    self.assertNotIn('ne kadar kazandım', answer['text'])

    def test_sales_answers_are_unchanged(self):
        answer = self.ask('Ocak 2026 satış', metric='sales', period=JANUARY)
        self.assertEqual(answer['status'], 'ok', answer.get('text'))
        self.assertIn('1.500 TL', answer['text'])         # sipariş günü esası, iade satışın ayında


if __name__ == '__main__':
    unittest.main()
