"""P3a içgörü paketi: değişimin kaynağı, dönemin dosyadaki sırası, yoğunlaşma.

Sentetik dosya, model çağrılmadan (sahte model cevabı). Bugün 2026-12-08. Aylık satışlar (TL) elle:

    ay     Lamba  Masa  Kalem  Defter  | Ev (Lamba+Masa)  Kırtasiye  | Toplam
    Haz     1000     -    400       -  |  1000              400      |  1400
    Tem     1100     -    600       -  |  1100              600      |  1700
    Ağu     1200     -    600       -  |  1200              600      |  1800
    Eyl      700     -    800       -  |   700              800      |  1500
    Eki     1000   500    900     100  |  1500             1000      |  2500
    Kas     1500  2000    400     100  |  3500              500      |  4000
    Ara 1-3  100     -      -       -  (kısmi ay; sıralamaya girmez)

Kayıtlar her ayın 1'inde: dosya 1 Haziran'da başlar, Haziran tam aydır. Adet = satış/100, kâr = satış/10.
- Kasım/Ekim: toplam +1500 (%60). Ev +2000 (payı %133 > %100), Kırtasiye −500 (toplam farkın %33'ü).
- Ekim/Eylül: toplam +1000 (%66,7). Ev +800 → payı %80,0. Kırtasiye de arttı (+200): ters yönde giden yok.
- Eylül/Ağustos: toplam −300 (%16,7 düşüş). Ev −500 (pay %167 > %100), Kırtasiye +200 (farkın %67'si).
- Ağustos/Temmuz: toplam +100 (%5,9) → eşiğin (%10) altında, içgörü yok.
- Tam aylar (6), satışa göre: Kas 4000, Eki 2500, Ağu 1800, Tem 1700, Eyl 1500, Haz 1400.
  En yüksek Kasım, en düşük Haziran, sondan 2. Eylül; Ağustos ortada. Adette de sıra aynı.
- Yalnızca Ev, Kasım/Ekim: +2000; Masa +1500 → payı %75,0; Lamba +500.
"""
from dataclasses import replace
from datetime import date
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from src.importing import ImportConfig
from src.insights import build_insights, concentration, insight_lines
from src.sales_tools import answer_with_tools

SALES = {  # gün → {ürün: satış}
    '2026-06-01': {'Lamba': 1000, 'Kalem': 400},
    '2026-07-01': {'Lamba': 1100, 'Kalem': 600},
    '2026-08-01': {'Lamba': 1200, 'Kalem': 600},
    '2026-09-01': {'Lamba': 700, 'Kalem': 800},
    '2026-10-01': {'Lamba': 1000, 'Masa': 500, 'Kalem': 900, 'Defter': 100},
    '2026-11-01': {'Lamba': 1500, 'Masa': 2000, 'Kalem': 400, 'Defter': 100},
    '2026-12-03': {'Lamba': 100},
}
CATEGORY = {'Lamba': 'Ev', 'Masa': 'Ev', 'Kalem': 'Kırtasiye', 'Defter': 'Kırtasiye'}


def model_reply(**arguments):
    return {'choices': [{'finish_reason': 'tool_calls', 'message': {'content': '', 'tool_calls': [
        {'id': 'c1', 'type': 'function', 'function': {'name': 'query', 'arguments': json.dumps(arguments)}}]}}]}


def month(number):
    return {'type': 'month', 'month': number}


