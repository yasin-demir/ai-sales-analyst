"""Para cevapları (17 Aralık kalıbı): hakediş fişi ve komisyon, eval'in sabit para tablosundan."""
import tempfile
import unittest
from pathlib import Path

from eval import data
from eval.golden import _month, _transport
from src.answer_writer import _money_lines
from src.contracts_v2 import RatePair, Selection
from src.importing import ImportConfig
from src.sales_tools import answer_with_tools


class MoneyAnswerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = Path(tempfile.mkdtemp())
        cls.path = data.write_dataset(folder / 'satis.csv')
        cls.money = data.write_money(folder / 'para.csv', data.load(cls.path))
        cls.config = ImportConfig(mapping=dict(data.COLUMNS), mapping_reviewed=True, currency='TRY',
                                  allow_returns=True)

    def answer(self, call):
        return answer_with_tools('q', self.path, self.config, data.TODAY, transport=_transport([call]),
                                 returns_rule=data.RETURN_RULE, present=True, money_path=self.money)

    def test_payout_is_a_receipt_that_says_it_is_not_profit(self):
        result = self.answer({'metric': 'payout', 'period': _month(1)})
        self.assertEqual(result['text'].splitlines(), [
            "Kasım'da Trendyol'dan 60.729,80 TL alacaksınız.",
            'Bu para kâr değil; ürünleri alırken ödediğiniz para henüz düşülmedi.',
            'Satış · 84.570,00 TL', 'İadeler · −4.500,00 TL', 'Komisyon · −12.010,50 TL', 'Kargo · −5.480,00 TL',
            'Diğer kesintiler: kupon, hizmet bedeli, reklam, stopaj · −1.849,70 TL',
            'Hesabınıza geçen · 60.729,80 TL'])
        self.assertEqual(result['table']['type'], 'receipt')
        self.assertIn('işlem tarihine göre', result['details'])

    def test_total_deductions_are_everything_between_sales_and_payout(self):
        result = self.answer({'metric': 'deductions', 'period': _month(1)})
        lines = result['text'].splitlines()
        # 84.570 satış − 4.500 iade − 60.729,80 hesaba geçen = 19.340,20 (12.010,50 + 5.480 + 1.849,70)
        self.assertEqual(lines[0], "Kasım'da Trendyol toplam 19.340,20 TL kesti; Ekim'de 15.095,40 TL kesmişti.")
        self.assertEqual(lines[1:4], ['En büyüğü komisyon: 12.010,50 TL; sonra kargo: 5.480,00 TL. '
                                      'İadeler bu toplama dahil değil.', 'Komisyon · 12.010,50 TL', 'Kargo · 5.480,00 TL'])
        self.assertIn('Hizmet bedeli · 300,00 TL', lines)
        self.assertEqual(lines[-1], 'Toplam · 19.340,20 TL')
        self.assertEqual(result['table']['type'], 'deductions')

    def test_total_deductions_by_month_and_by_product(self):
        months = self.answer({'metric': 'deductions', 'period': {'type': 'unspecified'}, 'group_by': 'month'})
        self.assertIn('Kasım · 19.340,20 TL', months['text'].splitlines())
        products = self.answer({'metric': 'deductions', 'period': _month(1), 'group_by': 'product'})
        self.assertIn('ürünlere ayıramıyorum', products['text'])

    def test_payout_comparison_is_one_receipt_with_the_earlier_month(self):
        lines = self.answer({'metric': 'payout', 'period': _month(1), 'compare_to': _month(2)})['text'].splitlines()
        self.assertEqual(lines[0], "Kasım'da Trendyol'dan 60.729,80 TL alacaksınız; Ekim'de 45.934,60 TL idi.")
        self.assertEqual(lines[2], "En büyük fark satışta: Ekim'de 65.890,00 TL, Kasım'da 84.570,00 TL.")
        self.assertEqual(lines[-1], 'Hesabınıza geçen · 60.729,80 TL · Ekim 45.934,60 TL')

    def test_payout_this_month_uses_the_whole_last_month_when_fees_come_at_month_end(self):
        lines = self.answer({'metric': 'payout', 'period': _month(0), 'compare_to': _month(1)})['text'].splitlines()
        self.assertEqual(lines[0], "1–8 Aralık'ta Trendyol'dan 12.579,20 TL alacaksınız; Kasım'da 60.729,80 TL idi.")
        self.assertIn('Gün sayısı farklı: 1–8 Aralık 8 gün, Kasım 30 gün; tutarları bunu bilerek kıyaslayın.', lines)

    def test_commission_of_one_product_names_the_product(self):
        result = self.answer({'metric': 'commission', 'period': _month(1), 'filters': {'product': ['Masa Lambası']}})
        self.assertEqual(result['text'].splitlines(), [
            "Kasım'da Masa Lambası ürününde Trendyol 1.890,00 TL komisyon kesti; Ekim'de 607,50 TL kesmişti."])

    def test_commission_says_whether_the_rate_or_the_sales_moved(self):
        result = self.answer({'metric': 'commission', 'period': _month(1)})
        lines = result['text'].splitlines()
        self.assertEqual(lines[:2], [
            "Kasım'da Trendyol 12.010,50 TL komisyon kesti; Ekim'de 9.154,50 TL kesmişti.",
            "Komisyon oranı Ekim'de %13,9 idi, şimdi %14,2; artışın çoğu daha çok satmanızdan geliyor."])
        self.assertEqual(lines[2], 'Nevresim Takımı · 2.925,00 TL')
        self.assertEqual(lines[-1], 'Toplam · 12.010,50 TL')

    def test_commission_rate_sentence_matches_the_rates_it_prints(self):
        def line(before, after, old_rate, new_rate):
            selection = Selection.model_validate(self.answer({'metric': 'commission', 'period': _month(1)})['selection'])
            comparison = selection.comparison.model_copy(update={'before': before, 'after': after})
            selection = selection.model_copy(update={
                'comparison': comparison, 'commission_rate': RatePair(before=old_rate, after=new_rate)})
            return _money_lines(selection, data.TODAY, 'TL')[1]
        for figures, expected in (
                ((9000, 12000, 14.2, 14.2),
                 'Artış oran değişikliğinden değil: oran iki dönemde de %14,2, sadece daha çok sattınız.'),
                ((12000, 11990, 14.2, 14.2), 'Oran iki dönemde de %14,2.'),
                ((12000, 9000, 14.2, 13.9),
                 "Komisyon oranı Ekim'de %14,2 idi, şimdi %13,9; azalışın çoğu daha az satmanızdan geliyor."),
                ((9000, 12000, 14.2, 13.9),
                 "Komisyon oranı Ekim'de %14,2 idi, şimdi %13,9; artış daha çok satmanızdan geliyor."),
                ((12000, 11990, 14.2, 14.1), "Komisyon oranı Ekim'de %14,2 idi, şimdi %14,1."),
                ((9000, 12000, 1.0, 1.3), "Komisyon oranı Ekim'de %1 idi, şimdi %1,3."),
                ((9000, 12000, 13.0, 14.2), "Komisyon oranı Ekim'de %13 idi, şimdi %14,2.")):
            with self.subTest(figures=figures):
                self.assertEqual(line(*figures), expected)

    def test_tax_explains_it_is_not_a_cost(self):
        result = self.answer({'metric': 'tax', 'period': _month(1)})
        self.assertEqual(result['text'].splitlines(), [
            "Kasım'da kesilen stopaj 845,70 TL oldu; Ekim'de 658,90 TL idi.",
            'Stopaj yıl sonunda vergiden düşülür; kârınızdan gider olarak düşülmez.'])


    def test_commission_against_an_asked_month_ranking_and_months(self):
        """18 Aralık: para kıyası sorulan dönemle, ürünlere göre sıralama ve ay ay seyir yeni kalıpta."""
        compared = self.answer({'metric': 'commission', 'period': _month(1), 'compare_to': _month(3)})
        self.assertEqual(compared['text'].splitlines()[0],
                         "Kasım'da Trendyol 12.010,50 TL komisyon kesti; Eylül'de 12.219,00 TL kesmişti.")
        ranked = self.answer({'metric': 'commission', 'period': _month(1), 'group_by': 'product', 'limit': 3})
        self.assertEqual(ranked['text'].splitlines(), [
            "Kasım'da en çok komisyon kesilen ürününüz Nevresim Takımı: 2.925,00 TL.",
            'Nevresim Takımı · 2.925,00 TL', 'Masa Lambası · 1.890,00 TL', 'Çaydanlık · 1.620,00 TL'])
        self.assertNotIn('iadeler düşülmeden', ranked['details'])
        monthly = self.answer({'metric': 'commission', 'period': {'type': 'last_n', 'n': 6, 'unit': 'month'},
                               'group_by': 'month'})
        lines = monthly['text'].splitlines()
        self.assertEqual(lines[:2], ["Haziran–Kasım'da kesilen komisyon en çok Eylül'de: 12.219,00 TL; en az "
                                     "Ekim'de: 9.154,50 TL.", "Kasım'da Ekim'den 2.856,00 TL fazla."])
        self.assertIn('Ağustos · kayıt yok', lines)
        self.assertEqual(monthly['selection']['kind'], 'trend')


    def test_part_month_commission_says_the_days_differ(self):
        """18 Aralık eval #91: 8 günlük Aralık 30 günlük Kasım'la kıyaslanınca bu söylenir. Eval ekstresinde mağaza
        düzeyindeki komisyon ayda tek satır (ay sonu), Kasım'ın ilk 8 günü ayrılamaz: tam ayla kıyas + uyarı."""
        result = self.answer({'metric': 'commission', 'period': _month(0), 'compare_to': _month(1)})
        lines = result['text'].splitlines()
        self.assertEqual(lines[0], "1–8 Aralık'ta Trendyol 2.503,50 TL komisyon kesti; Kasım'da 12.010,50 TL kesmişti.")
        self.assertIn("Gün sayısı farklı: 1–8 Aralık 8 gün, Kasım 30 gün; tutarları bunu bilerek kıyaslayın.", lines)
        self.assertIsNone(result['selection']['comparison']['asked_period'])
        whole = self.answer({'metric': 'commission', 'period': _month(1), 'compare_to': _month(2)})
        self.assertFalse(any(line.startswith('Gün sayısı farklı') for line in whole['text'].splitlines()))

if __name__ == '__main__':
    unittest.main()
