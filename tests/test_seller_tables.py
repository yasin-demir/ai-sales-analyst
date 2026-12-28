"""Ürünler ve hareketler tabloları: yeniden yükleme veriyi bozmaz, iki satıcı karışmaz."""
from pathlib import Path
import sqlite3
import tempfile
import unittest

import pandas as pd

from src.seller_movements import SellerMovementStore
from src.seller_products import SellerProductStore
from src.sellers import SellerStore
from src.trendyol_products import PRODUCT_COLUMNS
from src.trendyol_statement import COLUMNS


def products(*rows):
    return pd.DataFrame([{'product_code': code, 'model_code': 'M1', 'name': name, 'vat_rate': 10.0}
                         for code, name in rows], columns=list(PRODUCT_COLUMNS))


def movements(*rows):
    empty = dict.fromkeys(COLUMNS)
    frame = pd.DataFrame([{**empty, 'date': day, 'platform': 'trendyol', 'kind': 'sale', 'amount': amount,
                           'order_id': '9001', 'product_code': '05005', 'source_label': 'Satış'}
                          for day, amount in rows],
                         columns=list(COLUMNS))
    for name in ('date', 'order_date', 'due_date'):
        frame[name] = pd.to_datetime(frame[name])
    return frame


class StoreCase(unittest.TestCase):
    store_type = None

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / 'accounts.sqlite3'
        sellers = SellerStore(path)
        self.addCleanup(sellers.close)
        self.ayse, self.mehmet = sellers.log_in('ayse@ornek.com'), sellers.log_in('mehmet@ornek.com')
        self.store = self.store_type(path)
        self.addCleanup(self.store.close)


class ProductTests(StoreCase):
    store_type = SellerProductStore

    def names(self, seller):
        frame = self.store.load(seller)
        return dict(zip(frame['product_code'], frame['name']))

    def test_new_list_updates_adds_and_keeps_missing_products(self):
        self.store.save(self.ayse, products(('05005', 'Siyah ayakkabı'), ('5006', 'Beyaz ayakkabı')))
        self.store.save(self.ayse, products(('5006', 'Krem ayakkabı'), ('5007', 'Bot')))
        self.assertEqual(self.names(self.ayse),
                         {'05005': 'Siyah ayakkabı', '5006': 'Krem ayakkabı', '5007': 'Bot'})

    def test_same_barcode_of_two_sellers_does_not_mix(self):
        self.store.save(self.ayse, products(('5005', 'Siyah ayakkabı')))
        self.store.save(self.mehmet, products(('5005', 'Siyah spor ayakkabı')))
        self.assertEqual(self.names(self.ayse), {'5005': 'Siyah ayakkabı'})
        self.assertEqual(self.names(self.mehmet), {'5005': 'Siyah spor ayakkabı'})

    def test_unknown_seller_is_rejected(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.save(99, products(('5005', 'Siyah ayakkabı')))


class MovementTests(StoreCase):
    store_type = SellerMovementStore

    def amounts(self, seller):
        return self.store.load(seller)['amount'].tolist()

    def test_two_identical_rows_are_both_kept(self):
        self.store.replace_period(self.ayse, movements(('2026-10-10', 300), ('2026-10-10', 300)))
        self.assertEqual(self.amounts(self.ayse), [300, 300])

    def test_overlapping_statement_does_not_double_the_sales(self):
        self.store.replace_period(self.ayse, movements(('2026-01-05', 100), ('2026-09-20', 200)))
        self.store.replace_period(self.ayse, movements(('2026-01-05', 100), ('2026-09-20', 200), ('2026-10-10', 300)))
        self.assertEqual(self.amounts(self.ayse), [100, 200, 300])

    def test_next_years_statement_keeps_the_previous_year(self):
        self.store.replace_period(self.ayse, movements(('2026-01-05', 100), ('2026-12-31', 200)))
        self.store.replace_period(self.ayse, movements(('2027-01-01', 300), ('2027-03-10', 400)))
        self.assertEqual(self.amounts(self.ayse), [100, 200, 300, 400])

    def test_replacing_does_not_touch_the_other_seller(self):
        self.store.replace_period(self.mehmet, movements(('2026-01-05', 777)))
        self.store.replace_period(self.ayse, movements(('2026-01-05', 100)))
        self.assertEqual((self.amounts(self.mehmet), self.amounts(self.ayse)), ([777], [100]))

    def test_failed_insert_brings_the_old_rows_back(self):
        self.store.replace_period(self.ayse, movements(('2026-01-05', 100)))
        broken = movements(('2026-01-05', 1), ('2026-01-05', 2))
        broken.loc[1, 'kind'] = None
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.replace_period(self.ayse, broken)
        self.assertEqual(self.amounts(self.ayse), [100])

    def test_rows_come_back_as_they_were_read(self):
        frame = movements(('2026-01-05', -249.9), ('2026-01-06', 0.29))
        frame['due_date'] = pd.Timestamp('2026-02-01')
        frame['description'] = ['açıklama', None]
        self.store.replace_period(self.ayse, frame)
        pd.testing.assert_frame_equal(self.store.load(self.ayse), frame, check_dtype=False)

    def test_empty_or_undated_movements_are_rejected(self):
        for frame in (movements(), movements(('2026-01-05', 1), (None, 2))):
            with self.subTest(rows=len(frame)), self.assertRaises(ValueError):
                self.store.replace_period(self.ayse, frame)

    def test_seller_without_movements_gets_an_empty_table(self):
        self.assertTrue(self.store.load(self.mehmet).empty)


if __name__ == '__main__':
    unittest.main()
