"""Şablon (src/answer_writer.py): yuvalardan metin ve düğme yazıları; yuvalı cevabın sohbete bağlanması.

Altın vakalarda metin ve düğmeler ALTIN_CEVAPLAR.md ile birebir aynı olmalı. Ekler (Kasım'da, Ekim'e, Kasım'ı) ünlü
uyumu ve sert ünsüz kuralından gelir.
"""
import copy
from datetime import date
from pathlib import Path
import tempfile
import unittest

import pandas as pd

import pandas as pd

from eval import data
from eval.answer_rules import slot_text_problems
from eval.golden import CALLS, LIST_LINE, _month, _transport, golden_cases, problems
from eval.golden_slots import EXPECTED, expected_selection
from src.answer_writer import period_name, suffix, write
from src.contracts_v2 import Selection
from src.importing import ImportConfig
from src.sales_tools import answer_with_tools

TODAY = data.TODAY
FILE = {'start': '2026-06-01', 'end': '2026-12-08'}
OCT = {'start': '2026-10-01', 'end': '2026-10-31'}
NOV = {'start': '2026-11-01', 'end': '2026-11-30'}


def _item(call):
    """Şablonun okuduğu sonuç alanları: istek (sıralama yönü) ve kıyasın iki dönemi (çözülmüş)."""
    item = {'request': call}
    if 'compare_to' in call:  # #84: aralıklar zaten tarih
        span = lambda p: {'start': f"2026-{p['start']['month']:02d}-{p['start']['day']:02d}",  # noqa: E731
                          'end': f"2026-{p['end']['month']:02d}-{p['end']['day']:02d}"}
        item.update(period=span(call['period']), compare_to=span(call['compare_to']))
    return item


class TrendReturnsTests(unittest.TestCase):
    """İadeler son ayın yönünü değiştiriyorsa "toparlandınız" denmez; iki fark birlikte söylenir (27 Aralık)."""

    def line(self, metric, october, november):
        """october/november: (satılan, iade edilen). Eylül 184 adet, 83.550 TL."""
        selection = copy.deepcopy(EXPECTED[31])
        figures = [dict(figure, metric=metric) for figure in selection['answer']]
        rows = selection['table']['rows']
        for i, row in enumerate(rows):
            figures[i]['value'] = row[metric]
        for i, (sold, back) in ((-2, october), (-1, november)):
            rows[i].update({metric: sold, f'returned_{metric}': back})
            figures[i]['value'] = sold
        known = [f for f in figures if f['value'] is not None]
        value, (before, last) = (lambda f: f['value']), [f['value'] for f in known[-2:]]
        selection['comparison'] = {
            'type': 'extremes', 'highest': max(known, key=value)['label'], 'lowest': min(known, key=value)['label'],
            'last_direction': 'up' if last > before else 'down' if last < before else 'flat'}
        selection.update(answer=figures, chart={'type': 'line', 'figures': figures})
        return write(Selection.model_validate(selection), {}, TODAY)['text'].split('\n')[1]

    def test_more_sold_but_less_left(self):
        self.assertEqual(self.line('sales', (30000, 5000), (35000, 13000)),
                         "Kasım'da Ekim'den 5.000 TL fazla sattınız, ama iadeler düşülünce 3.000 TL geridesiniz.")
        self.assertEqual(self.line('units', (30, 5), (40, 20)),
                         "Kasım'da Ekim'den 10 ürün fazla sattınız, ama iadeler düşülünce 5 ürün geridesiniz.")

    def test_less_sold_but_more_left(self):
        self.assertEqual(self.line('sales', (35000, 13000), (30000, 5000)),
                         "Kasım'da Ekim'den 5.000 TL az sattınız, ama iadeler düşülünce 3.000 TL öndesiniz.")

    def test_one_side_hardly_changes(self):
        self.assertEqual(self.line('sales', (30000, 5000), (35000, 10000)),
                         "Kasım'da Ekim'den 5.000 TL fazla sattınız, ama iadeler düşülünce iki ay hemen hemen aynı.")
        self.assertEqual(self.line('sales', (30000, 0), (30000, 9000)),
                         "Kasım'da Ekim'le hemen hemen aynı sattınız, ama iadeler düşülünce 9.000 TL geridesiniz.")

    def test_same_direction_keeps_the_short_sentence(self):
        self.assertEqual(self.line('sales', (30000, 5000), (40000, 6000)),
                         "Ekim'de bir düşüş vardı, Kasım'da 10.000 TL artışla toparlandınız.")


class SuffixTests(unittest.TestCase):
    def test_locative_dative_and_accusative(self):
        cases = [("Kasım", 'loc', "Kasım'da"), ("Ağustos", 'loc', "Ağustos'ta"), ("Ekim", 'loc', "Ekim'de"),
                 ("Mart", 'loc', "Mart'ta"), ("Ekim", 'dat', "Ekim'e"), ("Kasım", 'dat', "Kasım'a"),
                 ("Kasım", 'acc', "Kasım'ı"), ("Eylül–Ekim", 'acc', "Eylül–Ekim'i"), ("Temmuz", 'acc', "Temmuz'u"),
                 ("1 Haziran 2026", 'loc', "1 Haziran 2026'da"), ("8 Aralık 2025", 'loc', "8 Aralık 2025'te"),
                 ("2020", 'loc', "2020'de"), ("2030", 'dat', "2030'a"), ("Vazo", 'dat', "Vazo'ya"),
                 ("Kırlent", 'acc', "Kırlent'i"), ("Kasım", 'gen', "Kasım'ın"), ("Ekim", 'gen', "Ekim'in"),
                 ("Eylül", 'gen', "Eylül'ün"), ("Ağustos", 'gen', "Ağustos'un"), ("Vazo", 'gen', "Vazo'nun"),
                 ("Ekim", 'abl', "Ekim'den"), ("Ağustos", 'abl', "Ağustos'tan"), ("1–8 Kasım", 'abl', "1–8 Kasım'dan"),
                 ("Ekim", 'ins', "Ekim'le"), ("Kasım", 'ins', "Kasım'la"), ("Haziran", 'ins', "Haziran'la")]
        for word, case, expected in cases:
            with self.subTest(word=word, case=case):
                self.assertEqual(suffix(word, case), expected)

    def test_period_names(self):
        cases = [({'start': '2026-11-01', 'end': '2026-11-30'}, 'Kasım'),
                 ({'start': '2025-11-01', 'end': '2025-11-30'}, 'Kasım 2025'),
                 ({'start': '2026-09-01', 'end': '2026-11-30'}, 'Eylül–Kasım'),
                 ({'start': '2025-11-01', 'end': '2026-01-31'}, 'Kasım 2025–Ocak'),
                 ({'start': '2026-12-07', 'end': '2026-12-07'}, '7 Aralık'),
                 ({'start': '2026-11-03', 'end': '2026-11-20'}, '3–20 Kasım'),
                 ({'start': '2025-11-03', 'end': '2025-11-20'}, '3–20 Kasım 2025'),
                 ({'start': '2026-10-20', 'end': '2026-11-05'}, '20 Ekim 2026 – 5 Kasım 2026')]
        for span, expected in cases:
            with self.subTest(span=span):
                self.assertEqual(period_name(span, TODAY), expected)