class _InsightFile(unittest.TestCase):
    """İçgörü katmanını tek başına sınar: cevap paketi (answer_package.py) kapalı, çünkü paket varken içgörüler
    gösterilmez."""

    def setUp(self):
        no_package = patch('src.sales_tools.build_package', return_value=[])
        no_package.start()
        self.addCleanup(no_package.stop)
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'sales.csv'
        lines = ['date,product,category,quantity,sales,profit']
        for day, products in SALES.items():
            for product, sales in products.items():
                lines.append(f'{day},{product},{CATEGORY[product]},{sales // 100},{sales},{sales // 10}')
        self.path.write_text('\n'.join(lines) + '\n', encoding='utf-8')
        self.config = ImportConfig(mapping={name: name for name in
                                            ('date', 'product', 'category', 'quantity', 'sales', 'profit')},
                                   mapping_reviewed=True, currency='TRY')

    def ask(self, config=None, **arguments):
        return answer_with_tools('soru', self.path, config or self.config, date(2026, 12, 8),
                                 transport=lambda payload: model_reply(**arguments))

    def insights(self, **arguments):
        answer = self.ask(**arguments)
        self.assertEqual(answer['status'], 'ok', answer['text'])
        return answer['results'][0]['insights']

    def kinds(self, **arguments):
        return [insight['kind'] for insight in self.insights(**arguments)]


class ChangeDriverTests(_InsightFile):
    def test_driver_share_within_total(self):
        insights = self.insights(metric='sales', period=month(10), compare_to=month(9))
        driver = next(i for i in insights if i['kind'] == 'change_driver')
        self.assertEqual(driver['text'],
                         'Satıştaki artışın %80,0 payı “Ev” kategorisinden geliyor (+800 TL).')
        self.assertEqual(driver['numbers'], ['80,0', '800 TL'])
        self.assertNotIn('opposite_mover', [i['kind'] for i in insights])  # Kırtasiye de arttı

    def test_driver_above_total_uses_amount_and_opposite_mover(self):
        insights = self.insights(metric='sales', period=month(11), compare_to=month(10))
        texts = {i['kind']: i['text'] for i in insights}
        # Ev +2000, toplam +1500: pay %133 olurdu; yüzde yerine tutar söylenir.
        self.assertEqual(texts['change_driver'], 'Satıştaki artış en çok “Ev” kategorisinden geldi (+2.000 TL).')
        self.assertEqual(texts['opposite_mover'], 'Buna karşılık “Kırtasiye” kategorisi 500 TL azaldı.')

    def test_small_change_has_no_driver(self):
        self.assertNotIn('change_driver', self.kinds(metric='sales', period=month(8), compare_to=month(7)))

    def test_decrease_wording(self):
        insights = self.insights(metric='sales', period=month(9), compare_to=month(8))
        texts = {i['kind']: i['text'] for i in insights}
        self.assertEqual(texts['change_driver'], 'Satıştaki düşüş en çok “Ev” kategorisinden geldi (−500 TL).')
        self.assertEqual(texts['opposite_mover'], 'Buna karşılık “Kırtasiye” kategorisi 200 TL arttı.')

    def test_single_category_filter_falls_back_to_products(self):
        insights = self.insights(metric='sales', period=month(11), compare_to=month(10), filters={'category': 'Ev'})
        driver = next(i for i in insights if i['kind'] == 'change_driver')
        self.assertEqual(driver['text'], 'Satıştaki artışın %75,0 payı “Masa” ürününden geliyor (+1.500 TL).')

    def test_profit_wording(self):
        insights = self.insights(metric='profit', period=month(10), compare_to=month(9))
        driver = next(i for i in insights if i['kind'] == 'change_driver')
        self.assertEqual(driver['text'], 'Kârdaki artışın %80,0 payı “Ev” kategorisinden geliyor (+80 TL).')


class PeriodRankTests(_InsightFile):
    def test_highest_month(self):
        insights = self.insights(metric='sales', period=month(11))
        self.assertEqual([i['text'] for i in insights], ['Kasım 2026, dosyadaki 6 tam ay içinde satışta en yüksek ay.'])
        self.assertEqual(insights[0]['numbers'], ['2026', '6'])

    def test_lowest_and_second_lowest(self):
        self.assertEqual(self.insights(metric='sales', period=month(6))[0]['text'],
                         'Haziran 2026, dosyadaki 6 tam ay içinde satışta en düşük ay.')
        self.assertEqual(self.insights(metric='units', period=month(9))[0]['text'],
                         'Eylül 2026, dosyadaki 6 tam ay içinde satılan adette sondan 2. sırada.')

    def test_middle_month_has_nothing_to_say(self):
        self.assertEqual(self.insights(metric='sales', period=month(8)), [])

    def test_partial_month_is_not_ranked(self):
        self.assertEqual(self.insights(metric='sales', period={'type': 'relative_month', 'months_ago': 0}), [])


