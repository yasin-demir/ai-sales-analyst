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


if __name__ == '__main__':
    unittest.main()
