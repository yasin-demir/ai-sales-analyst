"""Trendyol ekstresi → soru motorunun satış tablosu. Hareketler elle kurulur; motor gerçek koduyla, model sahte."""
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest

import pandas as pd

from src.importing import prepare, read_input
from src.sales_tools import NO_CITY, NO_CITY_BUTTON, answer_with_tools
from src.trendyol_sales_table import HEADERS, NOT_LISTED, RETURN_DATE, build_sales_table, write_sales_table
from src.trendyol_money_table import build_money_table, write_money_table
from src.trendyol_statement import COLUMNS, row_type

TODAY = date(2026, 3, 10)


def move(day, label, amount, order=None, code=None, order_day=None):
    kind, fee_type, _ = row_type(label)
    return {'date': pd.Timestamp(day), 'platform': 'trendyol', 'kind': kind, 'fee_type': fee_type,
            'amount': float(amount), 'order_id': order, 'product_code': code,
            'order_date': pd.Timestamp(order_day) if order_day else pd.NaT, 'source_label': label}


# Ocak: sipariş 1 (A, 2 adet), sipariş 2 (B), sipariş 3 (A ve C); B Şubat'ta iade edildi. Şubat: sipariş 4 (A).
# Kesinti, kupon ve ödeme satırları tabloya girmez.
MOVES = pd.DataFrame([
    move('2026-01-06', 'Satış', 1000, '1', 'A', '2026-01-05'),
    move('2026-01-07', 'Satış', 500, '2', 'B', '2026-01-06'),
    move('2026-01-21', 'Satış', 300, '3', 'A', '2026-01-20'),
    move('2026-01-21', 'Satış', 200, '3', 'C', '2026-01-20'),
    move('2026-02-03', 'İade', -500, '2', 'B', '2026-01-06'),
    move('2026-02-11', 'Satış', 600, '4', 'A', '2026-02-10'),
    move('2026-01-06', 'Kupon', -20, '1', 'A', '2026-01-05'),
    move('2026-01-31', 'Komisyon Faturası', -300),
    move('2026-01-31', 'Kargo Fatura', -150),
    move('2026-01-25', 'Ödeme', -400),
], columns=list(COLUMNS))

# C ürün listesinde yok.
PRODUCTS = pd.DataFrame([
    {'product_code': 'A', 'model_code': 'M1', 'name': 'Lamba', 'category': 'Aydınlatma'},
    {'product_code': 'B', 'model_code': 'M2', 'name': 'Vazo', 'category': 'Dekorasyon'},
])

ORDER_LINES = pd.DataFrame([
    {'order_id': '1', 'product_code': 'A', 'quantity': 2, 'billed_amount': 1000.0},
    {'order_id': '2', 'product_code': 'B', 'quantity': 1, 'billed_amount': 500.0},
    {'order_id': '3', 'product_code': 'A', 'quantity': 1, 'billed_amount': 300.0},
    {'order_id': '3', 'product_code': 'C', 'quantity': 1, 'billed_amount': 200.0},
    {'order_id': '4', 'product_code': 'A', 'quantity': 3, 'billed_amount': 600.0},
])


def model_reply(**arguments):
    return {'choices': [{'finish_reason': 'tool_calls', 'message': {'content': '', 'tool_calls': [
        {'id': 'c1', 'type': 'function', 'function': {'name': 'query', 'arguments': json.dumps(arguments)}}]}}]}


