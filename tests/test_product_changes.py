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
        call = {key: value for key, value in call.items() if value is not None}
        return answer_with_tools('q', self.path, self.config, data.TODAY, transport=_transport([call]),
                                 returns_rule=data.RETURN_RULE, present=True)

    def test_dropping_products_while_the_total_rose(self):
        result = self.answer(period=NOVEMBER, compare_to=OCTOBER, only='negative', order='asc')
        self.assertEqual(result['text'].splitlines(), [
            "Kasım'da 4 ürününüzün satışı Ekim'e göre düştü.",
            'Satışı en çok düşen ürün Avize: 7 yerine 3 tane sattınız, 8.800 TL az.',
            "Yine de toplam satışınız Ekim'den 18.680 TL fazla; satışı en çok artan ürün Nevresim Takımı: 15.600 TL.",
            "Kasım'da 84.570 TL sattınız; iadelerden sonra 80.070 TL kaldı.",
            'Avize · 7 adet, 15.400 TL → 3 adet, 6.600 TL · −8.800 TL',
            'Kahve Fincanı · 50 adet, 6.000 TL → 31 adet, 3.720 TL · −2.280 TL',
            'Duvar Saati · 16 adet, 6.080 TL → 13 adet, 4.940 TL · −1.140 TL',
            'Çaydanlık · 20 adet, 12.000 TL → 19 adet, 11.400 TL · −600 TL'])
        self.assertEqual((result['selection']['direction'], result['selection']['movers']), ('drop', 4))

    def test_month_to_date_is_compared_with_the_same_days_and_keeps_the_limit(self):
        result = self.answer(period=_month(0), compare_to=_month(1), only='negative', order='asc', limit=3)
        lines = result['text'].splitlines()
        self.assertEqual(lines[:4], ['Bu ay ilk 8 günde 6 ürününüzün satışı geçen aya göre düştü.',
                                     'Satışı en çok düşen ürün Çaydanlık: 12 yerine 5 tane sattınız, 4.200 TL az.',
                                     'Toplam satışınız da geçen aydan 5.790 TL az.',
                                     "1–8 Aralık'ta 16.930 TL sattınız; iadelerden sonra 16.690 TL kaldı."])
        self.assertEqual(len(lines), 7)

    def test_rising_products(self):
        result = self.answer(period=NOVEMBER, compare_to=OCTOBER, only='positive', order='desc')
        self.assertEqual(result['text'].splitlines()[:3], [
            "Kasım'da 6 ürününüzün satışı Ekim'e göre arttı.",
            'Satışı en çok artan ürün Nevresim Takımı: 3 yerine 15 tane sattınız, 15.600 TL fazla.',
            "Toplam satışınız da Ekim'den 18.680 TL fazla."])

    def test_both_directions_name_what_rose_and_fell(self):
        """Eval #69 ve #30: ürünlerin satışı iki yönde; grafik ürün başına fark."""
        result = self.answer(period=NOVEMBER, compare_to=OCTOBER, order='desc', limit=10)
        self.assertEqual(result['text'].splitlines()[:6], [
            "Kasım'da Ekim'den 18.680 TL fazla sattınız: 6 ürünün satışı arttı, 4 ürünün satışı düştü.",
            'Satışı en çok artan ürün Nevresim Takımı: 3 yerine 15 tane sattınız, 15.600 TL fazla.',
            'Satışı en çok düşen ürün Avize: 7 yerine 3 tane sattınız, 8.800 TL az.',
            "Kasım'da 84.570 TL sattınız; iadelerden sonra 80.070 TL kaldı.",
            'Nevresim Takımı · 3 adet, 3.900 TL → 15 adet, 19.500 TL · +15.600 TL',
            'Avize · 7 adet, 15.400 TL → 3 adet, 6.600 TL · −8.800 TL'])
        self.assertEqual(result['chart']['type'], 'hbar')
        self.assertEqual([(f['label'], f['value']) for f in result['chart']['figures'][:2]],
                         [('Nevresim Takımı', 15600), ('Avize', -8800)])
        self.assertEqual((result['selection']['movers'], result['selection']['others']), (6, 4))

    def test_rising_categories(self):
        """Eval #76."""
        result = self.answer(period=NOVEMBER, compare_to=OCTOBER, group_by='category', only='positive',
                             order='desc', limit=10)
        self.assertEqual(result['text'].splitlines(), [
            "Kasım'da 3 kategorinizin satışı Ekim'e göre arttı.",
            'Satışı en çok artan kategori Ev Tekstili: 22 yerine 43 tane sattınız, 17.220 TL fazla.',
            "Toplam satışınız da Ekim'den 18.680 TL fazla.",
            "Kasım'da 84.570 TL sattınız; iadelerden sonra 80.070 TL kaldı.",
            'Ev Tekstili · 22 adet, 7.320 TL → 43 adet, 24.540 TL · +17.220 TL',
            'Dekorasyon · 43 adet, 11.670 TL → 50 adet, 12.910 TL · +1.240 TL',
            'Mutfak · 79 adet, 26.550 TL → 63 adet, 27.470 TL · +920 TL'])

    def test_orders_by_city_this_month_against_the_same_days(self):
        """Eval #70: neyin azalıp arttığı açıkça (sipariş sayısı), tablo şehir başına sipariş."""
        result = self.answer(metric='orders', period=_month(0), compare_to=_month(1), group_by='region',
                             order='desc', limit=10, sort_by=None)
        self.assertEqual(result['text'].splitlines(), [
            'Bu ay ilk 8 günde 24 sipariş aldınız; geçen ayın aynı günlerinde 31 sipariş almıştınız.',
            'Sipariş sayısı 3 şehirde azaldı, 2 şehirde arttı.',
            'Sipariş sayısı en çok azalan şehir Bursa: geçen ayın aynı günlerinde 8 sipariş, bu ay 2 sipariş.',
            'Sipariş sayısı en çok artan şehir Ankara: geçen ayın aynı günlerinde 5 sipariş, bu ay 7 sipariş.',
            'Bursa · 8 → 2 sipariş · −6', 'Antalya · 8 → 5 sipariş · −3', 'Ankara · 5 → 7 sipariş · +2',
            'İstanbul · 5 → 7 sipariş · +2', 'İzmir · 5 → 3 sipariş · −2'])

    def test_unit_changes_show_the_unit_difference(self):
        result = self.answer(metric='units', period=NOVEMBER, compare_to=OCTOBER, group_by='category',
                             order='desc', limit=10)
        lines = result['text'].splitlines()
        self.assertEqual(lines[0], "Kasım'da Ekim'den 26 ürün fazla sattınız: 3 kategorinin satış adedi arttı, "
                                   '1 kategorinin satış adedi düştü.')
        self.assertIn('Mutfak · 79 adet, 26.550 TL → 63 adet, 27.470 TL · −16 adet', lines)

    def test_product_orders_keep_the_old_path(self):
        result = self.answer(metric='orders', period=NOVEMBER, compare_to=OCTOBER, order='desc', limit=10)
        self.assertNotIn('selection', result)


if __name__ == '__main__':
    unittest.main()
