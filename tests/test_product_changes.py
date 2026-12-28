"""'Düşen / artan ürünler' (17 Aralık kalıbı, taslak #6): eval verisinde Kasım–Ekim ve bu ay–geçen ay."""
import tempfile
import unittest
from pathlib import Path

from eval import data
from eval.golden import _month, _transport
from src.importing import ImportConfig
from src.sales_tools import WHY_LINE, answer_with_tools, choose_tools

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
            "Yine de toplam satışınız Ekim'den 18.680 TL fazla; satışı en çok artan ürün Nevresim Takımı: "
            "Ekim'de 3.900 TL, Kasım'da 19.500 TL.",
            "Kasım'da 84.570 TL sattınız; iadelerden sonra 80.070 TL kaldı.",
            'Avize · 7 adet, 15.400 TL → 3 adet, 6.600 TL · −8.800 TL',
            'Kahve Fincanı · 50 adet, 6.000 TL → 31 adet, 3.720 TL · −2.280 TL',
            'Duvar Saati · 16 adet, 6.080 TL → 13 adet, 4.940 TL · −1.140 TL',
            'Çaydanlık · 20 adet, 12.000 TL → 19 adet, 11.400 TL · −600 TL'])
        self.assertEqual((result['selection']['direction'], result['selection']['movers']), ('drop', 4))

    def test_products_that_stopped_selling_are_counted_and_all_are_listed(self):
        full = self.path
        lines = full.read_text(encoding='utf-8-sig').splitlines()
        def without(*names):  # bu ürünlerin Kasım satırları yok
            kept = [line for line in lines if not ('2026-11' in line and any(name in line for name in names))]
            path = full.with_name('eksik.csv')
            path.write_text('\n'.join(kept), encoding='utf-8')
            return path
        ask = {'period': NOVEMBER, 'compare_to': OCTOBER, 'only': 'negative', 'order': 'asc'}
        try:
            self.path = without('Döküm Tava', 'Vazo', 'Avize')
            result = self.answer(**ask)
            self.assertEqual(result['text'].splitlines()[0],
                             "6 ürününüzün satışı Ekim'e göre düştü; 3'ü Kasım'da hiç satılmadı.")
            table = result['selection']['table']
            self.assertEqual((len(table['rows']), len(table['others'])), (5, 1))
            drops = [row['before_sales'] - row['after_sales'] for row in table['rows'] + table['others']]
            self.assertEqual(drops, sorted(drops, reverse=True))
            self.assertNotIn('satılmadı', self.answer(**ask, filters={'region': ['Ankara']})['text'])
            to_date = self.answer(**{**ask, 'period': _month(0), 'compare_to': _month(1)})['text'].splitlines()[0]
            self.assertTrue(to_date.startswith('Bu ay ilk 8 günde '), to_date)
        finally:
            del self.path

    def test_why_sales_changed_names_the_products_and_never_a_reason(self):
        """28 Aralık: model aynı soruyu üç ayrı biçimde yazıyor; cevap hep aynı."""
        product = {'metric': 'sales', 'period': NOVEMBER, 'compare_to': OCTOBER, 'group_by': 'product'}
        written = {
            'yalnız dönem': [{'metric': 'sales', 'period': NOVEMBER}],
            'tek kıyas': [{'metric': 'sales', 'period': NOVEMBER, 'compare_to': OCTOBER}],
            'iki çağrı': [{'metric': 'sales', 'period': NOVEMBER, 'compare_to': OCTOBER}, {**product, 'sort_by': 'change'}],
            'yalnız düşenler': [{**product, 'sort_by': 'drop'}]}
        def ask(question, calls):
            return answer_with_tools(question, self.path, self.config, data.TODAY, transport=_transport(calls),
                                     returns_rule=data.RETURN_RULE, present=True)
        for name, calls in written.items():
            with self.subTest(name):
                result = ask('Kasımda satışlarım neden değişti?', calls)
                self.assertEqual(result['text'].splitlines()[:6], [
                    "Kasım'da Ekim'den 18.680 TL fazla sattınız: 6 ürünün satışı arttı, 4 ürünün satışı düştü.",
                    'Satışı en çok artan ürün Nevresim Takımı: 3 yerine 15 tane sattınız, 15.600 TL fazla.',
                    'Satışı en çok düşen ürün Avize: 7 yerine 3 tane sattınız, 8.800 TL az.',
                    "Kasım'da 84.570 TL sattınız; iadelerden sonra 80.070 TL kaldı.",
                    'Bu ürünlerin neden daha çok ya da az satıldığı dosyanızda yazmıyor.', 'Nevresim Takımı · 3 adet, 3.900 TL → 15 adet, 19.500 TL · +15.600 TL'])
        self.assertNotIn(WHY_LINE, ask('Kasımda satışlarım nasıl değişti?', written['tek kıyas'])['text'])
        returns = ask('Kasımda neden iade geldi?', [{'metric': 'returns', 'period': NOVEMBER}])
        self.assertNotIn(WHY_LINE, returns['text'])
        undated = ask('Satışlarım neden düştü?', [{'metric': 'sales', 'period': {'type': 'unspecified'}}])
        self.assertEqual(undated['status'], 'needs_clarification')

    def test_the_total_deduction_replaces_its_separate_parts(self):
        def chosen(*metrics):
            calls = [{'metric': metric, 'period': NOVEMBER, 'compare_to': OCTOBER} for metric in metrics]
            return [call['metric'] for call in choose_tools('Kesintilerim neden arttı?', transport=_transport(calls))['calls']]
        self.assertEqual(chosen('deductions', 'commission', 'shipping', 'tax', 'store_fees'), ['deductions'])
        self.assertEqual(chosen('sales', 'deductions', 'commission', 'shipping'), ['sales', 'deductions'])
        self.assertEqual(chosen('commission', 'shipping'), ['commission', 'shipping'])
        self.assertEqual(chosen('commission', 'shipping', 'discounts', 'tax', 'store_fees'), ['deductions'])

    def test_a_change_list_has_no_button_to_another_list(self):
        for only in ('negative', 'positive', None):
            result = self.answer(period=NOVEMBER, compare_to=OCTOBER, only=only)
            self.assertEqual(result['buttons'], [])
        self.assertEqual(self.answer(period=NOVEMBER, compare_to=OCTOBER, only='positive', group_by='category')['buttons'],
                         ['Hangi ürünler değişti'])

    def test_month_to_date_is_compared_with_the_same_days_and_keeps_the_limit(self):
        result = self.answer(period=_month(0), compare_to=_month(1), only='negative', order='asc', limit=3)
        lines = result['text'].splitlines()
        self.assertEqual(lines[:4], ["Bu ay ilk 8 günde 6 ürününüzün satışı geçen aya göre düştü; 1'i bu dönemde hiç satılmadı.",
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
        table = result['selection']['table']
        every = table['rows'] + table['others']   # ekran artanları ve düşenleri ayrı ayrı, eksiksiz çizebilsin
        rose = [row['label'] for row in every if row['after_sales'] > row['before_sales']]
        self.assertEqual((len(rose), len({row['label'] for row in every}), len(every)), (6, 10, 10))

    def test_the_direction_comes_from_the_question_not_from_the_previous_one(self):
        def asked(question, **call):
            sort = {'negative': 'drop', 'positive': 'rise', None: 'change'}[call.pop('only', None)]
            call = {'metric': 'sales', 'period': NOVEMBER, 'compare_to': OCTOBER, 'group_by': 'product',
                    'sort_by': sort, **call}
            got = choose_tools(question, transport=_transport([call]))['calls'][0]
            return got.get('only'), got['order']
        for wrong in ('positive', 'negative', None):
            for question, want in (("Kasım'da Ekim'e göre hangi ürünler değişti?", (None, 'desc')),
                                   ("Kasım'da Ekim'e göre artan ve düşen ürünler", (None, 'desc')),
                                   ("Kasım'da Ekim'e göre satışı düşen ürünler hangileri?", ('negative', 'asc')),
                                   ("Kasım'da Ekim'e göre satışı artan ürünler hangileri?", ('positive', 'desc'))):
                with self.subTest(question=question, model=wrong):
                    self.assertEqual(asked(question, only=wrong), want)
        self.assertEqual(asked("Peki Kasım'da Ekim'e göre?", only='negative'), ('negative', 'asc'))
        self.assertEqual(asked("Kasım'da Ekim'e göre iadeler düşülünce ürünler?", only='positive'), ('positive', 'desc'))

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

    def test_product_orders_are_compared_by_order_count(self):
        result = self.answer(metric='orders', period=NOVEMBER, compare_to=OCTOBER, order='desc', limit=10)
        lines = result['text'].splitlines()
        self.assertEqual(lines[:2], ["Kasım'da 105 sipariş aldınız; Ekim'de 79 sipariş almıştınız.",
                                     'Sipariş sayısı 7 üründe arttı, 2 üründe azaldı.'])
        self.assertIn('Masa Lambası · 9 → 19 sipariş · +10', lines)
        self.assertIn('- Vazo · Ekim: 10 sipariş → Kasım: 12 sipariş', result['details'])
        for row in result['table']['rows']:  # kartta görünen ürün ayrıntıda tekrar etmez
            self.assertNotIn(f"- {row['label']} ·", result['details'])


if __name__ == '__main__':
    unittest.main()
