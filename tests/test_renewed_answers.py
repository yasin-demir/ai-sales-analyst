"""28 Aralık'ta yeni kalıba geçen cevaplar: aylık ve kıyaslı iade, ortalama sipariş tutarı, kategorilere göre para."""
import unittest

import pandas as pd

from eval import data
from eval.answer_rules import slot_text_problems
from eval.golden import _month, _transport
from src.sales_tools import choose_tools
from tests.test_money_selection import MoneyAnswerTests

NOVEMBER, OCTOBER, ALL = _month(1), _month(2), {'type': 'unspecified'}


class RenewedAnswerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        MoneyAnswerTests.setUpClass()
        cls.source = MoneyAnswerTests()

    def ask(self, metric, period=NOVEMBER, **call):
        result = self.source.answer({'metric': metric, 'period': period, **call})
        self.assertIn('selection', result)
        self.assertEqual(slot_text_problems(result['text']), [])
        return result

    def lines(self, *args, **call):
        return self.ask(*args, **call)['text'].splitlines()

    def test_monthly_returns_match_the_rows_and_name_missing_and_unfinished_months(self):
        lines = self.lines('returns', ALL, group_by='month')
        self.assertEqual(lines[:4], [
            "Haziran–Kasım'da toplam 40 ürün iade edildi: 15.200 TL.",
            "En çok iade Haziran'da geldi: 12 ürün; en az Temmuz'da: 4 ürün.",
            'Ağustos için dosyada kayıt yok; o ay satış yaptıysanız Ağustos verisini yükleyin.',
            'Aralık henüz 8 günlük, listede yok; şimdiye kadar 2 iade geldi.'])
        frame = data.load(self.source.path)
        back = frame.loc[(frame.quantity < 0) & (pd.to_datetime(frame.date).dt.month == 11)]
        self.assertEqual((abs(back.quantity.sum()), abs(back.sales.sum())), (11, 4500))
        self.assertEqual(lines[-1], 'Kasım · 11 iade · 4.500 TL')
        self.assertIn('Ağustos · kayıt yok', lines)

    def test_returns_compared_by_product_and_category(self):
        lines = self.lines('returns', compare_to=OCTOBER, group_by='product')
        self.assertEqual(lines[2:5], ["İadesi en çok artan ürün Vazo: Ekim'de hiç yoktu, Kasım'da 3.",
                                      'İadesi azalan 4 ürün var.', 'Vazo · 0 → 3 iade · +3'])
        result = self.ask('returns', compare_to=OCTOBER, group_by='category')
        self.assertIn("İadesi en çok artan kategori Dekorasyon: Ekim'de 1 iade, Kasım'da 5.", result['text'])
        self.assertIn('Aydınlatma · 3 → 1 iade · −2', result['text'])
        self.assertIn('Fark: 11 iade (Kasım) − 7 iade (Ekim) = +4.', result['details'])

    def test_only_rising_or_falling_returns(self):
        rising = self.ask('returns', compare_to=OCTOBER, group_by='product', sort_by='rise')
        self.assertEqual([row['label'] for row in rising['table']['rows']],
                         ['Vazo', 'Döküm Tava', 'Kahve Fincanı', 'Çerçeve'])
        self.assertNotIn('azalan', rising['text'])
        falling = self.ask('returns', compare_to=OCTOBER, group_by='category', sort_by='drop',
                           filters={'category': ['Dekorasyon']})
        self.assertIn('İadesi azalan kategori yok.', falling['text'])  # 1 → 5

    def test_average_order_by_month_is_an_amount(self):
        lines = self.lines('avg_order_value', ALL, group_by='month')
        self.assertEqual(lines[0], "Ortalama sipariş tutarınız Haziran–Kasım'da 765 TL ile 928 TL arasında; "
                                   'en yüksek Eylül, en düşük Temmuz.')
        self.assertIn('Aralık henüz 8 günlük, listede yok.', lines)
        self.assertEqual(lines[-1], 'Kasım · 805 TL')

    def test_average_order_by_product_names_the_lowest_only_when_every_product_is_ranked(self):
        result = self.ask('avg_order_value', group_by='product')
        self.assertEqual(result['text'].splitlines()[:2], [
            "Kasım'da ortalama sipariş tutarı en yüksek ürününüz Avize: 2.200 TL; 3 siparişte 6.600 TL.",
            'En düşük Kahve Fincanı: 186 TL.'])
        self.assertIn('- 7. Vazo · 477 TL · 12 sipariş', result['details'])  # sıra ortalamaya göre
        self.assertNotIn('En düşük', self.ask('avg_order_value', group_by='product', limit=3)['text'])

    def test_average_order_change_is_in_lira(self):
        lines = self.lines('avg_order_value', compare_to=OCTOBER, group_by='product', sort_by='change')
        self.assertIn("Ortalama sipariş tutarı en çok düşen ürün Avize: Ekim'de 3.850 TL, Kasım'da 2.200 TL; "
                      '1.650 TL düştü.', lines)
        self.assertNotIn('puan', ' '.join(lines))

    def test_money_by_category_adds_up_to_the_payout(self):
        result = self.ask('payout', group_by='category')
        lines = result['text'].splitlines()
        self.assertEqual(lines[1], 'En çok para bırakan kategoriniz Ev Tekstili: 19.195,00 TL.')
        self.assertEqual(lines[-1], 'Kategoriye bağlanamayan kesintiler · −1.345,70 TL')
        table = result['table']
        self.assertAlmostEqual(sum(row['amount'] for row in table['rows']) + table['unassigned'], 60729.80, 2)
        for metric, first in (('commission', "Kasım'da en çok komisyon kesilen kategoriniz Mutfak: 3.709,50 TL."),
                              ('shipping', "Kasım'da en çok kargo gideri olan kategoriniz Mutfak: 1.880,00 TL."),
                              ('discounts', "Kasım'da en çok indirim yapılan kategoriniz Ev Tekstili: 504,00 TL.")):
            with self.subTest(metric):
                self.assertEqual(self.lines(metric, group_by='category')[0], first)

    def test_payout_of_one_category_and_one_product_is_a_receipt(self):
        result = self.ask('payout', filters={'category': ['Mutfak']})
        lines = result['text'].splitlines()
        self.assertEqual(lines[:2], ["Kasım'da Mutfak kategorisinde Trendyol'dan 19.140,50 TL alacaksınız.",
                                     'Bu para kâr değil; ürünleri alırken ödediğiniz para henüz düşülmedi.'])
        self.assertAlmostEqual(sum(row['amount'] for row in result['table']['rows']), 19140.50, 2)
        self.assertIn('mağazanın geneline kesilenler', result['details'])
        self.assertEqual(self.lines('payout', filters={'product': ['Avize']})[0],
                         "Kasım'da Avize ürününde Trendyol'dan 5.490,00 TL alacaksınız.")
        compared = self.lines('payout', compare_to=OCTOBER, filters={'category': ['Mutfak']})
        self.assertIn("alacaksınız; Ekim'de 19.547,50 TL idi.", compared[0])


