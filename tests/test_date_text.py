"""Kullanıcıya giden tarihler gün-ay-yıl yazılır; program içinde yıl-ay-gün kalır."""
import io
import re
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import date, datetime
from pathlib import Path

from src.date_text import day_words, period_words, table_date

ISO_DAY = re.compile(r'\b\d{4}-\d{2}-\d{2}\b')


class DateTextTests(unittest.TestCase):
    def test_sentence_day_starts_with_the_day(self):
        self.assertEqual(day_words('2026-03-14'), '14 Mart 2026')
        self.assertEqual(day_words(date(2026, 1, 1)), '1 Ocak 2026')
        self.assertEqual(day_words(datetime(2026, 12, 31, 23, 59)), '31 Aralık 2026')

    def test_table_day_is_day_month_year_with_dots(self):
        self.assertEqual(table_date('2026-03-04'), '04.03.2026')
        self.assertEqual(table_date(date(2026, 11, 1)), '01.11.2026')
        self.assertEqual(table_date('2026-03-04T10:15:00'), '04.03.2026')

    def test_missing_table_day_is_a_dash(self):
        self.assertEqual(table_date(None), '—')
        self.assertEqual(table_date(''), '—')

    def test_periods_read_naturally(self):
        self.assertEqual(period_words('2026-03-14', '2026-03-14'), '14 Mart 2026')
        self.assertEqual(period_words('2026-11-01', '2026-11-30'), 'Kasım 2026')
        self.assertEqual(period_words('2026-01-01', '2026-12-31'), 'Ocak – Aralık 2026')
        self.assertEqual(period_words('2026-10-20', '2026-11-20'), '20 Ekim 2026 – 20 Kasım 2026')

    def test_old_import_paths_still_work(self):
        from src.answer_v2_text import day_words as old_day_words
        from src.query_trend import MONTH_NAMES, joined, month_runs
        self.assertIs(old_day_words, day_words)
        self.assertEqual(MONTH_NAMES[2], 'Mart')
        self.assertEqual(joined(month_runs(['2026-01', '2026-02', '2026-06'])), 'Ocak – Şubat 2026 ve Haziran 2026')


class NoIsoDayInAnswersTests(unittest.TestCase):
    """Günlük tablolar ve dönem cümleleri ekrana yıl-ay-gün sızdırmamalı."""

    def test_daily_sales_answer_has_no_iso_day(self):
        from src.period_sales import daily_sales_answer
        answer = daily_sales_answer({
            'period': {'start': '2026-11-01', 'end': '2026-11-28'},
            'daily_sales': [{'date': '2026-11-01', 'currency': 'TRY', 'amount': 1200.0},
                            {'date': '2026-11-28', 'currency': 'TRY', 'amount': 800.0}]})
        self.assertNotRegex(answer['text'], ISO_DAY)
        self.assertIn('01.11.2026', answer['text'])
        self.assertTrue(answer['text'].startswith('1 Kasım 2026 – 28 Kasım 2026 için'))

    def test_daily_quantity_table_has_no_iso_day(self):
        from src.period_quantity import quantity_breakdown_answer
        rows = [{'date': '2026-11-01', 'gross_quantity': 7}, {'date': '2026-11-29', 'gross_quantity': 3}]
        answer = quantity_breakdown_answer({
            'period': {'start': '2026-11-01', 'end': '2026-11-29'}, 'net_quantity': None, 'status': 'ok',
            'sales_units_by_day': rows}, by_product=False)
        self.assertNotRegex(answer['text'], ISO_DAY)
        self.assertIn('29.11.2026', answer['text'])

    def test_period_sales_cli_answer_has_no_iso_day(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'sales.csv'
            path.write_text('date,product,sales\n2026-11-01,A,1200\n2026-11-28,B,800\n', encoding='utf-8')
            from src.period_sales import period_sales_answer
            from src.importing import ImportConfig
            config = ImportConfig(mapping={'sales': 'sales', 'date': 'date', 'product': 'product'}, mapping_reviewed=True)
            with redirect_stdout(io.StringIO()):
                answer = period_sales_answer(path, config, {'start': '2026-11-01', 'end': '2026-11-28'})
        self.assertNotRegex(answer['text'], ISO_DAY)
        self.assertIn('1 Kasım 2026 – 28 Kasım 2026 döneminde dosyadaki toplam satışın 2.000', answer['text'])
        self.assertIn('En yüksek günlük tutar 1 Kasım 2026 tarihinde', answer['text'])


if __name__ == '__main__':
    unittest.main()
