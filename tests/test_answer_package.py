"""Cevap paketi, tek gün dışındaki türler (src/answer_package.py). Rakamlar aşağıdaki satırlardan elle hesaplandı.

Her ay (Temmuz-Kasım 2026) 5'inde ve 20'sinde birer Lamba ve Kalem satırı; aylık toplamlar:
              Lamba   Kalem   Toplam
  Temmuz      1.000     500    1.500   (dosya 5 Temmuz'da başlıyor: tam ay sayılmaz)
  Ağustos     1.000     500    1.500
  Eylül       1.200     600    1.800
  Ekim          800     700    1.500
  Kasım       2.000     400    2.400   Kalem kârı -40 (zarar)
Aralık: 2 ve 5'inde Lamba 300 + Kalem 100 → 800 TL, 2 kayıtlı gün → gün ortalaması 400 TL (dosyanın son günü 5 Aralık).

- Kasım / Ekim: 2.400 / 1.500 → %60 artış. Lamba +1.200, Kalem -300 (toplam değişimin %33'ü, ters yönde).
- 4 tam ay (Ağustos-Kasım) içinde Kasım en yüksek. Tam ay ortalaması 1.800 TL; Kasım %33 üstünde.
- Kasım gün ortalaması 2.400 / 2 = 1.200 TL; Aralık 400 TL → %67 düşük.
- 1-5 Aralık 800 TL; 1-5 Kasım (yalnızca 5 Kasım) 1.200 TL → %33 düşüş.
"""
from dataclasses import replace
from datetime import date
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import pandas as pd

from src.answer_package import build_package, change, fmt, loss_line, previous_span, signed
from src.importing import ImportConfig
from src.sales_tools import answer_with_tools

TODAY = date(2026, 12, 8)
MONTHS = {7: (1000, 500), 8: (1000, 500), 9: (1200, 600), 10: (800, 700), 11: (2000, 400)}


