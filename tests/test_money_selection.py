"""Para cevapları (17 Aralık kalıbı): hakediş fişi ve komisyon, eval'in sabit para tablosundan."""
import tempfile
import unittest
from pathlib import Path

from eval import data
from eval.golden import _month, _transport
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
            'Artış oran değişikliğinden değil: oran iki dönemde de %14,2, sadece daha çok sattınız.'])
        self.assertEqual(lines[2], 'Nevresim Takımı · 2.925,00 TL')
        self.assertEqual(lines[-1], 'Toplam · 12.010,50 TL')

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