class ConcentrationTests(unittest.TestCase):
    @staticmethod
    def ranking(shares, total_groups=None, **changes):
        rows = [{'rank': rank, 'label': f'Ürün {rank}', 'value': share, 'share_percent': share}
                for rank, share in enumerate(shares, 1)]
        return {'metric': 'sales', 'group_by': 'product', 'order': 'desc', 'total': 100.0,
                'total_groups': total_groups or len(shares), 'rows': rows, **changes}

    def test_single_product_dependence(self):
        insight, = concentration([self.ranking([45, 20, 15, 10, 10])])
        self.assertEqual(insight['text'], 'Toplam satışın %45,0 payı tek bir üründen geliyor: “Ürün 1”.')

    def test_top_three_share(self):
        insight, = concentration([self.ranking([30, 20, 15, 10, 10, 10, 5])])
        self.assertEqual(insight['text'], 'İlk 3 ürün, 7 ürün içinde toplam satışın %65,0 payını oluşturuyor.')

    def test_no_concentration_below_thresholds(self):
        self.assertEqual(concentration([self.ranking([20, 15, 10, 10, 10, 10, 10, 10, 5])]), [])

    def test_skipped_when_list_is_already_top_three(self):
        # Üç satırlık listede ranked_answer "listelenen 3 ... payı" diyor; içgörü tekrar etmez.
        self.assertEqual(concentration([self.ranking([30, 20, 15], total_groups=8)]), [])

    def test_skipped_for_profit_ascending_filtered_or_few_groups(self):
        for changes in ({'metric': 'profit'}, {'order': 'asc'}, {'only': 'positive'}):
            self.assertEqual(concentration([self.ranking([45, 20, 15, 10, 10], **changes)]), [], changes)
        self.assertEqual(concentration([self.ranking([50, 30, 20])]), [])


class SafetyAndTextTests(_InsightFile):
    def test_highlights_follow_the_answer_and_show_at_most_two(self):
        answer = self.ask(metric='profit', period=month(11), compare_to=month(10))
        text = answer['text']
        self.assertIn('Öne çıkanlar:\n• ', text)
        self.assertLess(text.index('Karşılaştırma'), text.index('Öne çıkanlar'))
        self.assertLessEqual(text.split('Öne çıkanlar:')[1].count('•'), 2)

    def test_no_highlights_section_when_nothing_stands_out(self):
        self.assertNotIn('Öne çıkanlar', self.ask(metric='sales', period=month(8))['text'])
        self.assertEqual(insight_lines([]), '')

    def test_returns_rule_or_order_format_disables_insights(self):
        answer = self.ask(metric='sales', period=month(11), compare_to=month(10))
        item = answer['results'][0]
        self.assertTrue(item['insights'])
        self.assertEqual(build_insights(item, self.path, self.config, returns_rule={'method': 'negative_sales'}), [])
        per_row = replace(self.config, orders={'count': 'rows'})
        self.assertEqual(build_insights(item, self.path, per_row), [])

    def test_every_number_in_a_text_is_listed(self):
        for arguments in ({'metric': 'sales', 'period': month(11), 'compare_to': month(10)},
                          {'metric': 'sales', 'period': month(10), 'compare_to': month(9)},
                          {'metric': 'units', 'period': month(9)}):
            for insight in self.insights(**arguments):
                text = insight['text']
                for number in insight['numbers']:
                    self.assertIn(number, text)


if __name__ == '__main__':
    unittest.main()
