"""Tek gün cevap paketi (src/day_package.py). Rakamlar aşağıdaki satırlardan elle hesaplandı.

- Önceki 4 hafta (3-30 Kasım): 10 kayıtlı gün, her biri 1.000 TL ve 1 sipariş → ortalama 1.000 TL, 1 sipariş.
- 1 Aralık 2026 Salı: S100 Lamba 1 adet 1.500 TL (kâr 300), S101 Kalem 2 adet 500 TL (kâr -60) → 2.000 TL,
  2 sipariş; ortalamadan %100 fazla. Lamba payı %75. Kalem 60 TL zarar.
- 2 Aralık 400 TL, 3 Aralık 600 TL → o günden bu yana ortalama 500 TL, önceki 4 haftadan %50 düşük.
"""
from datetime import date
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from src.day_package import day_package, package_text
from src.importing import ImportConfig
from src.sales_tools import answer_with_tools
from src.summary import MAX_CHARS, summarize

TODAY = date(2026, 12, 8)
BASELINE = [(f'2026-11-{day:02d}', f'B{day}', 'Kalem', 2, 1000, 100) for day in (3, 6, 9, 12, 15, 18, 21, 24, 27, 30)]
ROWS = BASELINE + [
    ('2026-12-01', 'S100', 'Lamba', 1, 1500, 300),
    ('2026-12-01', 'S101', 'Kalem', 2, 500, -60),
    ('2026-12-02', 'S102', 'Kalem', 1, 400, 40),
    ('2026-12-03', 'S103', 'Kalem', 1, 600, 60),
]
DAY = {'start': '2026-12-01', 'end': '2026-12-01'}


def item(metric='sales', period=DAY, **extra):
    return {'metric': metric, 'period': period, 'answer': {'status': 'ok'}, **extra}


class _File(unittest.TestCase):
    rows = ROWS

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'sales.csv'
        self.path.write_text('date,order,product,quantity,sales,profit\n'
                             + '\n'.join(','.join(map(str, row)) for row in self.rows) + '\n', encoding='utf-8')
        self.config = ImportConfig(mapping={'date': 'date', 'order_id': 'order', 'product': 'product',
                                            'quantity': 'quantity', 'sales': 'sales', 'profit': 'profit'},
                                   mapping_reviewed=True, currency='TRY', allow_returns=True)

    def package(self, entry=None, **options):
        return day_package(entry or item(), self.path, self.config, TODAY, **options)


class DayPackageTests(_File):
    def test_full_package(self):
        lines = self.package()
        self.assertEqual(lines, [
            '1 Aralık 2026 Salı: 2 sipariş, toplam 2.000 TL satış.',
            'Satılan ürünler: Lamba (1 adet, 1.500 TL), Kalem (2 adet, 500 TL).',
            'Önceki 4 haftanın kayıtlı gün ortalaması 1.000 TL; bu gün (2.000 TL) ortalamadan %100 fazla.',
            'Dosyadaki 13 kayıtlı günün en yüksek günü.',
            'Günün satışının %75 kadarı tek üründen geldi: Lamba (1.500 TL).',
            '⚠ Kalem o gün 60 TL zarar ettirdi (2 adet satıldı).',
            'O günden bu yana (2 Aralık – 3 Aralık) kayıtlı gün ortalaması 500 TL; önceki 4 haftanın '
            'ortalamasından (1.000 TL) %50 düşük.',
            'Şunu da sorabilirsin: “Kalem ürününün aylık kârı nasıl gidiyor?”',
        ])
        self.assertTrue(package_text(lines).startswith('Analiz:\n• 1 Aralık 2026 Salı'))

    def test_orders_compare_order_counts(self):
        lines = self.package(item('orders'))
        self.assertIn('Önceki 4 haftanın kayıtlı gün ortalaması 1 sipariş; bu gün (2 sipariş) ortalamadan %100 fazla.',
                      lines)

    def test_only_for_a_single_day_total(self):
        week = {'start': '2026-12-01', 'end': '2026-12-07'}
        for entry in (item(period=week), item(group_by='product'), item(compare_to=DAY), item('margin'),
                      {**item(), 'answer': {'status': 'unavailable'}}):
            self.assertEqual(self.package(entry), [], entry)

    def test_positive_return_rows_would_inflate_totals(self):
        rule = {'method': 'status', 'column': 'status', 'values': ['İade']}
        self.assertEqual(self.package(returns_rule=rule), [])
        self.assertTrue(self.package(returns_rule={'method': 'negative_quantity'}))

    def test_day_without_records_gives_no_package(self):
        self.assertEqual(self.package(item(period={'start': '2026-12-05', 'end': '2026-12-05'})), [])

    def test_last_day_has_no_since_and_suggestion_from_top_product(self):
        late = {'start': '2026-12-03', 'end': '2026-12-03'}
        lines = self.package(item(period=late))
        self.assertFalse(any('O günden bu yana' in line for line in lines))  # 3 Aralık'tan sonra kayıt yok
        self.assertEqual(lines[-1], 'Şunu da sorabilirsin: “Kalem için aylık satış trendi”')


