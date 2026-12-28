"""Eksik son günler uyarısı: ekstrenin son 7 gününe değen satış ve kıyas cevapları. Dosyalar sentetik."""
from datetime import date, datetime, timezone
import unittest
from unittest.mock import patch

from eval.answer_rules import slot_text_problems
from src.late_orders import late_span
from src.sales_tools import answer_with_tools
from tests.test_trendyol_api import STATEMENT_HEADER, row, workbook
from tests.test_trendyol_questions import FEBRUARY, JANUARY, QuestionCase

MARCH = {'type': 'relative_month', 'months_ago': 0}
LATE = 'ekstrenize henüz'


def span(first, last):
    day = lambda pair: {'month': pair[0], 'day': pair[1]}  # noqa: E731
    return {'type': 'range', 'start': day(first), 'end': day(last)}


class LateSpanTests(unittest.TestCase):
    def test_only_the_part_in_the_last_seven_days(self):
        cases = [(('2026-03-01', '2026-03-10'), ('2026-03-04', '2026-03-10')),
                 (('2026-03-01', '2026-03-31'), ('2026-03-04', '2026-03-10')),
                 (('2026-02-01', '2026-03-04'), ('2026-03-04', '2026-03-04')),
                 (('2026-02-01', '2026-03-03'), None), (('2026-03-11', '2026-03-12'), None)]
        for (start, end), expected in cases:
            with self.subTest(start=start, end=end):
                found = late_span({'start': start, 'end': end}, '2026-03-10')
                self.assertEqual(found and (found['start'], found['end']), expected)