class MonthlyQuestionTests(unittest.TestCase):
    def asked(self, question, **call):
        return choose_tools(question, transport=_transport([{'metric': 'orders', 'period': ALL, **call}]))['calls'][0]

    def test_a_monthly_question_stays_monthly_when_the_model_drops_it(self):
        istanbul = {'filters': {'region': ['İstanbul']}}
        self.assertEqual(self.asked("İstanbul'da aylık sipariş sayım", **istanbul)['group_by'], 'month')
        self.assertEqual(self.asked('Siparişlerim ay ay nasıl?')['group_by'], 'month')
        for question, call in (('Kaç sipariş aldım?', {}), ('Aylık ortalama sipariş sayım', {}),
                               ('Aylık sipariş sayım', {'period': NOVEMBER})):
            with self.subTest(question):
                self.assertNotIn('group_by', self.asked(question, **call))

    def test_a_comparison_of_products_keeps_the_products_when_the_model_drops_them(self):
        call = {'metric': 'avg_order_value', 'period': {'type': 'month', 'month': 11},
                'compare_to': {'type': 'month', 'month': 10}}
        kept = self.asked("Ürünlerin ortalama sipariş tutarı Kasım'da Ekim'e göre nasıl değişti?", **call)
        self.assertEqual((kept['group_by'], kept['sort_by']), ('product', 'change'))
        for question in ("Ortalama sipariş tutarım Kasım'da Ekim'e göre nasıl?",
                         "Ürünlerin toplam satışı Kasım'da Ekim'e göre nasıl?"):
            with self.subTest(question):
                self.assertNotIn('group_by', self.asked(question, **call))


if __name__ == '__main__':
    unittest.main()
