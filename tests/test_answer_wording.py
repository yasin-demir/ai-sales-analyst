"""Cevap metnindeki yanlış/yanıltıcı cümleler (eval 2026-12-11 elle okuma bulguları).

1. Tek gün veya tek ürüne süzülünce "dosyadaki satışın tamamı" yazılıyordu (dosyanın tamamı değil).
2. İade kuralı varken her toplamın altına "kural uygulanmadı" yazılıyordu; eksi satırlı dosyalarda iadeler
   zaten düşülmüştü. Not artık dosyaya bakar.
3. Gruplu karşılaştırmada 8 gün ile 30 gün uyarısız kıyaslanıyordu.

Rakamlar aşağıdaki satırlardan elle hesaplandı. Kasım: Lamba 3 satış, 1 iade (eksi satır) → net 2.
"""
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from src.importing import FilteredImportConfig, ImportConfig
from src.period_quantity import period_quantity_answer
from src.period_sales import period_sales_answer
from src.query_breakdown import grouped_compare_answer
from src.query_rank import ranked_answer
from src.query_ratios import ratio_answer
from src.query_trend import trend_answer

NOVEMBER = {'start': '2026-11-01', 'end': '2026-11-30', 'rule': 'complete_month'}
OCTOBER = {'start': '2026-10-01', 'end': '2026-10-31', 'rule': 'complete_month'}
DECEMBER_TO_DATE = {'start': '2026-12-01', 'end': '2026-12-08', 'rule': 'month'}
ROWS = [
    # date, order, product, category, region, quantity, sales, profit, status
    ('2026-10-05', 'S1', 'Lamba', 'Ev', 'Ankara', 2, 1000, 200, 'Teslim'),
    ('2026-10-20', 'S2', 'Kalem', 'Kırtasiye', 'İzmir', 9, 900, 90, 'Teslim'),
    ('2026-11-02', 'S3', 'Lamba', 'Ev', 'İstanbul', 3, 1500, 300, 'Teslim'),
    ('2026-11-03', 'S4', 'Kalem', 'Kırtasiye', 'İstanbul', 4, 400, 40, 'Teslim'),
    ('2026-11-10', 'S3', 'Lamba', 'Ev', 'İstanbul', -1, -500, -100, 'İade'),
    ('2026-12-03', 'S6', 'Lamba', 'Ev', 'Ankara', 1, 500, 100, 'Teslim'),
]
NEGATIVE_RULE = {'method': 'negative_quantity'}
STATUS_RULE = {'method': 'status', 'column': 'status', 'values': ['İade']}
OLD_NOTE = 'ayrıca uygulanmadı'


class _File(unittest.TestCase):
    rows = ROWS

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'sales.csv'
        header = 'date,order,product,category,region,quantity,sales,profit,status'
        self.path.write_text(header + '\n' + '\n'.join(','.join(map(str, row)) for row in self.rows) + '\n',
                             encoding='utf-8')
        self.config = ImportConfig(mapping={
            'date': 'date', 'order_id': 'order', 'product': 'product', 'category': 'category', 'region': 'region',
            'quantity': 'quantity', 'sales': 'sales', 'profit': 'profit'}, mapping_reviewed=True, currency='TRY',
            allow_returns=True)


class WholeFileClaimTests(_File):
    def test_single_day_sales_does_not_claim_the_whole_file(self):
        answer = period_sales_answer(self.path, self.config, {'start': '2026-11-02', 'end': '2026-11-02'})
        self.assertEqual(answer['status'], 'ok')
        self.assertNotIn('tamamı', answer['text'])

    def test_one_sales_day_in_a_longer_period_speaks_of_the_period(self):
        answer = period_sales_answer(self.path, self.config, {'start': '2026-12-01', 'end': '2026-12-08'})
        self.assertIn('Bu dönemdeki satışın tamamı 3 Aralık 2026 tarihinde yapıldı.', answer['text'])
        self.assertNotIn('Dosyadaki satış', answer['text'])

    def test_product_filter_does_not_say_all_units_belong_to_the_product(self):
        config = FilteredImportConfig(**asdict(self.config), row_filters={'product': ['Lamba']})
        november = {'start': NOVEMBER['start'], 'end': NOVEMBER['end']}
        answer = period_quantity_answer(self.path, config, november, returns_rule=NEGATIVE_RULE)
        self.assertEqual(answer['status'], 'ok')
        self.assertNotIn('tamamı', answer['text'])