class GoldenTemplateTests(unittest.TestCase):
    def test_golden_slots_write_the_golden_text_and_buttons(self):
        for case in golden_cases():
            with self.subTest(case=case['id']):
                written = write(expected_selection(case['id']), _item(CALLS[case['id']][0]), TODAY)
                self.assertEqual(written['text'], case['answer'])
                self.assertEqual(written['buttons'], case['buttons'])

    def test_hidden_notes_are_written_for_details(self):
        written = write(expected_selection(20), _item(CALLS[20][0]), TODAY)
        self.assertEqual(written['hidden'], ["Çaydanlık 4. sırada ama Kasım'da size 720 TL zarar ettirdi.",
                                             "Duvar Saati Kasım'da size 300 TL zarar ettirdi."])


class OtherShapeTests(unittest.TestCase):
    def selection(self, **fields):
        base = {'file': FILE, 'buttons': [{'action': 'upload_file'}]}
        return Selection.model_validate({**base, **fields})

    def test_comparison_states_amount_percent_and_both_values(self):
        sel = self.selection(
            kind='comparison', state='ok', period={'start': '2026-11-01', 'end': '2026-11-30'},
            answer=[{'metric': 'sales', 'value': 80070}],
            comparison={'type': 'change', 'metric': 'sales', 'before': 61030, 'after': 80070,
                        'before_period': {'start': '2026-10-01', 'end': '2026-10-31'},
                        'after_period': {'start': '2026-11-01', 'end': '2026-11-30'}},
            note={'type': 'change_cause', 'label': 'Nevresim Takımı', 'value': 15600},
            chart={'type': 'pair', 'figures': [{'metric': 'sales', 'value': 61030, 'label': 'a'},
                                               {'metric': 'sales', 'value': 80070, 'label': 'b'}]},
            buttons=[{'action': 'show_changed_products'}])
        written = write(sel, {'request': {}}, TODAY)
        self.assertEqual(written['text'], "Kasım'da Ekim'den öndesiniz: 19.040 TL fazla sattınız.\n"
                                          "Kasım'da 80.070 TL sattınız.\n"
                                          "Ekim'de 61.030 TL satmıştınız.\n"
                                          "Satışı en çok artan ürün Nevresim Takımı: 15.600 TL fazla.")
        self.assertEqual(written['buttons'], ['Hangi ürünler değişti'])

    def test_aligned_order_comparison_names_the_asked_period_and_counts_plainly(self):
        sel = self.selection(
            kind='comparison', state='ok', period={'start': '2026-12-01', 'end': '2026-12-08'},
            answer=[{'metric': 'orders', 'value': 24}],
            comparison={'type': 'change', 'metric': 'orders', 'before': 31, 'after': 24,
                        'before_period': {'start': '2026-11-01', 'end': '2026-11-08'},
                        'after_period': {'start': '2026-12-01', 'end': '2026-12-08'},
                        'asked_period': {'start': '2026-11-01', 'end': '2026-11-30'}},
            chart={'type': 'pair', 'figures': [{'metric': 'orders', 'value': 31, 'label': 'a'},
                                               {'metric': 'orders', 'value': 24, 'label': 'b'}]},
            buttons=[{'action': 'show_changed_products'}])
        self.assertEqual(write(sel, {'request': {}}, TODAY)['text'],
                         "Bu ay geçen aydan geridesiniz: ilk 8 günde 7 sipariş az aldınız.\n"
                         "1–8 Aralık'ta 24 sipariş aldınız.\n"
                         "1–8 Kasım'da 31 sipariş almıştınız.")

    def test_comparison_with_product_table_names_units_of_the_cause(self):
        sel = self.selection(
            kind='comparison', state='ok', period={'start': '2026-12-01', 'end': '2026-12-08'},
            answer=[{'metric': 'sales', 'value': 16930}],
            comparison={'type': 'change', 'metric': 'sales', 'before': 22720, 'after': 16930,
                        'before_period': {'start': '2026-11-01', 'end': '2026-11-08'},
                        'after_period': {'start': '2026-12-01', 'end': '2026-12-08'}, 'asked_period': NOV},
            note={'type': 'change_cause', 'label': 'Çaydanlık', 'value': -4200},
            chart={'type': 'pair', 'figures': [{'metric': 'sales', 'value': 22720, 'label': 'a'},
                                               {'metric': 'sales', 'value': 16930, 'label': 'b'}]},
            table={'type': 'product_changes',
                   'rows': [{'label': 'Çaydanlık', 'before_units': 12, 'before_sales': 7200, 'after_units': 5,
                             'after_sales': 3000}],
                   'total': {'label': 'Toplam', 'before_units': 60, 'before_sales': 22720, 'after_units': 48,
                             'after_sales': 16930}},
            buttons=[{'action': 'show_changed_products'}])
        self.assertEqual(write(sel, {'request': {}}, TODAY)['text'].splitlines(), [
            'Bu ay geçen aydan geridesiniz: ilk 8 günde 5.790 TL az sattınız.',
            "1–8 Aralık'ta 48 ürün sattınız: 16.930 TL.",
            "1–8 Kasım'da 60 ürün satmıştınız: 22.720 TL.",
            'Satışı en çok düşen ürün Çaydanlık: 12 yerine 5 tane sattınız, 4.200 TL az.',
            'Çaydanlık · 12 adet, 7.200 TL → 5 adet, 3.000 TL · −4.200 TL'])

    def test_period_after_the_file_and_month_without_records(self):
        after = self.selection(kind='total', state='outside_file', period={'start': '2027-01-01', 'end': '2027-01-31'},
                               answer=[])
        self.assertEqual(write(after, {'request': {}}, TODAY)['text'].splitlines()[0],
                         "Ocak 2027 için kaydınız yok: dosyanız 8 Aralık 2026'da bitiyor.")
        empty = self.selection(kind='total', state='no_records', period={'start': '2026-08-01', 'end': '2026-08-31'},
                               answer=[])
        self.assertEqual(write(empty, {'request': {}}, TODAY)['text'],
                         'Ağustos için dosyada kayıt yok.\nDosyanız 1 Haziran 2026 – 8 Aralık 2026 arasını kapsıyor; '
                         'o dönemde satış yaptıysanız verisini yükleyin.')

    def test_other_days_and_profit_losses(self):
        sel = self.selection(kind='total', state='ok', period={'start': '2026-12-05', 'end': '2026-12-05'},
                             answer=[{'metric': 'profit', 'value': -150}])
        self.assertEqual(write(sel, {'request': {}}, TODAY)['text'], '5 Aralık Cumartesi günü 150 TL zarar ettiniz.')

    def test_one_day_lines_verdict_returns_and_table(self):
        day = {'start': '2026-11-18', 'end': '2026-11-18'}
        rows = [{'label': f'Ürün {i}', 'units': 1, 'sales': 100 * (8 - i)} for i in range(1, 6)]
        rows.append({'label': 'Diğer', 'units': 3, 'sales': 300, 'returned_units': 2, 'products': 3})
        sel = self.selection(kind='total', state='ok', period=day,
                             answer=[{'metric': 'sales', 'value': 2800}, {'metric': 'orders', 'value': 6}],
                             comparison={'type': 'typical_range', 'metric': 'sales', 'low': 1300, 'high': 3300,
                                         'basis': {'start': '2026-10-21', 'end': '2026-11-17'}},
                             table={'type': 'products', 'rows': rows},
                             returned={'units': 2, 'sales': 200})
        self.assertEqual(write(sel, {'request': {}}, TODAY)['text'].splitlines(), [
            '18 Kasım Çarşamba 6 siparişte 8 ürün sattınız: 2.800 TL.',
            'Normal bir gün; genelde günde 1.300–3.300 TL satıyorsunuz.',
            '2 ürün iade edildi; iadeler düşülünce satışınız 2.600 TL.',
            'Ürün 1 · 1 adet · 700 TL', 'Ürün 2 · 1 adet · 600 TL', 'Ürün 3 · 1 adet · 500 TL',
            'Ürün 4 · 1 adet · 400 TL', 'Ürün 5 · 1 adet · 300 TL', "Diğer 3 ürün · 3 adet, 2'si iade · 300 TL",
            'Satış · 8 adet · 2.800 TL', 'İade · 2 adet · −200 TL', 'Kalan · 6 adet · 2.600 TL'])

    def test_month_total_lines(self):
        sel = self.selection(kind='total', state='ok', period=NOV, answer=[{'metric': 'sales', 'value': 84570}],
                             comparison={'type': 'change', 'metric': 'sales', 'before': 65890, 'after': 84570,
                                         'before_period': OCT, 'after_period': NOV},
                             note={'type': 'change_cause', 'label': 'Nevresim Takımı', 'value': 15600,
                                   'before': 3900, 'after': 19500},
                             hidden_notes=[{'type': 'loss', 'label': 'Çaydanlık', 'value': -720}],
                             table={'type': 'products', 'rows': [{'label': 'Nevresim Takımı', 'units': 15,
                                                                  'sales': 19500},
                                                                 {'label': 'Diğer', 'units': 173, 'sales': 65070,
                                                                  'returned_units': 11, 'products': 9}]},
                             returned={'units': 11, 'sales': 4500}, standing='best')
        written = write(sel, {'request': {}}, TODAY)
        self.assertEqual(written['text'].splitlines()[:3], [
            "Kasım'da 188 ürün sattınız: 84.570 TL; dosyanızdaki en iyi ay.",
            "Ekim'den 18.680 TL fazla; satışı en çok artan ürün Nevresim Takımı: "
            "Ekim'de 3.900 TL, Kasım'da 19.500 TL.",
            '11 ürün iade edildi; iadeler düşülünce satışınız 80.070 TL.'])
        self.assertEqual(written['hidden'], ["Çaydanlık Kasım'da size 720 TL zarar ettirdi."])

    def test_small_change_is_almost_the_same_and_counts_change_in_their_unit(self):
        same = self.selection(kind='count', state='ok', period=NOV, answer=[{'metric': 'orders', 'value': 100}],
                              comparison={'type': 'change', 'metric': 'orders', 'before': 95, 'after': 100,
                                          'before_period': OCT, 'after_period': NOV})
        self.assertEqual(write(same, {'request': {}}, TODAY)['text'].splitlines()[1], "Ekim'le hemen hemen aynı.")
        down = same.model_copy(update={'comparison': same.comparison.model_copy(update={'before': 130})})
        self.assertEqual(write(down, {'request': {}}, TODAY)['text'].splitlines()[1], "Ekim'den 30 sipariş az.")

    def test_profit_lines_name_every_loss_per_unit_and_keep_the_source_in_details(self):
        sel = self.selection(kind='total', state='ok', period=NOV, answer=[{'metric': 'profit', 'value': 11855}],
                             comparison={'type': 'change', 'metric': 'profit', 'before': 8215, 'after': 11855,
                                         'before_period': OCT, 'after_period': NOV},
                             note={'type': 'loss', 'label': 'Çaydanlık', 'value': -720},
                             hidden_notes=[{'type': 'loss', 'label': 'Duvar Saati', 'value': -300}],
                             table={'type': 'profits', 'rows': [
                                 {'label': 'Çaydanlık', 'units': 18, 'profit': -720},
                                 {'label': 'Duvar Saati', 'units': 12, 'profit': -300},
                                 {'label': 'Diğer', 'units': 147, 'profit': 12875, 'products': 8}]},
                             buttons=[{'action': 'show_products'}])
        written = write(sel, {'request': {}}, TODAY)
        self.assertEqual(written['text'].splitlines(), [
            "Kasım'da 11.855 TL kâr ettiniz; Ekim'de 8.215 TL kâr etmiştiniz.",
            'İki ürün zarar ettiriyor: Çaydanlık her satışta 40 TL, Duvar Saati 25 TL.',
            'Çaydanlık · 18 adet · −720 TL', 'Duvar Saati · 12 adet · −300 TL',
            'Diğer 8 ürün · 147 adet · 12.875 TL', 'Toplam · 177 adet · 11.855 TL'])
        self.assertEqual(written['hidden'], ['Bu rakam dosyanızdaki kâr sütunundan; kira, maaş gibi giderler buna '
                                             'dahil olmayabilir.'])

    def test_return_rate_lines(self):
        sel = self.selection(kind='ratio', state='ok', period=NOV,
                             answer=[{'metric': 'return_rate', 'value': 5.9}, {'metric': 'units', 'value': 188}],
                             comparison={'type': 'change', 'metric': 'return_rate', 'before': 4.3, 'after': 5.9,
                                         'before_period': OCT, 'after_period': NOV},
                             returned={'units': 11, 'sales': 4500},
                             table={'type': 'returns', 'rows': [
                                 {'label': 'Döküm Tava', 'sold_units': 13, 'returned_units': 2, 'returned_sales': 1900},
                                 {'label': 'Diğer', 'sold_units': 46, 'returned_units': 9, 'returned_sales': 2600,
                                  'products': 6}]},
                             buttons=[{'action': 'show_products'}])
        self.assertEqual(write(sel, {'request': {}}, TODAY)['text'].splitlines(), [
            "Kasım'da sattığınız 188 üründen 11'i geri geldi: yaklaşık her 17 üründen biri.",
            "Oran %5,9; Ekim'de %4,3 idi, arttı.",
            "En çok iade tutarı Döküm Tava: 13 taneden 2'si, 1.900 TL.",
            'Döküm Tava · 13 satılan · 2 iade · 1.900 TL', 'Diğer 6 ürün · 46 satılan · 9 iade · 2.600 TL'])
        none = sel.model_copy(update={'returned': None, 'table': None, 'comparison': None})
        self.assertEqual(write(none, {'request': {}}, TODAY)['text'],
                         "Kasım'da sattığınız 188 üründen hiçbiri geri gelmedi.")

    def test_one_in_every_is_said_only_when_close_to_the_real_rate(self):
        from src.answer_writer import _one_in_every
        self.assertEqual([_one_in_every(*pair) for pair in ((24, 8), (848, 184), (188, 11), (4, 2))], [3, 5, 17, 2])
        self.assertEqual([_one_in_every(*pair) for pair in ((5, 3), (5, 2), (7, 2), (3, 3), (13, 1))], [None] * 5)

    def test_possessive_suffix_on_numbers(self):
        from src.answer_writer import possessive
        self.assertEqual([possessive(n) for n in (1, 2, 3, 6, 9, 10, 40)],
                         ["1'i", "2'si", "3'ü", "6'sı", "9'u", "10'u", "40'ı"])


class SlotAnswerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.path = data.write_dataset(Path(cls.folder.name) / 'eval_data.csv')
        cls.config = ImportConfig(mapping=dict(data.COLUMNS), mapping_reviewed=True, currency='TRY',
                                  allow_returns=True)

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def answer(self, call, **options):
        return answer_with_tools('q', self.path, self.config, data.TODAY, transport=_transport([call]),
                                 returns_rule=data.RETURN_RULE, **options)

    def test_present_gives_slot_text_buttons_chart_and_details_with_hidden_notes(self):
        result = self.answer(CALLS[20][0], present=True)
        case = next(c for c in golden_cases() if c['id'] == 20)
        self.assertEqual((result['text'], result['buttons']), (case['answer'], case['buttons']))
        self.assertEqual(result['chart']['type'], 'hbar')
        self.assertEqual(result['selection'], expected_selection(20).model_dump(mode='json'))
        # Ayrıntı üç parça (18 Aralık): tam liste, notlar (seçilmeyen notlar burada), hesap.
        self.assertTrue(result['details'].startswith('Sıranın devamı:\n- 6. '))  # kartta ilk 5 var
        self.assertIn("Notlar:\n- Çaydanlık 4. sırada ama Kasım'da size 720 TL zarar", result['details'])
        self.assertTrue(result['details'].endswith('Hesap:\nSıralama iadeler düşülmeden yapıldı.'))
        self.assertEqual(result['next_analysis'], 'answer_details')

    def test_model_does_not_write_slot_answers_even_with_summary_on(self):
        def send(payload):  # ilk istek araç seçimi; ikinci bir model isteği gelmemeli
            send.calls += 1
            return _transport([{'metric': 'sales', 'period': _month(1)}])(payload)
        send.calls = 0
        result = answer_with_tools('q', self.path, self.config, data.TODAY, transport=send,
                                   returns_rule=data.RETURN_RULE, present=True, summarize=True)
        self.assertEqual(send.calls, 1)
        self.assertEqual(result['text'].splitlines()[0], "Kasım'da 188 ürün sattınız: 84.570 TL; dosyanızdaki en iyi ay.")
        self.assertNotIn('summary', result)

    def test_grouped_answers_of_19_december(self):
        whole = {'type': 'unspecified'}
        cases = [
            ({'metric': 'avg_order_value', 'period': whole, 'group_by': 'region', 'order': 'desc', 'limit': 10},
             "1 Haziran 2026 – 8 Aralık 2026'da ortalama sipariş tutarı en yüksek şehriniz İstanbul: 901 TL; "
             "96 siparişte 86.460 TL."),
            ({'metric': 'profit', 'period': _month(1), 'group_by': 'category', 'order': 'desc', 'limit': 10,
              'only': 'negative'}, "Kasım'da zarar eden kategori yok; hepsi kâr getirdi."),
            ({'metric': 'profit', 'period': _month(0), 'group_by': 'region', 'order': 'desc', 'limit': 1},
             "1–8 Aralık'ta en çok kâr getiren şehir Ankara oldu: 16 üründe 990 TL kâr."),
            ({'metric': 'margin', 'period': _month(1), 'compare_to': _month(2), 'group_by': 'category',
              'order': 'desc', 'limit': 10, 'sort_by': 'change'},
             "Kasım'da kâr marjı Ekim'e göre 2 kategoride arttı, 2 kategoride düştü."),
            ({'metric': 'profit', 'period': _month(1), 'compare_to': _month(2)},
             "Kasım'da 11.855 TL kâr ettiniz; Ekim'de 8.215 TL idi, 3.640 TL arttı."),
            ({'metric': 'profit', 'period': _month(1), 'compare_to': _month(2), 'group_by': 'category'},
             "Kasım'da 11.855 TL kâr ettiniz; Ekim'de 8.215 TL idi, 3.640 TL arttı."),
            ({'metric': 'return_rate', 'period': _month(1), 'compare_to': _month(2)},
             "Kasım'da iade oranınız %5,9; Ekim'de %4,3 idi, 1,6 puan arttı."),
            ({'metric': 'return_rate', 'period': _month(0), 'compare_to': _month(1)},
             "Bu ay iade oranınız %4,2; geçen ayın aynı günlerinde %10 idi, 5,8 puan azaldı."),
            ({'metric': 'returns', 'period': _month(1), 'group_by': 'product', 'order': 'desc', 'limit': 1},
             "Kasım'da en çok iade gelen ürün Vazo: 22 taneden 3'ü geri geldi, 780 TL."),
            ({'metric': 'returns', 'period': _month(1), 'group_by': 'product', 'filters': {'region': ['İstanbul']}},
             "Kasım'da İstanbul'da en çok iade gelen ürün Duvar Saati: 3 taneden 1'i geri geldi, 380 TL."),
            ({'metric': 'returns', 'period': _month(1), 'filters': {'category': ['Dekorasyon']}},
             "Kasım'da Dekorasyon kategorisinde 5 ürün iade edildi: 1.310 TL."),
            ({'metric': 'return_rate', 'period': _month(1), 'filters': {'category': ['Mutfak']}},
             "Kasım'da Mutfak kategorisinde sattığınız 63 üründen 5'i geri geldi: yaklaşık her 13 üründen biri."),
            ({'metric': 'profit', 'period': {'type': 'unspecified'}, 'group_by': 'product',
              'filters': {'category': ['Mutfak']}},
             "1 Haziran 2026 – 8 Aralık 2026'da Mutfak kategorisinde en çok kâr getiren ürün Döküm Tava oldu: 57 tanede "
             "9.120 TL kâr."),
            ({'metric': 'margin', 'period': {'type': 'unspecified'}, 'group_by': 'month',
              'filters': {'category': ['Ev Tekstili']}},
             "Kâr marjınız Haziran–Kasım'da Ev Tekstili kategorisinde %18,5 ile %23,4 arasında; en yüksek Temmuz, en "
             "düşük Eylül."),
            ({'metric': 'profit', 'period': _month(0), 'compare_to': _month(1)},
             "1–8 Aralık'ta 2.860 TL kâr ettiniz; Kasım'ın aynı günlerinde 2.225 TL idi, 635 TL arttı."),
            ({'metric': 'profit', 'period': {'type': 'year_to_date'}, 'group_by': 'month'},
             "Haziran–Kasım'da aylık kârınız 8.215 TL ile 11.855 TL arasında; en yüksek Kasım, en düşük Ekim."),
            ({'metric': 'profit', 'period': {'type': 'last_n', 'n': 6, 'unit': 'month'}, 'group_by': 'month',
              'filters': {'product': ['Çaydanlık']}},
             "Haziran–Kasım'da Çaydanlık ürününde her ay zarar ettiniz: aylık 400 TL ile 720 TL arasında; en çok "
             "zarar Haziran."),
            ({'metric': 'margin', 'period': _month(1), 'compare_to': _month(2), 'group_by': 'category',
              'order': 'asc', 'limit': 10, 'only': 'negative'},
             "Kasım'da kâr marjı Ekim'e göre 2 kategoride düştü: Ev Tekstili ve Mutfak."),
            ({'metric': 'return_rate', 'period': _month(1), 'compare_to': _month(2), 'group_by': 'category',
              'order': 'desc', 'limit': 10, 'only': 'positive'},
             "Kasım'da iade oranı Ekim'e göre 2 kategoride arttı: Dekorasyon ve Mutfak."),
            ({'metric': 'margin', 'period': whole, 'group_by': 'month', 'breakdown': 'category', 'limit': 5},
             "Kasım'da kâr marjı en yüksek kategoriniz Aydınlatma: %19,1."),
        ]
        for call, first in cases:
            with self.subTest(call=call):
                self.assertEqual(self.answer(call, present=True)['text'].split('\n')[0], first)

    def test_filtered_ranking_names_the_filter(self):
        result = self.answer({'metric': 'sales', 'period': _month(1), 'group_by': 'product', 'order': 'desc',
                              'limit': 3, 'filters': {'region': ['İstanbul']}}, present=True)
        self.assertEqual(result['text'].split('\n')[0],
                         "Kasım'da İstanbul'da en çok para getiren ürün Nevresim Takımı oldu: 5 tane, 6.500 TL.")

    def test_order_ranking_by_city_gives_order_counts(self):
        result = self.answer({'metric': 'orders', 'period': _month(1), 'group_by': 'region'}, present=True)
        lines = result['text'].split('\n')
        self.assertEqual(lines[0], "Kasım'da en çok sipariş gelen şehir Bursa oldu: 27 sipariş, 46 ürün, 24.460 TL.")
        self.assertEqual(lines[1:3], ["Bu ürünlerin 2'si iade edildi; iadeler düşülünce satışı 24.080 TL.",
                                      "1. Bursa · 27 sipariş · 46 adet, 2'si iade · 24.460 TL · kalan 24.080 TL"])

    def test_returns_count_gives_amount_previous_month_and_the_list(self):
        result = self.answer({'metric': 'returns', 'period': _month(1)}, present=True)
        self.assertEqual(result['text'].split('\n')[:3],
                         ["Kasım'da 11 ürün iade edildi: 4.500 TL.", "Ekim'de 7 iade vardı; Kasım'da 4 fazla.",
                          "En çok iade tutarı Döküm Tava: 13 taneden 2'si, 1.900 TL."])
        self.assertEqual(result['selection']['table']['type'], 'returns')
        self.assertEqual(result['buttons'], ['Ay ay iade oranı'])

    def test_returns_comparison_gives_both_counts_and_amounts(self):
        call = {'metric': 'returns', 'period': _month(1), 'compare_to': _month(2)}
        result = self.answer(call, present=True)
        lines = result['text'].split('\n')
        self.assertEqual(lines[0], "Kasım'da iadeleriniz arttı: Ekim'de 7 ürün geri geldi, Kasım'da 11.")
        self.assertRegex(lines[1], r"^İade edilen ürünlerin tutarı Ekim'de [\d.]+ TL, Kasım'da 4\.500 TL\.$")
        self.assertEqual((result['selection']['kind'], result['selection']['table']['type']), ('comparison', 'returns'))
        first = lambda **change: self.answer({**call, **change}, present=True)['text'].split('\n')  # noqa: E731
        self.assertEqual(first(period=_month(0), compare_to=_month(1))[0],  # 8 günlük Aralık, Kasım'ın ilk 8 günüyle
                         "1–8 Aralık'ta iadeleriniz azaldı: 1–8 Kasım'da 6 ürün geri geldi, 1–8 Aralık'ta 2.")
        self.assertEqual(first(filters={'product': ['Vazo']}), [
            "Kasım'da Vazo ürününde iadeleriniz arttı: Ekim'de hiç iade yoktu, Kasım'da 3 ürün geri geldi.",
            'Vazo · 22 satılan · 3 iade · 780 TL'])
        self.assertEqual(first(filters={'product': ['Nevresim Takımı']}),
                         ["Kasım'da Nevresim Takımı ürününde hiç iade gelmedi; Ekim'de de iade yoktu."])

    def test_single_product_trend_names_the_product_and_keeps_file_gaps(self):
        result = self.answer({'metric': 'sales', 'period': {'type': 'unspecified'}, 'group_by': 'month',
                              'filters': {'product': ['Çaydanlık']}}, present=True)
        lines = result['text'].split('\n')
        self.assertTrue(lines[0].startswith('Çaydanlık ürününde satışınız'))
        self.assertIn('Ağustos · kayıt yok', lines)

    def test_loss_only_list_puts_the_biggest_loss_first(self):
        result = self.answer({'metric': 'profit', 'period': _month(1), 'group_by': 'product', 'only': 'negative'},
                             present=True)
        self.assertEqual(result['text'].split('\n')[:3],
                         ["Kasım'da 2 ürün zarar ettirdi: toplam 1.020 TL.",
                          'En çok zarar ettiren Çaydanlık: 18 tanede 720 TL.', 'Çaydanlık · 18 adet · −720 TL'])
        self.assertEqual(result['buttons'], ['Tüm ürünleri göster'])

    def test_every_answer_with_a_sales_amount_also_gives_what_is_left_after_returns(self):
        """22 Aralık 2026 kararı: satış iadeler düşülmeden, yanında kalan; bütün soru türlerinde aynı rakam."""
        frame = data.load(self.path)
        rows = frame.loc[pd.to_datetime(frame['date']).dt.strftime('%Y-%m') == '2026-11', 'sales']
        self.assertEqual((rows[rows > 0].sum(), rows.sum()), (84570, 80070))  # dosyadan ayrıca hesap
        november, october = {'type': 'month', 'month': 11}, {'type': 'month', 'month': 10}
        summer = {'type': 'last_n', 'n': 3, 'unit': 'month'}
        calls = [
            {'metric': 'sales', 'period': november}, {'metric': 'units', 'period': november},
            {'metric': 'orders', 'period': november},
            {'metric': 'sales', 'period': november, 'compare_to': october},
            {'metric': 'orders', 'period': november, 'compare_to': october},
            {'metric': 'sales', 'period': november, 'compare_to': october, 'group_by': 'category', 'sort_by': 'change'},
            {'metric': 'avg_order_value', 'period': november, 'compare_to': october},
            {'metric': 'sales', 'period': summer, 'group_by': 'month'},
        ]
        for call in calls:
            with self.subTest(call=call):
                text = [line for line in self.answer(call, present=True)['text'].splitlines() if ' · ' not in line]
                self.assertTrue(any('80.070 TL' in line for line in text), text)
                self.assertEqual(slot_text_problems('\n'.join(text)), [])
        options = self.answer({'metric': 'sales', 'period': {'type': 'unspecified'}}, present=True)['period_options']
        self.assertIn(('Geçen ay', 84570, 80070), [(o['label'], o['value'], o['remaining']) for o in options])

    def test_filtered_answers_name_the_filter_in_the_first_line(self):
        """17 Aralık kalıbı: süzgeç dönemden sonra; ürün adına ek yok ("Masa Lambası ürününden")."""
        month = {'type': 'month', 'month': 11}
        cases = [
            ({'metric': 'sales', 'period': month, 'filters': {'region': ['Ankara']}},
             ["Kasım'da Ankara'da 30 ürün sattınız: 13.050 TL.",
              "Ekim'den 3.300 TL fazla; satışı en çok artan ürün Masa Lambası: "
              "Ekim'de 1.350 TL, Kasım'da 4.050 TL.",
              'Bir Masa Lambası iade edildi; iadeler düşülünce satışınız 12.600 TL.']),
            ({'metric': 'sales', 'period': month, 'filters': {'region': ['İstanbul', 'Ankara']}},
             ["Kasım'da İstanbul ve Ankara'da 72 ürün sattınız: 31.440 TL."]),
            ({'metric': 'sales', 'period': month, 'filters': {'product': ['Avize', 'Vazo']}},
             ["Kasım'da Avize ve Vazo ürünlerinden 25 adet sattınız: 12.320 TL.",
              "Ekim'den 6.720 TL az; satışı en çok düşen ürün Avize: "
              "Ekim'de 15.400 TL, Kasım'da 6.600 TL."]),
            ({'metric': 'units', 'period': month, 'filters': {'product': ['Kahve Fincanı']}},
             ["Kasım'da Kahve Fincanı ürününden 31 adet sattınız: 3.720 TL.", "Ekim'den 19 adet az.",
              '2 Kahve Fincanı iade edildi; iadeler düşülünce satışınız 3.480 TL.']),
            ({'metric': 'orders', 'period': month, 'filters': {'region': ['Ankara']}},
             ["Kasım'da Ankara'dan 17 sipariş aldınız: 30 ürün, 13.050 TL.", "Ekim'den 5 sipariş az."]),
            ({'metric': 'orders', 'period': month, 'filters': {'product': ['Masa Lambası']}},
             ["Kasım'da Masa Lambası ürünü için 19 sipariş aldınız: 29 adet, 13.050 TL."]),
            ({'metric': 'profit', 'period': month, 'filters': {'category': ['Mutfak']}},
             ["Kasım'da Mutfak kategorisinde 2.055 TL kâr ettiniz; Ekim'de 2.470 TL kâr etmiştiniz."]),
            ({'metric': 'sales', 'period': _month(0), 'compare_to': _month(1), 'filters': {'region': ['İzmir']}},
             ["Bu ay İzmir'de geçen aydan geridesiniz: ilk 8 günde 1.380 TL az sattınız.",
              "1–8 Aralık'ta 4 ürün sattınız: 2.820 TL.",
              "1–8 Kasım'da 10 ürün satmıştınız: 4.200 TL; iadelerden sonra 2.650 TL kalmıştı."]),
            ({'metric': 'units', 'period': month, 'compare_to': {'type': 'month', 'month': 10},
              'filters': {'region': ['Ankara'], 'product': ['Masa Lambası']}},
             ["Kasım'da Ankara'da Masa Lambası ürününde Ekim'den öndesiniz: 6 adet fazla sattınız.",
              "Kasım'da 9 adet sattınız: 4.050 TL; iadelerden sonra 3.600 TL kaldı.",
              "Ekim'de 3 adet satmıştınız: 1.350 TL; iadelerden sonra 900 TL kalmıştı."]),
        ]
        for call, lines in cases:
            with self.subTest(filters=call['filters'], metric=call['metric']):
                result = self.answer(call, present=True)
                self.assertIn('selection', result)
                self.assertEqual(result['text'].splitlines()[:len(lines)], lines)
                text = [l for l in result['text'].splitlines() if not LIST_LINE.search(l)]
                self.assertLessEqual(len(text), 4)
                self.assertNotIn(' net ', f' {result["text"]} ')

    def test_margin_and_average_order_value_answers(self):
        """17 Aralık kalıbı: oran ve dayandığı rakamlar ilk satırda; ortalama sipariş tutarı iadeler düşülmeden."""
        month, october = {'type': 'month', 'month': 11}, {'type': 'month', 'month': 10}
        cases = [
            ({'metric': 'margin', 'period': month},
             ["Kasım'da kâr marjınız %14,8: 80.070 TL satıştan 11.855 TL kâr ettiniz.",
              "Ekim'den 1,3 puan yüksek; Ekim'de marjınız %13,5 idi.",
              'İki ürün zarar ettiriyor: Çaydanlık her satışta 40 TL, Duvar Saati 25 TL.',
              'Çaydanlık · 10.800 TL · −720 TL · −%6,7']),
            ({'metric': 'avg_order_value', 'period': month},
             ["Kasım'da sipariş başına ortalama 805 TL sattınız: 105 siparişte 84.570 TL.",
              "Ekim'le hemen hemen aynı; Ekim'de sipariş başına 834 TL idi.",
              'İadeler düşülünce sipariş başına 763 TL kalıyor.']),
            ({'metric': 'avg_order_value', 'period': month, 'filters': {'region': ['Ankara']}},
             ["Kasım'da Ankara'da sipariş başına ortalama 768 TL sattınız: 17 siparişte 13.050 TL."]),
            ({'metric': 'margin', 'period': month, 'compare_to': october},
             ["Kasım'da kâr marjınız %14,8; Ekim'de %13,5 idi, şimdi 1,3 puan yüksek.",
              "Kasım'da 80.070 TL satıştan 11.855 TL kâr ettiniz.",
              "Ekim'de 61.030 TL satıştan 8.215 TL kâr etmiştiniz."]),
            ({'metric': 'avg_order_value', 'period': _month(0), 'compare_to': _month(1)},
             ['Bu ay ilk 8 günde sipariş başına ortalama 705 TL sattınız; geçen ayın aynı günlerinde 733 TL '
              'idi, hemen hemen aynı.',
              "1–8 Aralık'ta 24 siparişte 16.930 TL sattınız; iadelerden sonra 16.690 TL kaldı.",
              "1–8 Kasım'da 31 siparişte 22.720 TL satmıştınız; iadelerden sonra 20.270 TL kalmıştı."]),
        ]
        for call, lines in cases:
            with self.subTest(call=call):
                result = self.answer(call, present=True)
                self.assertIn('selection', result)
                self.assertEqual(result['text'].splitlines()[:len(lines)], lines)
                text = [l for l in result['text'].splitlines() if not LIST_LINE.search(l)]
                self.assertLessEqual(len(text), 4)
        details = self.answer({'metric': 'margin', 'period': month}, present=True)['details']
        self.assertIn('iadelerden sonra kalan satışa göre', details)
        self.assertNotIn('zarar ettirdi', details.split('\n\n')[0])  # zararlar metinde, ayrıntıda tekrar yok

    def test_margin_and_return_rate_rankings_and_months(self):
        """18 Aralık: oran sıralaması ve ay ay oran yeni kalıpta; sıranın devamı ayrıntıda, hesabıyla."""
        month, six = _month(1), {'type': 'last_n', 'n': 6, 'unit': 'month'}
        margin = self.answer({'metric': 'margin', 'period': month, 'group_by': 'product'}, present=True)
        self.assertEqual(margin['text'].splitlines()[:3], [
            "Kasım'da kâr marjı en yüksek ürününüz Kahve Fincanı: %29,2; 3.480 TL satıştan 1.015 TL kâr.",
            'Duvar Saati ve Çaydanlık zarar ediyor: marjları eksi.',
            'Kahve Fincanı · 3.480 TL · 1.015 TL · %29,2'])
        self.assertIn('- Çaydanlık · −%6,7 · 10.800 TL satıştan 720 TL zarar', margin['details'])
        self.assertNotIn('- Kırlent', margin['details'])  # kartta görünen satır ayrıntıda tekrar edilmez
        rate = self.answer({'metric': 'return_rate', 'period': month, 'group_by': 'product'}, present=True)
        self.assertEqual(rate['text'].splitlines()[0],
                         "Kasım'da iade oranı en yüksek ürününüz Döküm Tava: %15,4; 13 taneden 2'si geri geldi.")
        self.assertIn('- Kırlent · %0 · 28 satılandan iade yok', rate['details'])
        self.assertEqual(rate['buttons'], ['Ay ay iade oranı'])
        monthly = self.answer({'metric': 'return_rate', 'period': six, 'group_by': 'month'}, present=True)
        self.assertEqual(monthly['text'].splitlines()[:2], [
            "İade oranınız Haziran–Kasım'da %2,4 ile %6,8 arasında; en yüksek Haziran, en düşük Temmuz.",
            "Kasım'da %5,9; Ekim'de %4,3 idi, yükseldi."])
        self.assertIn('Ağustos · kayıt yok', monthly['text'])
        self.assertIn('İade oranı = iade edilen adet ÷ satılan adet', monthly['details'])

    def test_a_rarely_sold_product_does_not_lead_the_return_rates(self):
        """28 Aralık: 2 satışın 1'i dönünce %50 yazıp başa geçiyordu. En az 10 adet satılanlar sıralanır (Avize de 3 adet)."""
        full, call = self.path, {'metric': 'return_rate', 'period': _month(1), 'group_by': 'product'}
        frame = pd.read_csv(full, encoding='utf-8-sig')
        names = data.COLUMNS
        row = frame.loc[frame[names['quantity']] > 0].iloc[0]
        rare = pd.DataFrame([{**row, names['date']: '2026-11-10', names['order_id']: order, names['product']: 'Nadir',
                              names['quantity']: quantity, names['sales']: quantity * 100}
                             for order, quantity in (('N1', 2), ('N1', -1))])
        self.addCleanup(lambda: self.__dict__.pop('path', None))
        self.path = full.with_name('nadir.csv')
        pd.concat([frame, rare]).to_csv(self.path, index=False, encoding='utf-8-sig')
        result = self.answer(call, present=True)
        self.assertEqual(result['text'].splitlines()[:2], [
            "Kasım'da iade oranı en yüksek ürününüz Döküm Tava: %15,4; 13 taneden 2'si geri geldi.",
            '10 adetten az satılan 2 ürün sıraya girmedi: az satışta tek bir iade oranı çok yükseltir.'])
        self.assertNotIn('Nadir', result['text'])

    def test_too_few_sales_rank_the_returned_units_instead_of_the_rates(self):
        """28 Aralık: hiçbir ürün 10 adet satılmayınca '1 taneden 1'i, %100' başa geçiyordu. En az iki ürün gerekir."""
        names, call = data.COLUMNS, {'metric': 'return_rate', 'period': _month(1), 'group_by': 'product'}
        row = pd.read_csv(self.path, encoding='utf-8-sig').iloc[0]
        folder = self.path.parent
        self.addCleanup(lambda: self.__dict__.pop('path', None))

        def ask(name, *sales, call=call):
            self.path = folder / f'{name}.csv'
            pd.DataFrame([{**row, names['date']: day, names['order_id']: order, names['product']: product,
                           names['quantity']: quantity, names['sales']: quantity * 100}
                          for day, order, product, quantity in sales]).to_csv(self.path, index=False, encoding='utf-8-sig')
            return self.answer(call, present=True)
        few = [('2026-11-01', 'N1', 'Tek', 1), ('2026-11-20', 'N1', 'Tek', -1),
               ('2026-11-03', 'N2', 'Bot', 5), ('2026-11-21', 'N2', 'Bot', -3), ('2026-12-01', 'N9', 'Bot', 1)]
        year = [('2026-10-02', 'E1', 'Bot', 20), ('2026-10-03', 'E2', 'Terlik', 20)]
        lead = "Kasım'da iade oranlarını karşılaştıracak kadar satış yok: "
        most = "En çok geri gelen ürün Bot: 5 taneden 3'ü geri geldi."
        result = ask('az', *few, *year)
        self.assertEqual(result['text'].splitlines()[:2], [lead + 'hiçbir ürününüz 10 adet satılmadı.', most])
        self.assertNotIn('%', result['text'])
        self.assertEqual(result['buttons'], ["2026'da iade oranı en yüksek ürünler hangileri?", 'Ay ay iade oranı'])
        self.assertEqual(result['button_specs'][0]['period'], {'start': '2026-10-02', 'end': '2026-12-01'})
        one = ask('bir', *few, ('2026-11-04', 'N3', 'Terlik', 10))
        self.assertEqual(one['text'].splitlines()[:2], [lead + 'yalnızca bir ürününüz en az 10 adet satıldı.', most])
        self.assertEqual(one['buttons'], ['Ay ay iade oranı'])  # yılda da karşılaştırılacak ikinci ürün yok
        two = ask('iki', *few, ('2026-11-04', 'N3', 'Terlik', 10), ('2026-11-05', 'N4', 'Çanta', 10),
                  ('2026-11-22', 'N4', 'Çanta', -1))
        self.assertIn("iade oranı en yüksek ürününüz Çanta: %10; 10 taneden 1'i geri geldi.", two['text'])
        none = ask('yok', ('2026-11-02', 'N1', 'Tek', 1), ('2026-11-30', 'N2', 'Bot', 5))
        self.assertIn('sattıklarınızdan hiç iade gelmedi.', none['text'].splitlines()[0])

    def test_profit_and_loss_makers_in_one_question_make_one_answer(self):
        """'Kasımda kâr ettim mi, zarar eden ürünüm var mı?' (28 Aralık): iki çağrı, tek kâr cevabı."""
        def ask(month, **filters):
            total = {'metric': 'profit', 'period': _month(month), **filters}
            calls = [total, {**total, 'group_by': 'product', 'only': 'negative'}]
            answers = [answer_with_tools('q', self.path, self.config, data.TODAY, transport=_transport(order),
                                         returns_rule=data.RETURN_RULE, present=True) for order in (calls, calls[::-1])]
            self.assertEqual(answers[0]['text'], answers[1]['text'])
            return answers[0]
        result = ask(1)
        self.assertEqual(result['text'].splitlines()[:3], [
            "Kasım'da 11.855 TL kâr ettiniz; Ekim'de 8.215 TL kâr etmiştiniz.",
            'İki ürün zarar ettiriyor: Çaydanlık her satışta 40 TL, Duvar Saati 25 TL.',
            'Çaydanlık · 18 adet · −720 TL'])
        self.assertEqual(result['buttons'], ['Zarar eden ürünleri göster'])
        self.assertIn('\nZarar eden ürününüz yok.\n', ask(1, filters={'product': ['Nevresim Takımı', 'Avize']})['text'])

    def test_two_metrics_in_one_question_make_one_answer(self):
        """Eval #2 ve #55: aynı dönemin iki ölçüsü tek cevapta; sıra çağrı sırasından bağımsız."""
        month = _month(1)
        cases = [
            ([{'metric': 'sales', 'period': _month(0)}, {'metric': 'profit', 'period': _month(0)}],
             ["1–8 Aralık'ta 48 ürün sattınız: 16.930 TL; 2.860 TL kâr ettiniz.",
              '1–8 Kasım\'a göre satışınız 5.790 TL az, kârınız 635 TL fazla.',
              '2 Kahve Fincanı iade edildi; iadeler düşülünce satışınız 16.690 TL.',
              'Bir ürün zarar ettiriyor: Çaydanlık her satışta 40 TL.',
              'Döküm Tava · 4 adet · 3.800 TL'],
             ['Zarar eden ürünleri göster']),
            ([{'metric': 'margin', 'period': month}, {'metric': 'profit', 'period': month}],
             ["Kasım'da 80.070 TL satıştan 11.855 TL kâr ettiniz; kâr marjınız %14,8.",
              "Ekim'de 8.215 TL kâr etmiştiniz; marjınız %13,5 idi.",
              'İki ürün zarar ettiriyor: Çaydanlık her satışta 40 TL, Duvar Saati 25 TL.',
              'Çaydanlık · 10.800 TL · −720 TL · −%6,7'],
             ['Zarar eden ürünleri göster']),
            ([{'metric': 'profit', 'period': month, 'filters': {'region': ['Ankara']}},
              {'metric': 'sales', 'period': month, 'filters': {'region': ['Ankara']}}],
             ["Kasım'da Ankara'da 30 ürün sattınız: 13.050 TL; 2.090 TL kâr ettiniz.",
              "Ekim'e göre satışınız 3.300 TL fazla, kârınız hemen hemen aynı."],
             ['Siparişleri göster']),
            ([{'metric': 'sales', 'period': month, 'group_by': 'product', 'limit': 5},
              {'metric': 'profit', 'period': month, 'group_by': 'product', 'limit': 5}],
             ["Kasım'da en çok satan ürününüz Nevresim Takımı: 19.500 TL; en çok kâr getiren de o: 3.150 TL.",
              'Çaydanlık satışta 4. sırada ama size 720 TL zarar ettirdi.',
              'Nevresim Takımı · 15 adet · 19.500 TL satış · 3.150 TL kâr'],
             ['Zarar eden ürünleri göster']),
            ([{'metric': 'units', 'period': month}, {'metric': 'profit', 'period': month}],
             ["Kasım'da 188 ürün sattınız: 84.570 TL; 11.855 TL kâr ettiniz.",
              "Ekim'e göre 26 adet fazla sattınız, kârınız 3.640 TL fazla."],
             ['Zarar eden ürünleri göster']),
            ([{'metric': 'orders', 'period': month}, {'metric': 'profit', 'period': month}],
             ["Kasım'da 105 sipariş aldınız: 188 ürün, 84.570 TL; 11.855 TL kâr ettiniz.",
              "Ekim'e göre 26 sipariş fazla aldınız, kârınız 3.640 TL fazla."],
             None),
        ]
        for calls, lines, buttons in cases:
            with self.subTest(calls=calls):
                result = answer_with_tools('q', self.path, self.config, data.TODAY, transport=_transport(calls),
                                           returns_rule=data.RETURN_RULE, present=True)
                self.assertEqual(result['text'].splitlines()[:len(lines)], lines)
                if buttons is not None:
                    self.assertEqual(result['buttons'], buttons)
                self.assertEqual(len(result['selections']), 2)
                self.assertIn('kâr sütunundan', result['details'])

    def test_two_metrics_of_different_periods_stay_apart(self):
        calls = [{'metric': 'sales', 'period': _month(1)}, {'metric': 'profit', 'period': _month(2)}]
        result = answer_with_tools('q', self.path, self.config, data.TODAY, transport=_transport(calls),
                                   returns_rule=data.RETURN_RULE, present=True)
        self.assertNotIn('selections', result)

    def test_without_present_nothing_changes(self):
        result = self.answer(CALLS[20][0])
        self.assertNotIn('selection', result)
        self.assertNotEqual(result['text'], next(c for c in golden_cases() if c['id'] == 20)['answer'])

    def test_clipped_period_states_the_covered_range_and_the_file_start(self):
        """Eval #8: "Yılbaşından beri" — dosya 1 Haziran'da başlıyor, Ağustos kayıtsız."""
        result = self.answer({'metric': 'sales', 'period': {'type': 'year_to_date'}}, present=True)
        self.assertEqual(result['text'].splitlines()[:3], [
            "1 Haziran 2026 – 8 Aralık 2026'da 924 ürün sattınız: 392.880 TL.",
            '42 ürün iade edildi; iadeler düşülünce satışınız 377.440 TL.',
            "Dosyanız 1 Haziran 2026'da başlıyor ve Ağustos için kayıt yok; bu sonuç yalnızca kaydı olan aylardan "
            'hesaplandı.'])
        self.assertEqual(result['selection']['note']['outside_file'],
                         ['2026-01', '2026-02', '2026-03', '2026-04', '2026-05'])

    def test_written_answers_keep_the_line_rule(self):
        for call in ({'metric': 'sales', 'period': _month(1), 'compare_to': _month(2)},
                     {'metric': 'profit', 'period': {'type': 'relative_day', 'days_ago': 1}},
                     {'metric': 'units', 'period': _month(1)},
                     {'metric': 'profit', 'period': {'type': 'unspecified'}, 'group_by': 'month'}):
            with self.subTest(call=call):
                result = self.answer(call, present=True)
                self.assertIn('selection', result)
                self.assertEqual(problems(result['text'], {'must': [], 'banned': []}), [])


if __name__ == '__main__':
    unittest.main()