class TableTests(unittest.TestCase):
    def test_one_row_per_sale_or_return_dated_by_order_day(self):
        frame = build_sales_table(MOVES, PRODUCTS, ORDER_LINES).frame
        self.assertEqual(len(frame), 6)
        returned = frame[frame[HEADERS['sales']] < 0].iloc[0]
        self.assertEqual(returned[HEADERS['date']], '2026-01-06')   # satışın sipariş günü
        self.assertEqual(returned[RETURN_DATE], '2026-02-03')        # iadenin geldiği gün ayrı sütunda
        self.assertEqual(returned[HEADERS['quantity']], -1)
        self.assertEqual(frame[HEADERS['sales']].sum(), 2100.0)

    def test_products_get_their_names_and_unlisted_codes_stay_honest(self):
        table = build_sales_table(MOVES, PRODUCTS, ORDER_LINES)
        unlisted = table.frame[table.frame[HEADERS['product_id']] == 'C'].iloc[0]
        self.assertEqual(unlisted[HEADERS['product']], 'C')
        self.assertEqual(unlisted[HEADERS['category']], NOT_LISTED)
        self.assertIn(('not_listed', 1), table.notes)
        self.assertEqual(set(table.frame[HEADERS['product']]), {'Lamba', 'Vazo', 'C'})

    def test_quantity_comes_from_the_order_file(self):
        frame = build_sales_table(MOVES, PRODUCTS, ORDER_LINES).frame
        self.assertEqual(frame[HEADERS['quantity']].tolist(), [2, 1, -1, 1, 1, 3])

    def test_without_order_files_each_statement_row_is_one_unit(self):
        table = build_sales_table(MOVES, PRODUCTS)
        self.assertEqual(table.frame[HEADERS['quantity']].tolist(), [1, 1, -1, 1, 1, 1])
        self.assertEqual(table.config.mapping['quantity'], HEADERS['quantity'])

    def test_rows_missing_from_the_order_file_fall_back_to_one_unit(self):
        frame = build_sales_table(MOVES, PRODUCTS, ORDER_LINES[ORDER_LINES['order_id'] != '4']).frame
        self.assertEqual(frame[HEADERS['quantity']].tolist(), [2, 1, -1, 1, 1, 1])

    def test_split_sale_rows_share_the_line_quantity(self):
        moves = pd.DataFrame([move('2026-01-06', 'Satış', 300, '9', 'A', '2026-01-05'),
                              move('2026-01-06', 'Satış', 300, '9', 'A', '2026-01-05')], columns=list(COLUMNS))
        lines = pd.DataFrame([{'order_id': '9', 'product_code': 'A', 'quantity': 4, 'billed_amount': 600.0}])
        frame = build_sales_table(moves, PRODUCTS, lines).frame
        self.assertEqual(frame[HEADERS['quantity']].tolist(), [2, 2])

    def test_statement_without_sales_is_refused(self):
        with self.assertRaises(ValueError):
            build_sales_table(MOVES[MOVES['kind'] == 'fee'])


