"""'Düşen / artan ürünler' (17 Aralık kalıbı, taslak #6): eval verisinde Kasım–Ekim ve bu ay–geçen ay."""
import tempfile
import unittest
from pathlib import Path

from eval import data
from eval.golden import _month, _transport
from src.importing import ImportConfig
from src.sales_tools import answer_with_tools

NOVEMBER, OCTOBER = {'type': 'month', 'month': 11}, {'type': 'month', 'month': 10}


class ProductChangeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.path = data.write_dataset(Path(tempfile.mkdtemp()) / 'satis.csv')
        cls.config = ImportConfig(mapping=dict(data.COLUMNS), mapping_reviewed=True, currency='TRY',
                                  allow_returns=True)

    def answer(self, **call):
        call = {'metric': 'sales', 'group_by': 'product', 'sort_by': 'change', **call}
        return answer_with_tools('q', self.path, self.config, data.TODAY, transport=_transport([call]),
                                 returns_rule=data.RETURN_RULE, present=True)

    def test_dropping_products_while_the_total_rose(self):
        result = self.answer(period=NOVEMBER, compare_to=OCTOBER, only='negative', order='asc')
        self.assertEqual(result['text'].splitlines(), [
            "Kasım'da 4 ürününüzün satışı Ekim'e göre düştü.",
            'En çok düşen ürün Avize: 7 yerine 3 tane sattınız, 8.800 TL az.',
            "Yine de toplam satışınız Ekim'den 18.680 TL fazla; en çok artan ürün Nevresim Takımı: 15.600 TL.",
            'Avize · 7 adet, 15.400 TL → 3 adet, 6.600 TL · −8.800 TL',
            'Kahve Fincanı · 50 adet, 6.000 TL → 31 adet, 3.720 TL · −2.280 TL',
            'Duvar Saati · 16 adet, 6.080 TL → 13 adet, 4.940 TL · −1.140 TL',
            'Çaydanlık · 20 adet, 12.000 TL → 19 adet, 11.400 TL · −600 TL'])
        self.assertEqual((result['selection']['direction'], result['selection']['movers']), ('drop', 4))

    def test_month_to_date_is_compared_with_the_same_days_and_keeps_the_limit(self):
        result = self.answer(period=_month(0), compare_to=_month(1), only='negative', order='asc', limit=3)
        lines = result['text'].splitlines()
        self.assertEqual(lines[:3], ['Bu ay ilk 8 günde 6 ürününüzün satışı geçen aya göre düştü.',
                                     'En çok düşen ürün Çaydanlık: 12 yerine 5 tane sattınız, 4.200 TL az.',
                                     'Toplam satışınız da geçen aydan 5.790 TL az.'])
        self.assertEqual(len(lines), 6)

    def test_rising_products(self):
        result = self.answer(period=NOVEMBER, compare_to=OCTOBER, only='positive', order='desc')
        self.assertEqual(result['text'].splitlines()[:3], [
            "Kasım'da 6 ürününüzün satışı Ekim'e göre arttı.",
            'En çok artan ürün Nevresim Takımı: 3 yerine 15 tane sattınız, 15.600 TL fazla.',
            "Toplam satışınız da Ekim'den 18.680 TL fazla."])

    def test_both_directions_and_categories_stay_on_the_old_path(self):
        for call in ({'only': None}, {'group_by': 'category', 'only': 'negative'}):
            with self.subTest(call):
                result = self.answer(period=NOVEMBER, compare_to=OCTOBER,
                                     **{k: v for k, v in call.items() if v is not None})
                self.assertNotIn('selection', result)


if __name__ == '__main__':
    unittest.main()