class ReturnsNoteTests(_File):
    def test_negative_return_rows_are_reported_as_netted(self):
        answer = ranked_answer(self.path, self.config, NOVEMBER, 'units', 'product', returns_rule=NEGATIVE_RULE)
        rows = {row['label']: row['value'] for row in answer['rankings'][0]['rows']}
        self.assertEqual(rows['Lamba'], 2)  # 3 satış - 1 iade
        self.assertIn('Bu dönemdeki 1 iade kaydı dosyada eksi değerli; toplamdan düşüldü, rakamlar net.',
                      answer['text'])
        self.assertNotIn(OLD_NOTE, answer['text'])

    def test_no_note_when_the_period_has_no_returns(self):
        answer = ranked_answer(self.path, self.config, OCTOBER, 'sales', 'product', returns_rule=NEGATIVE_RULE)
        self.assertNotIn('iade', answer['text'].lower())

    def test_no_note_without_a_rule(self):
        answer = ranked_answer(self.path, self.config, NOVEMBER, 'sales', 'product')
        self.assertNotIn('iade', answer['text'].lower())

    def test_orders_say_returns_were_not_removed_from_the_count(self):
        answer = ranked_answer(self.path, self.config, NOVEMBER, 'orders', 'region', returns_rule=NEGATIVE_RULE)
        self.assertIn('1 iade kaydı var; sipariş sayısından ayrıca düşülmedi', answer['text'])

    def test_trend_and_margin_use_the_same_check(self):
        trend = trend_answer(self.path, self.config, NOVEMBER, 'sales', returns_rule=NEGATIVE_RULE)
        self.assertIn('rakamlar net', trend['text'])
        margin = ratio_answer(self.path, self.config, NOVEMBER, 'margin', returns_rule=NEGATIVE_RULE)
        self.assertIn('rakamlar net', margin['text'])
        self.assertNotIn(OLD_NOTE, trend['text'] + margin['text'])


class LossMakingReturnTests(_File):
    # Zararla satılan ürünün iadesi: adet ve satış eksi, kâr artı (zarar geri alınır). Satır yine de eksi
    # yönlü; toplamdan düşülmüştür. Eskiden kârın işaretine bakıp "artı değerli" diyordu (eval #21, #72).
    rows = [row if row[8] != 'İade' else (*row[:5], -1, -600, 40, 'İade') for row in ROWS]

    def test_profit_ranking_calls_the_return_netted(self):
        answer = ranked_answer(self.path, self.config, NOVEMBER, 'profit', 'product', returns_rule=NEGATIVE_RULE)
        self.assertIn('1 iade kaydı dosyada eksi değerli; toplamdan düşüldü, rakamlar net.', answer['text'])
        self.assertNotIn('artı değerli', answer['text'])

    def test_margin_calls_the_return_netted(self):
        margin = ratio_answer(self.path, self.config, NOVEMBER, 'margin', returns_rule=NEGATIVE_RULE)
        self.assertIn('rakamlar net', margin['text'])
        self.assertNotIn('artı değerli', margin['text'])


class PositiveReturnRowsTests(_File):
    # Durum sütunuyla işaretli iade satırı artı değerli: toplam iadeyi satış gibi sayar.
    rows = [row if row[8] != 'İade' else (*row[:5], 1, 500, 100, 'İade') for row in ROWS]

    def test_positive_return_rows_are_reported_as_not_netted(self):
        answer = ranked_answer(self.path, self.config, NOVEMBER, 'sales', 'product', returns_rule=STATUS_RULE)
        self.assertIn('1 iade kaydı dosyada artı değerli olduğu için satış gibi toplandı', answer['text'])