def _rows():
    rows, number = [], 0
    for month, (lamba, kalem) in MONTHS.items():
        for day in (5, 20):
            number += 2
            kalem_profit = -20 if month == 11 else kalem // 20
            rows.append((f'2026-{month:02d}-{day:02d}', f'S{number}', 'Lamba', lamba // 200, lamba // 2, lamba // 10))
            rows.append((f'2026-{month:02d}-{day:02d}', f'S{number + 1}', 'Kalem', kalem // 100, kalem // 2,
                         kalem_profit))
    for day in (2, 5):
        number += 2
        rows.append((f'2026-12-{day:02d}', f'S{number}', 'Lamba', 3, 300, 60))
        rows.append((f'2026-12-{day:02d}', f'S{number + 1}', 'Kalem', 2, 100, 10))
    return rows


NOVEMBER = {'start': '2026-11-01', 'end': '2026-11-30', 'rule': 'complete_month'}
OCTOBER = {'start': '2026-10-01', 'end': '2026-10-31', 'rule': 'complete_month'}


def item(metric='sales', period=NOVEMBER, answer=None, **extra):
    return {'metric': metric, 'period': period, 'answer': answer or {'status': 'ok'}, **extra}


def ranking(*labels):
    return {'status': 'ok', 'rankings': [{'order': 'desc', 'rows': [{'label': label} for label in labels]}]}


class _File(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'sales.csv'
        self.path.write_text('date,order,product,quantity,sales,profit\n'
                             + '\n'.join(','.join(map(str, row)) for row in _rows()) + '\n', encoding='utf-8')
        self.config = ImportConfig(mapping={'date': 'date', 'order_id': 'order', 'product': 'product',
                                            'quantity': 'quantity', 'sales': 'sales', 'profit': 'profit'},
                                   mapping_reviewed=True, currency='TRY', allow_returns=True)

    def package(self, entry, config=None, **options):
        return build_package(entry, self.path, config or self.config, TODAY, **options)


class TotalTests(_File):
    def test_month_total(self):
        self.assertEqual(self.package(item()), [
            'En çok satanlar: Lamba (2.000 TL), Kalem (400 TL).',
            'Ekim 2026 ile kıyasla %60 artış (o dönem 1.500 TL).',
            'Dosyadaki 4 tam ay içinde en yüksek ay.',
            '⚠ Kalem bu dönemde 40 TL zarar ettirdi.',
            'O dönemden bu yana (1–5 Aralık) kayıtlı gün ortalaması 400 TL; dönem ortalaması 1.200 TL, '
            'bundan %67 düşük.',
            'Şunu da sorabilirsin: “Kalem ürününün aylık kârı nasıl gidiyor?”',
        ])

    def test_loss_line_names_every_losing_product(self):
        frame = pd.DataFrame({'product': ['Kalem', 'Defter', 'Silgi', 'Cetvel', 'Lamba'],
                              'profit': [-40.0, -90.0, -10.0, -5.0, 300.0]})
        line, worst = loss_line(frame, 'product', 'TL')
        self.assertEqual(line, '⚠ 4 ürün zararda: Defter (90 TL), Kalem (40 TL), Silgi (10 TL) ve 1 ürün daha.')
        self.assertEqual(worst, 'Defter')
        line, _ = loss_line(frame.iloc[:2], 'product', 'TL')
        self.assertEqual(line, '⚠ 2 ürün zararda: Defter (90 TL), Kalem (40 TL).')

    def test_no_comparison_when_previous_period_is_not_in_the_file(self):
        august = {'start': '2026-08-01', 'end': '2026-08-31', 'rule': 'complete_month'}
        lines = self.package(item(period=august))
        self.assertFalse(any('ile kıyasla' in line for line in lines))  # Temmuz 5'inde başlıyor


class CompareTests(_File):
    def test_full_months(self):
        lines = self.package(item(compare_to=OCTOBER))
        self.assertEqual(lines[0], 'Değişimin en büyük kaynağı Lamba (+1.200 TL); ters yönde en çok Kalem (-300 TL).')
        self.assertIn('Dosyadaki 4 tam ay içinde en yüksek ay.', lines)
        self.assertEqual(lines[-1], 'Şunu da sorabilirsin: “Kasım 2026 ve Ekim 2026 satışını ürün bazında karşılaştır”')

    def test_month_to_date_uses_the_same_days(self):
        december = {'start': '2026-12-01', 'end': '2026-12-05'}
        lines = self.package(item(period=december, compare_to={**NOVEMBER, 'rule': None}))
        self.assertEqual(lines[0], 'Eşit gün kıyası: 1–5 Aralık 800 TL, 1–5 Kasım 1.200 TL (%33 düşüş).')


class RankingTests(_File):
    def test_previous_ranks_loss_and_since(self):
        lines = self.package(item(group_by='product', answer=ranking('Lamba', 'Kalem')))
        self.assertEqual(lines, [
            'Ekim 2026 sıralamasına göre: Lamba yerini korudu (1.); Kalem yerini korudu (2.).',
            '⚠ Kalem bu dönemde 40 TL zarar ettirdi.',
            'O dönemden bu yana (1–5 Aralık) ilk sırada yine Lamba var.',
            'Şunu da sorabilirsin: “Kalem ürününün aylık kârı nasıl gidiyor?”',
        ])

    def test_grouped_compare_counts_risers_and_fallers(self):
        lines = self.package(item(group_by='product', compare_to=OCTOBER, answer=ranking('Lamba', 'Kalem')))
        self.assertEqual(lines[0], 'Artan ürün: 1, düşen: 1.')
        self.assertEqual(lines[-1], 'Şunu da sorabilirsin: “Kalem için aylık satış trendi”')


class TrendTests(_File):
    PERIOD = {'start': '2026-07-01', 'end': '2026-12-05'}

    def test_monthly_trend(self):
        self.assertEqual(self.package(item(period=self.PERIOD, group_by='month')), [
            'Son 3 tam ayda (Eylül, Ekim, Kasım) satış iniş çıkışlı.',
            'Tam ayların ortalaması 1.800 TL; son tam ay Kasım 2026 (2.400 TL) ortalamaya göre %33 artış.',
            'En büyük aylık değişim Kasım 2026: %60 artış. Değişimin en büyük kaynağı Lamba (+1.200 TL); '
            'ters yönde en çok Kalem (-300 TL).',
            'Bu ay (1–5 Aralık) kayıtlı gün ortalaması 400 TL; Kasım 2026 ortalamasından %67 düşük.',
            'Şunu da sorabilirsin: “Kasım 2026 ve Ekim 2026 satışını ürün bazında karşılaştır”',
        ])

    def test_breakdown_by_product(self):
        self.assertEqual(self.package(item(period=self.PERIOD, group_by='month', breakdown='product')), [
            'Ağustos 2026 ile Kasım 2026 arasında en çok artan Lamba (+1.000 TL), en çok düşen Kalem (-100 TL).',
            'Son tam ayda (Kasım 2026) ilk sırada Lamba (2.000 TL).',
            'Bu ay (1–5 Aralık) ilk sırada yine Lamba var.',
            'Şunu da sorabilirsin: “Kalem için aylık satış trendi”',
        ])


class SafetyTests(_File):
    def test_no_package_for_returns_errors_or_special_order_formats(self):
        self.assertEqual(self.package(item(metric='returns')), [])
        self.assertEqual(self.package(item(answer={'status': 'error'})), [])
        self.assertEqual(self.package(item(), config=replace(self.config, orders={'count': 'rows'})), [])

    def test_formats(self):
        self.assertEqual(fmt('margin', -6.7, 'TL'), '-%6,7')
        self.assertEqual(signed('margin', 0.6, 'TL'), '+0,6 puan')
        self.assertEqual(change('sales', 2400, 1500), '%60 artış')
        self.assertEqual(change('margin', 14.8, 13.5), '+1,3 puan')
        self.assertIsNone(change('sales', 10, 0))

    def test_previous_span(self):
        self.assertEqual(previous_span(date(2026, 11, 1), date(2026, 11, 30)), (date(2026, 10, 1), date(2026, 10, 31)))
        self.assertEqual(previous_span(date(2026, 12, 1), date(2026, 12, 8)), (date(2026, 11, 1), date(2026, 11, 8)))
        self.assertEqual(previous_span(date(2026, 11, 10), date(2026, 11, 16)), (date(2026, 11, 3), date(2026, 11, 9)))
        self.assertEqual(previous_span(date(2026, 9, 1), date(2026, 11, 30)), (date(2026, 6, 1), date(2026, 8, 31)))


def model_reply(**arguments):
    return {'choices': [{'finish_reason': 'tool_calls', 'message': {'content': '', 'tool_calls': [
        {'id': 'c1', 'type': 'function', 'function': {'name': 'query', 'arguments': json.dumps(arguments)}}]}}]}


class IntegrationTests(_File):
    def test_package_replaces_highlights_in_the_answer(self):
        def transport(payload):
            return model_reply(metric='sales', period={'type': 'month', 'month': 11},
                               compare_to={'type': 'month', 'month': 10})

        result = answer_with_tools('Kasım Ekim’e göre nasıl?', self.path, self.config, TODAY, transport=transport)
        self.assertIn('Analiz:\n• Değişimin en büyük kaynağı Lamba', result['text'])
        self.assertNotIn('Öne çıkanlar', result['text'])
        self.assertEqual(result['results'][0]['insights'], [])


if __name__ == '__main__':
    unittest.main()
