"""Aylık kırılım (17 Aralık kalıbı): eval #63–66 ve #68 eval verisinde. Neyin arttığı/düştüğü her satırda yazar."""
import tempfile
import unittest
from pathlib import Path

from eval import data
from eval.answer_rules import slot_text_problems
from eval.golden import _transport
from src.contracts_v2 import BreakdownTable
from src.importing import ImportConfig
from src.sales_tools import answer_with_tools

WHOLE = {'type': 'unspecified'}


class BreakdownTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.path = data.write_dataset(Path(tempfile.mkdtemp()) / 'satis.csv')
        cls.config = ImportConfig(mapping=dict(data.COLUMNS), mapping_reviewed=True, currency='TRY',
                                  allow_returns=True)

    def answer(self, **call):
        call = {'metric': 'sales', 'period': WHOLE, 'group_by': 'month', 'breakdown': 'product', 'order': 'desc',
                'limit': 5, **call}
        return answer_with_tools('q', self.path, self.config, data.TODAY, transport=_transport([call]),
                                 returns_rule=data.RETURN_RULE, present=True)

    def lines(self, result):
        self.assertEqual(slot_text_problems(result['text']), [])
        return result['text'].splitlines()

    def test_monthly_sales_by_product(self):
        """#63: son tam ayın ilki, en çok artan ve düşen, eksik ve bitmemiş ay; tablo ürün başına ay ay."""
        result = self.answer()
        lines = self.lines(result)
        self.assertEqual(lines[:5], [
            "Kasım'da en çok satan ürününüz Nevresim Takımı: 15 adet, 19.500 TL.",
            "Haziran'dan Kasım'a satışı en çok artan ürün Nevresim Takımı: Haziran'da 9.100 TL, Kasım'da 19.500 TL "
            'sattınız.',
            "Satışı en çok düşen ürün Avize: Haziran'da 11.000 TL, Kasım'da 6.600 TL sattınız.",
            'Ağustos için dosyada kayıt yok; Aralık henüz 8 günlük, listede yok.',
            'Avize · Haziran 11.000 · Temmuz 17.600 · Ağustos kayıt yok · Eylül 13.200 · Ekim 15.400 · Kasım 6.600 TL'])
        self.assertEqual(len(lines), 9)
        chart = result['chart']
        self.assertEqual(chart['type'], 'lines')
        self.assertEqual(len({f['series'] for f in chart['figures']}), 5)
        self.assertIsNone(next(f for f in chart['figures'] if f['label'] == '2026-08')['value'])

    def test_monthly_orders_by_city_this_year(self):
        """#65: dosya Haziran'da başlıyor; sipariş sayısı şehir başına."""
        lines = self.lines(self.answer(metric='orders', period={'type': 'year_to_date'}, breakdown='region'))
        self.assertEqual(lines[:4], [
            "Kasım'da en çok sipariş gelen şehir Bursa: 27 sipariş.",
            "Haziran'dan Kasım'a sipariş sayısı en çok artan şehir Bursa: Haziran'da 9 sipariş, Kasım'da 27 sipariş.",
            "Sipariş sayısı en çok azalan şehir Ankara: Haziran'da 22 sipariş, Kasım'da 17 sipariş.",
            "Dosyanız 1 Haziran 2026'da başlıyor ve Ağustos için kayıt yok; Aralık henüz 8 günlük, listede yok."])
        self.assertIn('Bursa · Haziran 9 · Temmuz 21 · Ağustos kayıt yok · Eylül 21 · Ekim 15 · Kasım 27 sipariş', lines)

    def test_monthly_profit_by_category(self):
        """#64: kâr iadeler düşülmüş."""
        lines = self.lines(self.answer(metric='profit', period={'type': 'last_n', 'n': 3, 'unit': 'month'},
                                       breakdown='category'))
        self.assertEqual(lines[:3], [
            "Kasım'da en çok kâr eden kategoriniz Ev Tekstili: 4.550 TL.",
            "Eylül'den Kasım'a kârı en çok artan kategori Ev Tekstili: Eylül'de 3.620 TL, Kasım'da 4.550 TL kâr "
            'ettiniz.',
            "Kârı en çok düşen kategori Aydınlatma: Eylül'de 4.620 TL, Kasım'da 3.660 TL kâr ettiniz."])

    def test_top_three_products_compare_among_themselves(self):
        """#66: 'en çok satan 3 ürün': ilk ve en çok artan/düşen bu üçün içinden."""
        result = self.answer(limit=3)
        lines = self.lines(result)
        self.assertEqual(lines[0], "Bu ürünler içinde Kasım'da en çok satan ürün Masa Lambası: 29 adet, 13.050 TL; "
                                   'iadelerden sonra 12.600 TL kaldı.')
        self.assertEqual([row['label'] for row in result['table']['rows']], ['Avize', 'Döküm Tava', 'Masa Lambası'])

    def test_filtered_breakdown_names_the_filter_and_its_empty_month(self):
        """#68: süzgeçte kaydı olmayan ay 'dosyada kayıt yok' değil."""
        lines = self.lines(self.answer(filters={'category': ['Mutfak']}))
        self.assertEqual(lines[0], "Kasım'da Mutfak kategorisinde en çok satan ürününüz Döküm Tava: 13 adet, 12.350 TL; "
                                   'iadelerden sonra 10.450 TL kaldı.')
        self.assertEqual(lines[3], 'Ağustos için Mutfak kategorisinde kayıt yok; Aralık henüz 8 günlük, listede yok.')

    def test_margin_breakdown_writes_percents(self):
        """19 Aralık: kâr marjı kırılımı yeni kalıpta; metinde ve Ayrıntı'da hücreler yüzde."""
        result = self.answer(metric='margin', breakdown='category')
        self.assertEqual(result['text'].split('\n')[0], "Kasım'da kâr marjı en yüksek kategoriniz Aydınlatma: %19,1.")
        self.assertIn('Ev Tekstili · Haz %21,2 · Tem %23,4 · Ağu kayıt yok', result['details'])

    def test_table_rows_follow_the_months(self):
        with self.assertRaises(ValueError):
            BreakdownTable.model_validate({'type': 'breakdown', 'metric': 'sales', 'group': 'product',
                                           'months': ['2026-10', '2026-11'],
                                           'rows': [{'label': 'Vazo', 'values': [1]}]})
        with self.assertRaises(ValueError):
            BreakdownTable.model_validate({'type': 'breakdown', 'metric': 'sales', 'group': 'product',
                                           'months': ['2026-10', '2026-11'],
                                           'rows': [{'label': 'Vazo', 'values': [1, 2]}],
                                           'rise': {'label': 'Vazo', 'before': 2, 'after': 1}})


if __name__ == '__main__':
    unittest.main()
