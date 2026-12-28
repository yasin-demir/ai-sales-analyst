"""Tek satışın kârı: derste elle çözülen örnekler aynı sonucu vermeli."""
from datetime import date
from decimal import Decimal
from pathlib import Path
import tempfile
import unittest

from src.purchase_prices import PurchasePriceStore
from src.sale_profit import Sale, sale_profit
from src.sellers import SellerStore


class SaleProfitTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / 'accounts.sqlite3'
        sellers = SellerStore(path)
        self.addCleanup(sellers.close)
        self.ayse = sellers.log_in('ayse@ornek.com')
        self.mehmet = sellers.log_in('mehmet@ornek.com')
        self.prices = PurchasePriceStore(path)
        self.addCleanup(self.prices.close)
        self.prices.save(self.ayse, '1001', 250, date(2026, 1, 1))
        self.prices.save(self.ayse, '1001', 300, date(2026, 6, 1))
        self.prices.save(self.ayse, '1002', 320, date(2026, 1, 1))
        self.prices.save(self.mehmet, '1001', 280, date(2026, 1, 1))

    def result(self, *args, seller=None, **kwargs):
        return sale_profit(self.prices, seller or self.ayse, Sale(*args, **kwargs))

    def test_sales_solved_by_hand(self):
        for barcode, day, payout, cost, profit in (
                ('1001', date(2026, 3, 15), 400, 250, 150),
                ('1002', date(2026, 7, 10), 450, 320, 130),
                ('1001', date(2026, 7, 20), 410, 300, 110)):
            with self.subTest(barcode=barcode, day=day):
                result = self.result(barcode, day, payout)
                self.assertEqual((result.cost, result.profit), (cost, profit))
                self.assertFalse(result.price_assumed or result.return_assumed_intact)

    def test_same_sale_uses_each_sellers_own_price(self):
        self.assertEqual(self.result('1001', date(2026, 7, 20), 410, seller=self.mehmet).profit, 130)

    def test_returned_product_leaves_only_the_remaining_shipping(self):
        result = self.result('1001', date(2026, 7, 20), -60, returned=True)
        self.assertEqual((result.cost, result.profit, result.return_assumed_intact), (0, -60, True))

    def test_return_and_resale_count_the_cost_once(self):
        returned = self.result('1001', date(2026, 7, 20), 0, returned=True)
        resold = self.result('1001', date(2026, 7, 27), 410)
        self.assertEqual(returned.profit + resold.profit, 110)

    def test_missing_price_gives_no_profit_instead_of_zero_cost(self):
        result = self.result('9999', date(2026, 7, 20), 410)
        self.assertEqual((result.cost, result.profit), (None, None))

    def test_returned_product_needs_no_price(self):
        self.assertEqual(self.result('9999', date(2026, 7, 20), -60, returned=True).profit, -60)

    def test_sale_before_the_first_price_is_marked_as_assumed(self):
        result = self.result('1001', date(2025, 12, 20), 400)
        self.assertEqual((result.profit, result.price_assumed), (150, True))

    def test_withholding_tax_is_not_an_expense(self):
        self.assertEqual(self.result('1001', date(2026, 7, 20), 405, withholding=5).profit, 110)

    def test_loss_and_kurus_are_exact(self):
        self.assertEqual(self.result('1001', date(2026, 7, 20), Decimal('249.90')).profit, Decimal('-50.10'))

    def test_invalid_amounts_are_rejected(self):
        for payout, withholding in ((400.5, 0), ('400', 0), (Decimal('NaN'), 0), (True, 0), (400, -1)):
            with self.subTest(payout=payout, withholding=withholding), self.assertRaises(ValueError):
                self.result('1001', date(2026, 7, 20), payout, withholding=withholding)


if __name__ == '__main__':
    unittest.main()