class EngineTests(unittest.TestCase):
    """Yazılan CSV motorun kendi okuyucusundan ve query aracından geçer."""

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.table = build_sales_table(MOVES, PRODUCTS, ORDER_LINES)
        self.path = write_sales_table(self.table, Path(directory.name) / 'trendyol.csv')

    def ask(self, question='soru', **arguments):
        return answer_with_tools(question, self.path, self.table.config, TODAY, returns_rule=self.table.returns_rule,
                                 transport=lambda payload: model_reply(**arguments))

    def test_the_importer_accepts_the_file(self):
        quality = prepare(read_input(self.path, self.table.config), self.table.config)
        self.assertEqual(quality['status'], 'ready')
        self.assertEqual(len(quality['frame']), 6)

    def test_january_sales_are_net_of_the_return(self):
        answer = self.ask(metric='sales', period={'type': 'month', 'month': 1})
        self.assertEqual(answer['status'], 'ok', answer.get('text'))
        self.assertIn('1.500 TL', answer['text'])     # 2.000 satış − 500 iade (iade satışın ayında)

    def test_orders_count_unique_order_numbers(self):
        answer = self.ask(metric='orders', period={'type': 'month', 'month': 1})
        self.assertEqual(answer['status'], 'ok', answer.get('text'))
        self.assertRegex(answer['text'], r'\b3 sipariş')

    def test_products_are_ranked_by_name(self):
        answer = self.ask('2026 en çok satanlar', metric='sales', period={'type': 'year', 'year': 2026}, group_by='product',
                          order='desc', limit=3)
        self.assertEqual(answer['status'], 'ok', answer.get('text'))
        self.assertLess(answer['text'].index('Lamba'), answer['text'].index('C'))

    def test_return_rate_uses_units_of_the_sale_month(self):
        answer = self.ask(metric='return_rate', period={'type': 'month', 'month': 1})
        self.assertEqual(answer['status'], 'ok', answer.get('text'))
        self.assertIn('1 adet iade', answer['text'])

    def test_units_are_answered_from_the_statement_alone(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        table = build_sales_table(MOVES, PRODUCTS)
        path = write_sales_table(table, Path(directory.name) / 'trendyol.csv')
        answer = answer_with_tools('ocakta kaç adet sattım', path, table.config, TODAY, returns_rule=table.returns_rule,
                                   transport=lambda payload: model_reply(metric='units',
                                                                         period={'type': 'month', 'month': 1}))
        self.assertEqual(answer['status'], 'ok', answer.get('text'))
        self.assertIn('3 adet', answer['text'])     # 4 satış satırı − 1 iade satırı

    def test_returns_are_counted_in_the_month_they_came_back(self):
        # Vazo 6 Ocak'ta satıldı, 3 Şubat'ta iade geldi: "Şubat'ta gelen iadeler" onu gösterir, Ocak göstermez.
        february = self.ask('şubatta hangi ürünler iade edildi', metric='returns', period={'type': 'month', 'month': 2})
        self.assertEqual(february['status'], 'ok', february.get('text'))
        self.assertIn('Vazo', february['text'])
        self.assertIn('1 adet iade', february['text'])
        self.assertIn('geldikleri güne göre', february['text'])
        self.assertIn('03.02.2026', february['text'])            # dayanak tablosunda iadenin günü
        january = self.ask('ocakta hangi ürünler iade edildi', metric='returns', period={'type': 'month', 'month': 1})
        self.assertEqual(january['status'], 'ok', january.get('text'))
        self.assertNotIn('Vazo', january['text'])
        self.assertIn('iade olarak işaretlenmiş satır bulunmuyor', january['text'])

    def test_return_rate_still_uses_the_sale_month(self):
        february = self.ask(metric='return_rate', period={'type': 'month', 'month': 2})
        self.assertEqual(february['status'], 'ok', february.get('text'))
        self.assertNotIn('1 adet iade', february['text'])       # Şubat'ta satılan A iade edilmedi

    def test_monthly_returns_follow_the_return_day(self):
        answer = self.ask('2026 aylık iadeler', metric='returns', period={'type': 'year', 'year': 2026},
                          group_by='month')
        self.assertEqual(answer['status'], 'ok', answer.get('text'))
        rows = answer['results'][0]['answer']['series'][0]['rows']
        self.assertEqual([(row['month'], row['value']) for row in rows[:3]],
                         [('2026-01', 0), ('2026-02', 1), ('2026-03', 0)])
        self.assertEqual(rows[1]['amount'], 500.0)
        self.assertIn('Dönem toplamı: 1 adet iade, 500 TL.', answer['text'])

    def test_monthly_trend_runs(self):
        answer = self.ask('2026 aylık satış', metric='sales', period={'type': 'year', 'year': 2026}, group_by='month')
        self.assertEqual(answer['status'], 'ok', answer.get('text'))


class MissingCityTests(unittest.TestCase):
    """Ekstrede müşterinin şehri yok (altın cevap 16a): her şehir sorusu aynı kısa ve dürüst cevabı alır."""
    JANUARY = {'type': 'month', 'month': 1}
    setUp = EngineTests.setUp

    def reply(self, *calls, question='Hangi şehirden kaç sipariş aldım?', config=None, returns_rule=None):
        message = {'content': '', 'tool_calls': [
            {'id': f'c{i}', 'type': 'function', 'function': {'name': 'query', 'arguments': json.dumps(call)}}
            for i, call in enumerate(calls)]}
        return answer_with_tools(question, self.path, config or self.table.config, TODAY,
                                 returns_rule=returns_rule or self.table.returns_rule, present=True,
                                 transport=lambda payload: {'choices': [{'finish_reason': 'tool_calls',
                                                                         'message': message}]})

    def test_every_kind_of_city_question_gets_the_honest_answer(self):
        january, february = self.JANUARY, {'type': 'month', 'month': 2}
        year = {'type': 'year', 'year': 2026}
        cases = [
            {'metric': 'orders', 'group_by': 'region', 'period': january},
            {'metric': 'returns', 'group_by': 'region', 'period': january},
            {'metric': 'return_rate', 'group_by': 'region', 'period': january},
            {'metric': 'profit', 'group_by': 'region', 'period': january},
            {'metric': 'sales', 'group_by': 'region', 'period': february, 'compare_to': january},
            {'metric': 'sales', 'group_by': 'month', 'breakdown': 'region', 'period': year},
            {'metric': 'sales', 'filters': {'region': ['Ankara']}, 'period': january},
            {'metric': 'sales', 'filters': {'region': ['Ankara']}, 'group_by': 'product', 'period': january},
        ]
        for call in cases:
            with self.subTest(call=call):
                answer = self.reply(call, question='2026 şehir sorusu')
                self.assertEqual(answer['text'], NO_CITY)
                self.assertEqual(answer['buttons'], [NO_CITY_BUTTON])
                self.assertEqual(answer['status'], 'unavailable')
                self.assertEqual(answer['v2']['status'], 'not_answered')
                self.assertEqual(answer['v2']['results'][0]['reason'], 'missing_field')

    def test_the_period_is_not_asked_when_the_city_is_missing_anyway(self):
        answer = self.reply({'metric': 'sales', 'filters': {'region': ['Ankara']}, 'period': {'type': 'unspecified'}},
                            question="Ankara'da ne kadar sattım?")
        self.assertEqual(answer['text'], NO_CITY)

    def test_the_other_half_of_the_question_is_still_answered(self):
        answer = self.reply({'metric': 'orders', 'period': self.JANUARY},
                            {'metric': 'orders', 'group_by': 'region', 'period': self.JANUARY})
        self.assertEqual(answer['status'], 'partial')
        self.assertIn('3 sipariş', answer['text'])
        self.assertTrue(answer['text'].endswith(NO_CITY))

    def test_which_city_keeps_its_grouping_when_the_model_drops_it(self):
        call = {'metric': 'sales', 'period': {'type': 'unspecified'}, 'filters': {'product': ['Lamba']}}
        answer = self.reply(call, question='Lamba en çok hangi şehirde satıyor?')
        self.assertEqual(answer['tool_calls'][0]['group_by'], 'region')
        self.assertEqual(answer['tool_calls'][0]['order'], 'desc')
        self.assertEqual(answer['text'], NO_CITY)
        for question in ('Lamba ne kadar sattı?', 'Hangi ilişki var?', "Ankara'da Lamba ne kadar sattı?"):
            with self.subTest(question=question):
                self.assertNotIn('group_by', self.reply(call, question=question)['tool_calls'][0])

    def test_money_by_city_does_not_promise_the_distribution_file(self):
        answer = self.reply({'metric': 'commission', 'group_by': 'region', 'period': self.JANUARY})
        self.assertEqual(answer['status'], 'unavailable')
        self.assertNotIn('yakında', answer['text'])

    def test_two_city_calls_say_it_once(self):
        answer = self.reply({'metric': 'orders', 'group_by': 'region', 'period': self.JANUARY},
                            {'metric': 'sales', 'group_by': 'region', 'period': self.JANUARY})
        self.assertEqual(answer['text'], NO_CITY)

    def test_other_files_do_not_mention_the_trendyol_statement(self):
        answer = self.reply({'metric': 'orders', 'group_by': 'region', 'period': self.JANUARY},
                            returns_rule={'method': 'negative_sales'})
        self.assertNotIn('Trendyol', answer['text'])


class ReturnDayAndEstimateTests(unittest.TestCase):
    """İade geldiği gün sayılır (satıldığı gün değil); ürüne dağıtılan kesinti tahmini diye söylenir."""
    @classmethod
    def setUpClass(cls):
        temporary = TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.folder = Path(temporary.name)
        cls.table = build_sales_table(MOVES, PRODUCTS)
        cls.path = write_sales_table(cls.table, cls.folder / 'sales.csv')
        cls.money = write_money_table(build_money_table(MOVES, PRODUCTS), cls.folder / 'money.csv')

    def text(self, path=None, **arguments):
        return answer_with_tools('q', path or self.path, self.table.config, TODAY,
                                 returns_rule=self.table.returns_rule, money_path=self.money, present=True,
                                 transport=lambda payload: model_reply(**arguments))['text']

    def test_a_return_belongs_to_the_month_it_came_back(self):
        month = lambda number: {'type': 'month', 'month': number}  # noqa: E731
        self.assertIn('hiç iade gelmedi', self.text(metric='returns', period=month(1)))
        february = self.text(metric='returns', period=month(2))
        self.assertIn('1 ürün iade edildi: 500 TL', february)
        self.assertNotIn('satılan', february)
        ranked = self.text(metric='returns', period=month(2), group_by='product')
        self.assertIn('en çok iade gelen ürün Vazo: 1 iade, 500 TL', ranked)

    def test_a_return_in_a_month_without_any_sale_is_counted(self):
        path = write_sales_table(build_sales_table(MOVES[MOVES['order_id'] != '4'], PRODUCTS), self.folder / 'late.csv')
        period = {'type': 'month', 'month': 2}
        self.assertIn('500 TL', self.text(path, metric='returns', period=period))
        self.assertIn('500 TL', self.text(path, metric='returns', period=period, filters={'product': ['Vazo']}))

    def test_the_return_rate_stays_on_the_month_of_the_sale(self):
        text = self.text(metric='return_rate', period={'type': 'month', 'month': 1})
        self.assertIn('4 üründen 1', text)

    def test_shared_out_fees_are_called_estimates(self):
        period = {'type': 'month', 'month': 1}
        self.assertIn('Toplam kesin, ürünlere dağılımı tahmini', self.text(metric='commission', period=period))
        for extra in ({'group_by': 'product'}, {'filters': {'product': ['Lamba']}}):
            self.assertIn('Bu tahmini bir hesap', self.text(metric='commission', period=period, **extra))
        self.assertNotIn('tahmini', self.text(metric='payout', period=period))


if __name__ == '__main__':
    unittest.main()