class ThinBaselineTests(_File):
    rows = ROWS[-4:]  # önceki 4 haftada kayıt yok

    def test_average_needs_at_least_seven_days(self):
        lines = self.package()
        self.assertFalse(any('ortalama' in line for line in lines))
        self.assertIn('⚠ Kalem o gün 60 TL zarar ettirdi (2 adet satıldı).', lines)


class NettedReturnTests(_File):
    rows = ROWS + [('2026-12-01', 'S100', 'Lamba', -1, -1500, -300)]  # Lamba aynı gün iade edildi

    def test_negative_rows_are_netted(self):
        lines = self.package(returns_rule={'method': 'negative_quantity'})
        self.assertEqual(lines[0], '1 Aralık 2026 Salı: 2 sipariş, toplam 500 TL satış.')
        self.assertIn('Lamba (0 adet, 0 TL)', lines[1])


def model_reply(**arguments):
    return {'choices': [{'finish_reason': 'tool_calls', 'message': {'content': '', 'tool_calls': [
        {'id': 'c1', 'type': 'function', 'function': {'name': 'query', 'arguments': json.dumps(arguments)}}]}}]}


def text_reply(content):
    return {'choices': [{'finish_reason': 'stop', 'message': {'content': content}}]}


class IntegrationTests(_File):
    def test_package_reaches_the_answer_and_the_summary_material(self):
        sent = []

        def transport(payload):
            sent.append(payload)
            if len(sent) == 1:
                return model_reply(metric='sales', period={'type': 'date', 'month': 12, 'day': 1})
            return text_reply('1 Aralık Salı 2 siparişte 2.000 TL sattınız; ortalamadan %100 fazla. '
                              'Şunu da sorabilirsin: “Kalem ürününün aylık kârı nasıl gidiyor?”')

        result = answer_with_tools('7 gün önce ne sattım?', self.path, self.config, TODAY, transport=transport,
                                   summarize=True)
        self.assertIn('Analiz:', result['text'])
        self.assertIn('Analiz:', sent[1]['messages'][-1]['content'])
        self.assertEqual(result['summary']['status'], 'ok')
        self.assertTrue(result['text'].startswith('1 Aralık Salı 2 siparişte'))

    def test_longer_summary_is_allowed_only_with_a_package(self):
        long = 'Satış 2.000 TL oldu ve ortalamadan %100 fazla. ' * (MAX_CHARS // 45 + 1)
        self.assertGreater(len(long.strip()), MAX_CHARS)
        reply = lambda payload: text_reply(long)  # noqa: E731
        with_package = summarize('soru', 'Satış 2.000 TL, %100.\n\nAnaliz:\n• x', transport=reply)
        without = summarize('soru', 'Satış 2.000 TL, %100.', transport=reply)
        self.assertEqual(with_package['status'], 'ok')
        self.assertEqual(without['reason'], 'too_long')


if __name__ == '__main__':
    unittest.main()
