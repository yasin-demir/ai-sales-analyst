"""Satıcılar tablosu: aynı e-posta tek hesaptır, kayıt kalıcıdır ve numaralar yeniden kullanılmaz."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3
import tempfile
import unittest

from src.sellers import SellerStore

START = datetime(2026, 12, 24, 9, 0, tzinfo=timezone.utc)


class SellerStoreTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'sellers.sqlite3'
        self.now = START
        self.store = self.open_store()

    def open_store(self):
        store = SellerStore(self.path, clock=lambda: self.now)
        self.addCleanup(store.close)
        return store

    def test_two_emails_get_two_sellers(self):
        ayse = self.store.log_in('ayse@ornek.com')
        mehmet = self.store.log_in('mehmet@ornek.com')
        self.assertNotEqual(ayse, mehmet)
        self.assertEqual(self.store.get(ayse).email, 'ayse@ornek.com')
        self.assertEqual(self.store.get(mehmet).email, 'mehmet@ornek.com')

    def test_second_login_keeps_the_seller_and_renews_last_login(self):
        first = self.store.log_in('ayse@ornek.com')
        self.now = START + timedelta(days=3)
        self.assertEqual(self.store.log_in('  Ayse@Ornek.com '), first)
        self.assertEqual(self.store.get(first).last_login, self.now)

    def test_seller_is_still_there_after_reopening(self):
        ayse = self.store.log_in('ayse@ornek.com')
        self.store.close()
        self.assertEqual(self.open_store().get(ayse).email, 'ayse@ornek.com')

    def test_database_itself_rejects_a_repeated_email(self):
        self.store.log_in('ayse@ornek.com')
        with self.assertRaises(sqlite3.IntegrityError):
            self.store._db.execute("INSERT INTO sellers (email, last_login) VALUES ('ayse@ornek.com', 'x')")

    def test_number_of_a_deleted_seller_is_not_reused(self):
        old = self.store.log_in('ayse@ornek.com')
        with self.store._db:
            self.store._db.execute('DELETE FROM sellers WHERE seller_id = ?', (old,))
        self.assertNotEqual(self.store.log_in('mehmet@ornek.com'), old)

    def test_invalid_emails_are_rejected(self):
        for email in ('', 'ayse', '@ornek.com', 'ayse@', 'ayse@ornek', 'a@b@ornek.com', 'ay se@ornek.com', None):
            with self.subTest(email=email), self.assertRaises(ValueError):
                self.store.log_in(email)

    def test_unknown_seller_is_none(self):
        self.assertIsNone(self.store.get(99))


if __name__ == '__main__':
    unittest.main()
