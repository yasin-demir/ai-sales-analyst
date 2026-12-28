"""Alış fiyatları: satış gününe doğru fiyat seçilir ve iki satıcının aynı barkodu karışmaz."""
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
import sqlite3
import tempfile
import unittest

from src.purchase_prices import PurchasePriceStore
from src.sellers import SellerStore


class PurchasePriceTests(unittest.TestCase):
    # Ders veritabanındaki örnek: Ayşe'nin 1001'i önce 250, 1 Haziran'dan sonra 300; Mehmet'in 1001'i 280.
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'accounts.sqlite3'
        sellers = SellerStore(self.path)
        self.addCleanup(sellers.close)
        self.ayse = sellers.log_in('ayse@ornek.com')
        self.mehmet = sellers.log_in('mehmet@ornek.com')
        self.prices = self.open_prices()
        self.prices.save(self.ayse, '1001', 250, date(2026, 1, 1))
        self.prices.save(self.ayse, '1001', 300, date(2026, 6, 1))
        self.prices.save(self.mehmet, '1001', 280, date(2026, 1, 1))

    def open_prices(self):
        store = PurchasePriceStore(self.path)
        self.addCleanup(store.close)
        return store

    def amount(self, seller, barcode, day):
        return self.prices.price_on(seller, barcode, day).amount

    def test_same_barcode_of_two_sellers_does_not_mix(self):
        for day in (date(2025, 12, 20), date(2026, 3, 15), date(2026, 7, 15)):
            with self.subTest(day=day):
                self.assertEqual(self.amount(self.mehmet, '1001', day), 280)
                self.assertIn(self.amount(self.ayse, '1001', day), (250, 300))

    def test_other_sellers_product_has_no_price_for_me(self):
        self.prices.save(self.mehmet, '2002', 90, date(2026, 1, 1))
        self.assertIsNone(self.prices.price_on(self.ayse, '2002', date(2026, 3, 15)))

    def test_saving_does_not_change_the_other_seller(self):
        self.prices.save(self.ayse, '1001', 260, date(2026, 1, 1))
        self.assertEqual(self.amount(self.mehmet, '1001', date(2026, 3, 15)), 280)

    def test_latest_price_started_by_the_sale_day_is_used(self):
        for day, expected in ((date(2026, 3, 15), 250), (date(2026, 5, 31), 250),
                              (date(2026, 6, 1), 300), (date(2026, 7, 15), 300)):
            with self.subTest(day=day):
                price = self.prices.price_on(self.ayse, '1001', day)
                self.assertEqual(price.amount, expected)
                self.assertFalse(price.assumed)

    def test_sale_before_the_first_price_uses_it_as_an_assumption(self):
        price = self.prices.price_on(self.ayse, '1001', date(2025, 12, 20))
        self.assertEqual((price.amount, price.valid_from, price.assumed), (250, date(2026, 1, 1), True))

    def test_product_without_any_price_is_none(self):
        self.assertIsNone(self.prices.price_on(self.ayse, '9999', date(2026, 3, 15)))

    def test_same_day_again_corrects_the_price(self):
        self.prices.save(self.ayse, '1001', 310, date(2026, 6, 1))
        self.assertEqual(self.amount(self.ayse, '1001', date(2026, 7, 15)), 310)
        self.assertEqual(self.amount(self.ayse, '1001', date(2026, 3, 15)), 250)

    def test_kurus_and_leading_zeros_survive_reopening(self):
        self.prices.save(self.ayse, '0042', '249.90', date(2026, 1, 1))
        self.prices.close()
        self.prices = self.open_prices()
        self.assertEqual(self.amount(self.ayse, '0042', date(2026, 1, 1)), Decimal('249.90'))
        self.assertIsNone(self.prices.price_on(self.ayse, '42', date(2026, 1, 1)))

    def test_price_of_an_unknown_seller_is_rejected(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.prices.save(99, '1001', 250, date(2026, 1, 1))

    def test_invalid_values_are_rejected(self):
        day = date(2026, 1, 1)
        for amount in (0, -5, '1.234', 'abc', 'NaN', 'Infinity', 2.5, None, True):
            with self.subTest(amount=amount), self.assertRaises(ValueError):
                self.prices.save(self.ayse, '1001', amount, day)
        for barcode in ('', '  ', 1001, None):
            with self.subTest(barcode=barcode), self.assertRaises(ValueError):
                self.prices.save(self.ayse, barcode, 250, day)
        for bad_day in ('2026-01-01', datetime(2026, 1, 1), None):
            with self.subTest(day=bad_day), self.assertRaises(ValueError):
                self.prices.save(self.ayse, '1001', 250, bad_day)


if __name__ == '__main__':
    unittest.main()