class UnequalDaysTests(_File):
    def test_month_to_date_against_full_month_is_flagged(self):
        answer = grouped_compare_answer(self.path, self.config, DECEMBER_TO_DATE, NOVEMBER, 'sales', 'product')
        self.assertEqual(answer['unequal_days'], [8, 30])
        self.assertIn('⚠ Dikkat: Dönemlerin gün sayısı farklı (8 gün / 30 gün)', answer['text'])
        # Uyarı tablodan önce gelir.
        self.assertLess(answer['text'].index('⚠ Dikkat'), answer['text'].index('Sıra'))

    def test_two_complete_months_are_not_flagged(self):
        answer = grouped_compare_answer(self.path, self.config, NOVEMBER, OCTOBER, 'sales', 'product')
        self.assertNotIn('unequal_days', answer)
        self.assertNotIn('gün sayısı farklı', answer['text'])

    def test_ratios_are_not_flagged(self):
        answer = grouped_compare_answer(self.path, self.config, DECEMBER_TO_DATE, NOVEMBER, 'margin', 'product')
        self.assertNotIn('gün sayısı farklı', answer['text'])

    def test_returns_note_names_each_period(self):
        answer = grouped_compare_answer(self.path, self.config, NOVEMBER, OCTOBER, 'units', 'product',
                                        returns_rule=NEGATIVE_RULE)
        self.assertIn('Kasım 2026 dönemindeki 1 iade kaydı', answer['text'])
        self.assertNotIn('Bu dönemdeki', answer['text'])


class EvalWordingCheckTests(unittest.TestCase):
    """eval/wording.py eski cümleleri yakalar, yenilerine takılmaz."""

    def test_flags_the_old_sentences(self):
        from eval.wording import wording_problems
        for old in ('Yorum: Dosyadaki satış tutarının tamamı 2026-11-18 tarihine ait.',
                    'Dosyadaki tüm satış tutarı bu tarihe aittir.',
                    'İade/iptal kuralı bu sıralamada ayrıca uygulanmadı; dosyadaki tutarlar olduğu gibi toplandı.',
                    'Sıralamada iade veya iptal düzeltmesi yapılmamıştır.'):
            self.assertTrue(wording_problems(old), old)

    def test_new_sentences_pass(self):
        from eval.wording import wording_problems
        for new in ('Bu dönemdeki 1 iade kaydı dosyada eksi değerli; toplamdan düşüldü, rakamlar net.',
                    'Dosyadaki tüm dönem (2026-06-01 – 2026-12-08; soruda dönem belirtilmediği için)',
                    'Yorum: Bu dönemdeki satışın tamamı 2026-12-03 tarihinde yapıldı.'):
            self.assertEqual(wording_problems(new), [], new)

    def test_unequal_periods_need_a_warning_and_the_summary_keeps_it(self):
        from eval.wording import wording_problems
        item = {'metric': 'sales', 'period': DECEMBER_TO_DATE, 'compare_to': NOVEMBER}
        self.assertIn('uyarısız', wording_problems('Tablo', None, [item])[0])
        # Kıyas yapılmayan sonuçta (v2 insufficient_data) gün sayısı uyarısı beklenmez.
        skipped = {'results': [{'state': 'insufficient_data'}]}
        self.assertEqual(wording_problems('Tablo', None, [item], skipped), [])
        warned = 'Özet\n\nAyrıntılar:\n⚠ Dikkat: Dönemlerin gün sayısı farklı (8 gün / 30 gün)'
        self.assertEqual(wording_problems(warned, None, [item]), [])
        skipped = wording_problems(warned, {'status': 'ok', 'text': 'Bütün ürünler düştü.'}, [item])
        self.assertIn('özet', skipped[0])
        months = {'metric': 'sales', 'period': NOVEMBER, 'compare_to': OCTOBER}
        self.assertEqual(wording_problems('Tablo', None, [months]), [])
        # Yuvalı cevap kıyası Kasım'ın aynı günleriyle yaptığını söyler: uyarı gerekmez.
        aligned = "Kasım'ın aynı günlerine (1–8 Kasım) göre satışınız 3.580 TL (%18) düştü."
        self.assertEqual(wording_problems(aligned, None, [item]), [])
        # 17 Aralık kalıbı aynı hizalamayı "ilk 8 günde" diye söyler.
        new = 'Bu ay geçen aydan geridesiniz: ilk 8 günde 5.790 TL az sattınız.'
        self.assertEqual(wording_problems(new, None, [item]), [])


if __name__ == '__main__':
    unittest.main()
