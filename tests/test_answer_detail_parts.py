"""Ayrıntı üç parça (18 Aralık 2026): tam liste en fazla 10 satır, notlar, hesap — eval verisiyle, model yok."""
from pathlib import Path
import tempfile
import unittest

from eval import data
from eval.golden import _transport
from src.answer_detail_parts import DETAIL_ROWS
from src.importing import ImportConfig
from src.sales_tools import answer_with_tools

NOVEMBER = {'type': 'month', 'month': 11}


class DetailPartsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.path = data.write_dataset(Path(cls.folder.name) / 'eval_data.csv')
        cls.money = data.write_money(Path(cls.folder.name) / 'eval_money.csv', data.load(cls.path))
        cls.config = ImportConfig(mapping=dict(data.COLUMNS), mapping_reviewed=True, currency='TRY',
                                  allow_returns=True)

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def details(self, call):
        result = answer_with_tools('q', self.path, self.config, data.TODAY, transport=_transport([call]),
                                   returns_rule=data.RETURN_RULE, money_path=self.money, present=True)
        return result['details']

    def part(self, text, title):
        block = next(block for block in text.split('\n\n') if block.startswith(title + ':'))
        return block.split('\n')[1:]

    def test_sales_total_lists_products_then_notes_then_calculation(self):
        text = self.details({'metric': 'sales', 'period': NOVEMBER})
        rows = self.part(text, 'Bütün ürünler')
        self.assertLessEqual(len(rows), DETAIL_ROWS)
        self.assertEqual(rows[0], '- Nevresim Takımı · 15 satıldı · 19.500 TL')
        self.assertIn('- Döküm Tava · 13 satıldı · 2 iade · 12.350 TL', rows)
        self.assertEqual(self.part(text, 'Hesap'),
                         ['Satış iadeler düşülmeden 84.570 TL; iade edilen 4.500 TL düşülünce 80.070 TL.'])
        self.assertNotIn('Analiz', text)
        self.assertNotIn('%', '\n'.join(rows))  # eski % paylar yok

    def test_margin_details_explain_sales_after_returns(self):
        text = self.details({'metric': 'margin', 'period': NOVEMBER})
        rows = self.part(text, 'Bütün ürünlerin kâr marjı')
        self.assertEqual(rows[0], '- Çaydanlık · −%6,7 · 10.800 TL satıştan 720 TL zarar')
        self.assertIn('11.855 TL ÷ 80.070 TL = %14,8', self.part(text, 'Hesap')[0])

    def test_trend_details_give_each_month_with_returns_and_gaps(self):
        text = self.details({'metric': 'sales', 'group_by': 'month',
                             'period': {'type': 'range', 'start': {'month': 6, 'day': 1},
                                        'end': {'month': 11, 'day': 30}}})
        rows = self.part(text, 'Ay ay')
        self.assertIn('- Ağustos · kayıt yok', rows)
        self.assertIn('- Kasım · 188 satıldı · 11 iade · 84.570 TL · kalan 80.070 TL', rows)

    def test_payout_details_break_down_other_deductions(self):
        text = self.details({'metric': 'payout', 'period': NOVEMBER})
        self.assertIn('- Stopaj · −845,70 TL', self.part(text, 'Diğer kesintiler'))
        self.assertTrue(self.part(text, 'Hesap')[0].endswith('= 60.729,80 TL.'))
        self.assertEqual(text.count('işlem tarihine'), 1)  # tarih notu bir kez

    def test_comparison_details_list_both_periods_per_product(self):
        text = self.details({'metric': 'sales', 'period': NOVEMBER, 'compare_to': {'type': 'month', 'month': 10}})
        rows = self.part(text, 'Ürün ürün fark (Ekim → Kasım)')
        self.assertIn('- Nevresim Takımı · 3 tane, 3.900 TL → 15 tane, 19.500 TL', rows)
        self.assertEqual(self.part(text, 'Hesap'), ['Fark: 84.570 TL (Kasım) − 65.890 TL (Ekim) = +18.680 TL.'])


if __name__ == '__main__':
    unittest.main()