class LateOrdersTests(QuestionCase):
    """Ocak, Şubat ve 1–10 Mart: her gün bir sipariş; tutar aya göre değişir."""
    amounts = {1: 100, 2: 200, 3: 100}

    def setUp(self):
        super().setUp()
        # Aynı süreçte: ayrı süreç açmak burada denenen şey değil ve her soruda saniyeler sürer.
        same = patch('src.trendyol_answers.execute', lambda job, *args: job(*args))
        same.start()
        self.addCleanup(same.stop)
        self.now = datetime(2026, 3, 10, 12, tzinfo=timezone.utc)
        self.fill(self.amounts)

    def fill(self, amounts, fee_day=None, without=(), returned=None, extra=()):
        days = [date(2026, month, day) for month, last in ((1, 31), (2, 28), (3, 10)) for day in range(1, last + 1)]
        rows = [row(datetime(d.year, d.month, d.day), 'Satış', credit=amounts.get((d.month, d.day), amounts[d.month]),
                    order=f'S-{i}', barcode='BRK-1' if i % 3 else 'BRK-2', order_day=datetime(d.year, d.month, d.day))
                for i, d in enumerate(days) if (d.month, d.day) not in without]
        if fee_day is not None:
            rows.append(row(fee_day, 'Komisyon Faturası', debit=5))
        if returned is not None:
            rows.append(row(returned, 'İade', debit=100, order='S-60', barcode='BRK-2', order_day=datetime(2026, 3, 2)))
        rows += extra
        self.statement = workbook(self.folder, 's', STATEMENT_HEADER, rows)
        self.headers = self.session()  # saat değişince eski oturumun süresi dolar
        self.load()

    def text(self, **call):
        answer = self.ask('q', call)
        self.assertEqual(answer['status'], 'ok', answer['text'])
        self.assertIsNotNone(answer['selection'], answer['text'])
        self.assertEqual(slot_text_problems(answer['text']), [])
        return answer['text'], answer['details']

    def test_totals_say_which_days_may_be_missing(self):
        for metric in ('sales', 'orders', 'units'):
            text, _ = self.text(metric=metric, period=MARCH)
            self.assertEqual(text.splitlines()[-1], '4–10 Mart siparişlerinin bir kısmı ekstrenize henüz geçmemiş '
                                                    'olabilir; bu rakam artabilir.')
        text, _ = self.text(metric='sales', period={'type': 'relative_day', 'days_ago': 1})
        self.assertIn('9 Mart siparişlerinin bir kısmı', text)

    def test_older_periods_carry_no_warning(self):
        calls = [{'metric': 'sales', 'period': FEBRUARY}, {'metric': 'sales', 'period': span((3, 1), (3, 3))},
                 {'metric': 'sales', 'period': FEBRUARY, 'compare_to': JANUARY},
                 {'metric': 'sales', 'period': FEBRUARY, 'group_by': 'product'},
                 {'metric': 'sales', 'period': {'type': 'unspecified'}, 'group_by': 'month'}]
        for call in calls:
            with self.subTest(call=call):
                text, details = self.text(**call)
                self.assertNotIn(LATE, text + details)

    def test_a_comparison_says_how_the_gap_may_move(self):
        cases = [(200, 'geridesiniz', 'aradaki fark azalabilir.'), (50, 'öndesiniz', 'aradaki fark büyüyebilir.'),
                 (100, 'hemen hemen aynı', 'bu rakamlar değişebilir.')]
        for february, verdict, ending in cases:
            with self.subTest(verdict=verdict):
                self.fill({**self.amounts, 2: february})
                text, _ = self.text(metric='sales', period=MARCH, compare_to={'type': 'relative_month', 'months_ago': 1})
                first = text.splitlines()[0]
                self.assertIn(verdict, first)
                self.assertTrue(first.endswith(ending), first)

    def test_asking_the_older_period_first_gives_the_same_ending(self):
        text, _ = self.text(metric='sales', period=span((2, 1), (2, 10)), compare_to=span((3, 1), (3, 10)))
        first = text.splitlines()[0]
        self.assertTrue(first.endswith('aradaki fark azalabilir.'), first)

    def test_when_both_periods_are_late_the_gap_may_move_either_way(self):
        self.fill({**self.amounts, (3, 8): 5000})
        text, _ = self.text(metric='sales', period={'type': 'relative_day', 'days_ago': 1},
                            compare_to={'type': 'relative_day', 'days_ago': 2})
        first = text.splitlines()[0]
        self.assertIn('geridesiniz', first)
        self.assertTrue(first.endswith('bu rakamlar değişebilir.'), first)

    def test_changed_products_carry_the_warning_in_the_first_line(self):
        for only in ({}, {'only': 'negative'}):
            text, _ = self.text(metric='sales', period=MARCH, compare_to={'type': 'relative_month', 'months_ago': 1},
                                group_by='product', sort_by='change', order='asc', **only)
            self.assertTrue(text.splitlines()[0].endswith('aradaki fark azalabilir.'), text)

    def test_rankings_and_averages_keep_it_in_the_details(self):
        for call in ({'metric': 'sales', 'group_by': 'product'}, {'metric': 'avg_order_value'}):
            text, details = self.text(period=MARCH, **call)
            self.assertNotIn(LATE, text)
            self.assertIn('4–10 Mart siparişlerinin bir kısmı ekstrenize henüz geçmemiş olabilir.', details)

    def test_money_and_return_counts_have_no_late_days(self):
        answer = self.ask('q', {'metric': 'payout', 'period': MARCH})
        self.assertNotIn(LATE, answer['text'] + (answer['details'] or ''))
        answer = self.ask('q', {'metric': 'returns', 'period': MARCH})
        self.assertNotIn(LATE, answer['text'] + (answer['details'] or ''))

    def test_two_figures_in_one_question(self):
        calls = [{'metric': 'sales', 'period': MARCH}, {'metric': 'orders', 'period': MARCH}]
        text = self.ask('q', *calls)['text']
        self.assertEqual(text.count(LATE), 1)
        self.assertTrue(text.endswith('bu rakamlar artabilir.'), text)
        old = self.ask('q', *[{**call, 'period': FEBRUARY} for call in calls])['text']
        self.assertNotIn(LATE, old)

    def test_the_days_are_counted_from_the_end_of_the_statement_not_from_the_last_order(self):
        self.now = datetime(2026, 3, 14, 12, tzinfo=timezone.utc)
        self.fill(self.amounts, fee_day=datetime(2026, 3, 14))
        self.assertIn('8–10 Mart siparişlerinin', self.text(metric='sales', period=span((3, 1), (3, 10)))[0])
        self.assertNotIn(LATE, self.text(metric='sales', period=span((3, 1), (3, 7)))[0])

    def test_a_late_day_without_orders_is_not_called_the_end_of_the_file(self):
        self.now = datetime(2026, 3, 13, 12, tzinfo=timezone.utc)
        self.fill(self.amounts, fee_day=datetime(2026, 3, 12))  # son sipariş 10 Mart, ekstre 12 Mart'ta bitiyor
        yesterday, today = ({'type': 'relative_day', 'days_ago': days} for days in (1, 0))
        waiting = ('12 Mart için ekstrenizde henüz sipariş yok.\nSiparişler ekstreye birkaç gün sonra geçer; o gün '
                   'satış yaptıysanız birkaç gün sonra yeni ekstre yükleyin.')
        sales = {'metric': 'sales', 'period': yesterday}
        cases = [[sales], [{**sales, 'metric': 'orders'}], [{**sales, 'group_by': 'product'}],
                 [{**sales, 'compare_to': {'type': 'relative_day', 'days_ago': 3}}], [sales, {**sales, 'metric': 'orders'}],
                 [{**sales, 'metric': 'avg_order_value'}]]
        for calls in cases:
            with self.subTest(calls=calls):
                answer = self.ask('q', *calls)
                self.assertEqual((answer['status'], answer['text']), ('unavailable', waiting))
                self.assertNotIn('10 Mart', answer['details'] or '')
        self.assertEqual(self.ask('q', {'metric': 'sales', 'period': today})['text'],
                         "13 Mart için kaydınız yok: ekstreniz 12 Mart 2026'da bitiyor.\nBirkaç gün sonra yeni ekstre "
                         'yükleyin; siparişler ekstreye birkaç gün sonra geçer.')
        filtered = self.ask('q', {**sales, 'filters': {'product': ['Lamba']}})
        self.assertIn('ekstrenizde bu seçimle henüz sipariş yok', filtered['text'])

    def test_a_comparison_with_an_empty_late_day_names_that_day(self):
        self.fill(self.amounts, without=[(3, 8)])
        text = self.ask('q', {'metric': 'sales', 'period': {'type': 'relative_day', 'days_ago': 1},
                              'compare_to': {'type': 'relative_day', 'days_ago': 2}})['text']
        self.assertTrue(text.startswith('Bu karşılaştırmayı yapamıyorum: 8 Mart için ekstrenizde henüz sipariş yok.'), text)
        self.assertNotIn('aylar', text)
        self.assertEqual(slot_text_problems(text), [])

    def test_a_comparison_with_an_older_empty_day_names_that_day(self):
        self.fill(self.amounts, without=[(2, 9), (2, 10)])
        day = span((2, 11), (2, 11))
        for metric in ('sales', 'orders', 'units'):
            text = self.ask('q', {'metric': metric, 'period': day, 'compare_to': span((2, 10), (2, 10))})['text']
            lines = text.splitlines()
            self.assertEqual(lines[0], 'Bu karşılaştırmayı yapamıyorum: 10 Şubat için dosyada kayıt yok.')
            self.assertEqual(lines[-1], 'O gün satış yaptıysanız verisini yükleyin.')
            self.assertEqual((len(lines), slot_text_problems(text)), (3, []))
        text = self.ask('q', {'metric': 'sales', 'period': span((2, 11), (2, 12)),
                              'compare_to': span((2, 9), (2, 10))})['text']
        self.assertIn('9–10 Şubat için dosyada kayıt yok.', text)
        self.assertIn('O günlerde satış yaptıysanız', text)

    def test_a_comparison_with_an_empty_month_still_names_the_month(self):
        self.fill(self.amounts, without=[(2, day) for day in range(1, 29)])
        text = self.ask('q', {'metric': 'sales', 'period': MARCH, 'compare_to': span((2, 1), (2, 10))})['text']
        self.assertIn('Şubat için dosyada kayıt yok', text)
        self.assertIn('Şubat verisini yüklerseniz', text)

    def test_older_empty_periods_keep_their_answer(self):
        self.fill(self.amounts, without=[(2, 10)])
        old = self.ask('q', {'metric': 'sales', 'period': span((2, 10), (2, 10))})['text']
        self.assertTrue(old.startswith('10 Şubat için dosyada kayıt yok.'), old)
        before = self.ask('q', {'metric': 'sales', 'period': {'type': 'month', 'month': 11, 'year': 2025}})['text']
        self.assertIn('dosyanız 1 Ocak 2026', before)

    def test_returns_are_known_until_the_end_of_the_statement(self):
        self.now = datetime(2026, 3, 13, 12, tzinfo=timezone.utc)
        self.fill(self.amounts, fee_day=datetime(2026, 3, 12), returned=datetime(2026, 3, 5))
        yesterday, today = ({'metric': 'returns', 'period': {'type': 'relative_day', 'days_ago': days}} for days in (1, 0))
        self.assertEqual(self.text(**yesterday)[0], 'Dün, 12 Mart Perşembe, hiç iade gelmedi.')
        self.assertIn('Lamba ürününde hiç iade gelmedi', self.text(**yesterday, filters={'product': ['Lamba']})[0])
        text, _ = self.text(metric='returns', period={'type': 'last_n', 'n': 3, 'unit': 'day'})
        self.assertEqual(text, "11–12 Mart'ta hiç iade gelmedi.")
        self.assertIn("1–12 Mart'ta 1 ürün iade edildi: 100 TL.", self.text(metric='returns', period=MARCH)[0])
        self.assertEqual(self.ask('q', today)['text'], "13 Mart için kaydınız yok: ekstreniz 12 Mart 2026'da bitiyor.\n"
                                                       '13 Mart iadelerini görmek için yeni ekstre yükleyin.')

    def test_the_month_with_most_returns_is_not_named_when_the_unfinished_month_leads(self):
        monthly = {'metric': 'returns', 'period': {'type': 'unspecified'}, 'group_by': 'month'}
        self.fill(self.amounts, returned=datetime(2026, 3, 5))
        self.assertEqual(self.ask('q', monthly)['text'].splitlines(), [
            "Ocak–Şubat'ta hiç iade gelmedi.",
            'Mart henüz 10 günlük, listede yok; şimdiye kadar 1 iade geldi.'])
        self.fill(self.amounts, returned=datetime(2026, 2, 5))
        text = self.ask('q', monthly)['text']
        self.assertIn("En çok iade Şubat'ta geldi: 1 ürün; en az Ocak'ta: hiç gelmedi.", text)
        self.assertIn('listede yok; şimdiye kadar iade gelmedi.', text)

    def test_orders_and_returns_in_one_question_each_keep_their_own_days(self):
        self.now = datetime(2026, 3, 13, 12, tzinfo=timezone.utc)
        self.fill(self.amounts, fee_day=datetime(2026, 3, 12))
        yesterday = {'type': 'relative_day', 'days_ago': 1}
        answer = self.ask('q', {'metric': 'orders', 'period': yesterday}, {'metric': 'returns', 'period': yesterday})
        self.assertEqual(answer['status'], 'partial')
        self.assertIn('12 Mart için ekstrenizde henüz sipariş yok.', answer['text'])
        self.assertIn('iade olarak işaretlenmiş satır bulunmuyor', answer['text'])
        self.assertNotIn('10 Mart', answer['text'])

    def test_the_warning_stays_when_the_last_order_is_older_than_the_late_days(self):
        # Gerçek bir ekstrede görüldü: son sipariş ekstrenin sonundan 9 gün önceydi.
        self.now = datetime(2026, 3, 19, 12, tzinfo=timezone.utc)
        self.fill(self.amounts, fee_day=datetime(2026, 3, 19))
        text, _ = self.text(metric='sales', period=MARCH)
        self.assertIn("1–10 Mart'ta", text)
        self.assertTrue(text.endswith('13–19 Mart siparişlerinin bir kısmı ekstrenize henüz geçmemiş olabilir; '
                                      'bu rakam artabilir.'), text)
        text, _ = self.text(metric='sales', period=MARCH, compare_to={'type': 'relative_month', 'months_ago': 1})
        self.assertTrue(text.splitlines()[0].endswith('bu rakamlar değişebilir.'), text)
        text, details = self.text(metric='sales', period=MARCH, group_by='product')
        self.assertNotIn(LATE, text)
        self.assertIn(LATE, details)
        self.assertNotIn(LATE, self.text(metric='sales', period=span((3, 1), (3, 10)))[0])

    def test_other_files_do_not_change(self):
        store = self.app.state.datasets
        tables = store.trendyol.tables(store.sessions.authenticate(self.headers['Authorization'].split()[1]))
        choice = {'calls': [{'metric': 'sales', 'period': MARCH}], 'text': ''}
        answer = answer_with_tools('q', tables.path, tables.config, self.now.date(), choice=choice, present=True,
                                   returns_rule={'method': 'negative_quantity'})
        self.assertNotIn(LATE, answer['text'] + answer['details'])

    def pair(self, metric, period, **both):
        answer = self.ask('q', {'metric': 'sales', 'period': period, **both}, {'metric': metric, 'period': period, **both})
        self.assertEqual(slot_text_problems(answer['text']), [])
        for old in ('Dayanak', 'sorabilirsin', 'sales.csv', 'ne kadar kazandım'):
            self.assertNotIn(old, answer['text'])
        return answer

    def test_an_unfinished_day_is_only_weak_so_far(self):
        yesterday = {'metric': 'sales', 'period': {'type': 'relative_day', 'days_ago': 1}}
        cases = [(50, 'Şimdilik zayıf bir gün; genelde'), (150, 'Şimdilik normal bir gün; genelde'),
                 (900, 'İyi bir gün; genelde')]
        for amount, verdict in cases:
            with self.subTest(amount=amount):
                self.fill({**self.amounts, (3, 9): amount, (2, 9): amount})
                self.assertTrue(self.text(**yesterday)[0].splitlines()[1].startswith(verdict))
                old, _ = self.text(metric='sales', period=span((2, 9), (2, 9)))
                self.assertNotIn('Şimdilik', old)
                self.assertRegex(old, 'Zayıf bir gün|Normal bir gün|İyi bir gün')

    def test_period_options_name_the_ones_that_may_grow(self):
        ask = {'metric': 'sales', 'period': {'type': 'unspecified'}}
        for metric in ('sales', 'orders', 'units'):
            lines = self.ask('q', {**ask, 'metric': metric})['text'].splitlines()
            self.assertTrue(lines[0].startswith('Hangi dönemi soruyorsunuz?'))
            self.assertEqual(lines[1:], ['4–10 Mart siparişlerinin bir kısmı ekstrenize henüz geçmemiş olabilir; '
                                         'bu ay ve bu yıl rakamları artabilir.'])
        self.now = datetime(2026, 4, 20, 12, tzinfo=timezone.utc)
        self.fill(self.amounts)
        answer = self.ask('q', ask)
        self.assertIn('; geçen ay, son 3 ay ve bu yıl rakamları artabilir.', answer['text'])
        self.now = datetime(2026, 4, 20, 12, tzinfo=timezone.utc)
        self.fill(self.amounts, fee_day=datetime(2026, 4, 19))
        self.assertIn('; bu yıl rakamı artabilir.', self.ask('q', ask)['text'])

    def test_sales_with_orders(self):
        self.fill({**self.amounts, (3, 9): 50}, without=[(3, 3)], returned=datetime(2026, 3, 5))
        self.assertEqual(self.pair('orders', MARCH)['text'].splitlines(), [
            "1–10 Mart'ta 9 sipariş aldınız: 9 ürün, 850 TL.",
            "1–10 Şubat'a göre 1 sipariş az aldınız, satışınız 1.150 TL az.",
            'Bir Vazo iade edildi; iadeler düşülünce satışınız 750 TL.',
            '4–10 Mart siparişlerinin bir kısmı ekstrenize henüz geçmemiş olabilir; bu rakamlar artabilir.'])
        self.assertEqual(self.pair('orders', FEBRUARY)['text'].splitlines()[0], "Şubat'ta 28 sipariş aldınız: 28 ürün, 5.600 TL.")
        day = {'type': 'relative_day', 'days_ago': 1}
        self.assertEqual(self.pair('orders', day)['text'], self.text(metric='sales', period=day)[0])

    def test_sales_with_returns_count_each_on_its_own_day(self):
        apart = 'bu yüzden iki rakamı birbirinden çıkarmayın.'
        self.fill(self.amounts, returned=datetime(2026, 3, 5))
        late = '4–10 Mart siparişlerinin bir kısmı ekstrenize henüz geçmemiş olabilir; satış rakamı artabilir.'
        self.assertEqual(self.pair('returns', MARCH)['text'].splitlines(), [
            "1–10 Mart'ta 1.000 TL sattınız; iadelerden sonra 900 TL kaldı.",
            "1–10 Mart'ta size 1 ürün iade geldi: 100 TL.", late])
        text = self.pair('returns', span((3, 5), (3, 5)))['text']  # 2 Mart'ın siparişi 5 Mart'ta geri geldi
        self.assertIn(f'Gelen iadelerin bir kısmı daha önceki satışlarınızdan olabilir; {apart}', text)
        self.assertEqual(self.pair('returns', span((3, 2), (3, 2)))['text'].splitlines(), [
            '2 Mart Pazartesi günü 100 TL sattınız; iadelerden sonra 0 TL kaldı.', '2 Mart Pazartesi günü hiç iade gelmedi.',
            f'Satıştan düşülen iadelerin hepsi bu dönemden sonra geldi; {apart}'])
        answer = self.pair('returns', FEBRUARY)
        self.assertEqual(answer['text'], "Şubat'ta 5.600 TL sattınız.\nŞubat'ta hiç iade gelmedi.")
        self.assertIn('Gelen iadeler', answer['details'])

    def test_sales_with_payout_counts_money_until_the_end_of_the_statement(self):
        self.now = datetime(2026, 3, 13, 12, tzinfo=timezone.utc)
        self.fill(self.amounts, fee_day=datetime(2026, 3, 12))
        answer = self.pair('payout', MARCH)
        self.assertEqual(answer['text'].splitlines(), [
            "1–10 Mart'ta 1.000 TL sattınız.",
            "1–12 Mart'ta Trendyol'dan 995,00 TL alacaksınız; bu para kâr değil, ürünleri alırken ödediğiniz para henüz "
            'düşülmedi.',
            'Satış sipariş gününe, alacağınız para ekstredeki işlem gününe göre sayıldı; aradaki farkın hepsi kesinti '
            'değildir.',
            '6–12 Mart siparişlerinin bir kısmı ekstrenize henüz geçmemiş olabilir; satış rakamı artabilir.'])
        self.assertIn('995,00 TL', self.text(metric='payout', period=MARCH)[0])  # tek başına sorulunca aynı rakam
        self.assertIn('Hakediş\n', answer['details'])
        self.assertNotIn(LATE, self.pair('payout', FEBRUARY)['text'])

    def test_unknown_rows_stay_in_the_text_and_push_the_explanation_to_the_details(self):
        self.fill(self.amounts, extra=[row(datetime(2026, 3, 6), 'Yepyeni Bir Bedel', debit=7)])
        answer = self.pair('payout', MARCH)
        self.assertIn('tanımadığımız 1 satır var', answer['text'])
        self.assertIn(LATE, answer['text'])
        self.assertNotIn('Satış sipariş gününe', answer['text'])
        self.assertIn('Satış sipariş gününe', answer['details'])

    def test_a_pair_without_orders_yet_still_gives_the_other_figure(self):
        self.now = datetime(2026, 3, 13, 12, tzinfo=timezone.utc)
        self.fill(self.amounts, fee_day=datetime(2026, 3, 12))
        yesterday, before, today = ({'type': 'relative_day', 'days_ago': days} for days in (1, 2, 0))
        cases = [('returns', yesterday, 'Dün, 12 Mart Perşembe, hiç iade gelmedi.'),
                 ('payout', yesterday, "Dün, 12 Mart Perşembe, Trendyol'dan alacağınız yok: kesintiler ve iadeler "
                                       'satıştan 5,00 TL fazla.'),
                 ('payout', before, '11 Mart için ekstrenizde para hareketi yok.')]
        for metric, period, last in cases:
            with self.subTest(metric=metric, period=period):
                answer = self.pair(metric, period)
                self.assertEqual(answer['status'], 'partial')
                lines = answer['text'].splitlines()
                self.assertIn('için ekstrenizde henüz sipariş yok.', lines[0])
                self.assertEqual((len(lines), lines[-1]), (3, last))
        for metric in ('returns', 'payout'):
            text = self.pair(metric, today)['text']
            self.assertEqual((len(text.splitlines()), text.count('kaydınız yok')), (2, 1))

    def test_filtered_pairs_name_the_product(self):
        chosen = {'filters': {'product': ['Lamba']}}
        self.assertIn("Mart'ta Lamba ürünü için 7 sipariş aldınız", self.pair('orders', MARCH, **chosen)['text'])
        self.assertIn('Lamba ürününde hiç iade gelmedi', self.pair('returns', MARCH, **chosen)['text'])

    def test_pairs_in_other_files_keep_their_answer(self):
        store = self.app.state.datasets
        tables = store.trendyol.tables(store.sessions.authenticate(self.headers['Authorization'].split()[1]))
        for metric in ('orders', 'returns'):
            calls = [{'metric': name, 'period': MARCH} for name in ('sales', metric)]
            answer = answer_with_tools('q', tables.path, tables.config, self.now.date(), present=True,
                                       choice={'calls': calls, 'text': ''}, returns_rule={'method': 'negative_quantity'})
            self.assertIn('10 ürün sattınız', answer['text'])  # 28 Aralık: burada da eski uzun rapor yok
            self.assertNotIn('Dayanak', answer['text'])
            self.assertNotIn('selections', answer)
        answer = answer_with_tools('q', tables.path, tables.config, self.now.date(), present=True,
                                   choice={'calls': [{'metric': 'sales', 'period': {'type': 'unspecified'}}], 'text': ''},
                                   returns_rule={'method': 'negative_quantity'})
        self.assertNotIn(LATE, answer['text'])
