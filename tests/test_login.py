"""E-posta kodları ve satıcı oturumları: sınırlar tutar, kod ve token saklanmaz, satıcılar karışmaz."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3
import tempfile
import unittest

from src.login_codes import CodeLimitReached, LoginCodeStore
from src.sellers import SellerStore
from src.sessions import AuthenticationRequired, SessionStore

AYSE, MEHMET = 'ayse@ornek.com', 'mehmet@ornek.com'


class ClockCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'accounts.sqlite3'
        self.now = datetime(2026, 12, 26, 14, 0, tzinfo=timezone.utc)

    def clock(self):
        return self.now

    def opened(self, store_type, **options):
        store = store_type(self.path, clock=self.clock, **options)
        self.addCleanup(store.close)
        return store

    def rows(self, query):
        db = sqlite3.connect(self.path)
        try:
            return db.execute(query).fetchall()
        finally:
            db.close()


class LoginCodeTests(ClockCase):
    def setUp(self):
        super().setUp()
        self.codes = self.opened(LoginCodeStore)

    @staticmethod
    def other(code):
        return f'{(int(code) + 1) % 1_000_000:06d}'

    def test_right_code_works_once(self):
        code = self.codes.create(AYSE)
        self.assertRegex(code, r'^\d{6}$')
        self.assertEqual(self.codes.check(' Ayse@Ornek.com ', f' {code} '), 'ok')
        self.assertEqual(self.codes.check(AYSE, code), 'expired')
        self.assertEqual(self.rows('SELECT * FROM login_codes'), [])

    def test_code_itself_is_not_stored(self):
        code = self.codes.create(AYSE)
        self.assertNotIn(code, [row[0] for row in self.rows('SELECT code_hash FROM login_codes')])

    def test_code_ends_after_ten_minutes(self):
        code = self.codes.create(AYSE)
        self.now += timedelta(minutes=10)
        self.assertEqual(self.codes.check(AYSE, code), 'expired')

    def test_fifth_wrong_try_cancels_the_right_code_too(self):
        code = self.codes.create(AYSE)
        results = [self.codes.check(AYSE, self.other(code)) for _ in range(5)]
        self.assertEqual(results, ['wrong'] * 4 + ['expired'])
        self.assertEqual(self.codes.check(AYSE, code), 'expired')

    def test_four_wrong_tries_still_allow_the_right_code(self):
        code = self.codes.create(AYSE)
        for _ in range(4):
            self.codes.check(AYSE, self.other(code))
        self.assertEqual(self.codes.check(AYSE, code), 'ok')

    def test_text_that_is_not_six_digits_does_not_use_up_a_try(self):
        code = self.codes.create(AYSE)
        for text in ('', '12345', '1234567', 'abcdef', '١٢٣٤٥٦', None) * 2:
            self.assertEqual(self.codes.check(AYSE, text), 'wrong')
        self.assertEqual(self.codes.check(AYSE, code), 'ok')

    def test_only_the_latest_code_is_valid(self):
        first = self.codes.create(AYSE)
        self.now += timedelta(seconds=60)
        second = self.codes.create(AYSE)
        if first != second:
            self.assertEqual(self.codes.check(AYSE, first), 'wrong')
        self.assertEqual(self.codes.check(AYSE, second), 'ok')

    def test_code_of_another_email_does_not_work(self):
        code = self.codes.create(AYSE)
        self.assertEqual(self.codes.check(MEHMET, code), 'expired')

    def test_new_code_must_wait_sixty_seconds(self):
        self.codes.create(AYSE)
        self.now += timedelta(seconds=59)
        with self.assertRaises(CodeLimitReached) as caught:
            self.codes.create(AYSE)
        self.assertEqual(caught.exception.retry_at, self.now + timedelta(seconds=1))
        self.codes.create(MEHMET)
        self.now += timedelta(seconds=1)
        self.codes.create(AYSE)

    def test_five_codes_an_hour_and_ten_a_day(self):
        start = self.now
        for hour in (0, 1):
            self.now = start + timedelta(hours=hour)
            for _ in range(5):
                self.codes.create(AYSE)
                self.now += timedelta(minutes=2)
            with self.assertRaises(CodeLimitReached):
                self.codes.create(AYSE)
        self.now = start + timedelta(hours=23)
        with self.assertRaises(CodeLimitReached) as caught:
            self.codes.create(AYSE)
        self.assertEqual(caught.exception.retry_at, start + timedelta(hours=24))
        self.now = start + timedelta(hours=24)
        self.codes.create(AYSE)

    def test_old_rows_are_pruned(self):
        self.codes.create(AYSE)
        self.now += timedelta(hours=24)
        self.codes.prune()
        self.assertEqual(self.rows('SELECT * FROM login_codes'), [])


class SellerSessionTests(ClockCase):
    def setUp(self):
        super().setUp()
        sellers = self.opened(SellerStore)
        self.ayse, self.mehmet = sellers.log_in(AYSE), sellers.log_in(MEHMET)
        self.sessions = self.opened(SessionStore)

    def token(self, seller=None):
        return self.sessions.issue(seller).access_token

    def seller_of(self, token):
        return self.sessions.authenticate(token).seller_id

    def test_token_finds_its_seller_and_guest_has_none(self):
        self.assertEqual(self.seller_of(self.token(self.ayse)), self.ayse)
        self.assertEqual(self.seller_of(self.token(self.mehmet)), self.mehmet)
        self.assertIsNone(self.seller_of(self.token()))

    def test_log_out_everywhere_only_ends_that_sellers_sessions(self):
        phone, computer = self.token(self.ayse), self.token(self.ayse)
        others = [self.token(self.mehmet), self.token()]
        self.sessions.revoke_all(self.ayse)
        for token in (phone, computer):
            with self.assertRaises(AuthenticationRequired):
                self.sessions.authenticate(token)
        self.assertEqual([self.seller_of(token) for token in others], [self.mehmet, None])

    def test_each_visit_restarts_the_thirty_days(self):
        token = self.token(self.ayse)
        for _ in range(3):
            self.now += timedelta(days=29)
            self.assertEqual(self.seller_of(token), self.ayse)
        self.now += timedelta(days=30)
        with self.assertRaises(AuthenticationRequired):
            self.sessions.authenticate(token)

    def test_guest_session_is_not_extended(self):
        token = self.token()
        self.now += timedelta(hours=23)
        self.sessions.authenticate(token)
        self.now += timedelta(hours=1)
        with self.assertRaises(AuthenticationRequired):
            self.sessions.authenticate(token)

    def test_unknown_seller_is_rejected(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.sessions.issue(99)


class OldStoreTests(ClockCase):
    def test_store_made_before_the_seller_column_still_opens(self):
        db = sqlite3.connect(self.path)
        db.execute('CREATE TABLE sessions (id TEXT PRIMARY KEY, digest TEXT UNIQUE NOT NULL, expires TEXT NOT NULL, '
                   'revoked INTEGER NOT NULL DEFAULT 0)')
        db.execute("INSERT INTO sessions(id,digest,expires) VALUES ('s1','d','2026-12-27T00:00:00+00:00')")
        db.commit()
        db.close()
        self.assertTrue(self.opened(SessionStore).is_active('s1'))
        self.assertEqual(self.rows('SELECT id, seller_id FROM sessions'), [('s1', None)])
        self.opened(SessionStore)


if __name__ == '__main__':
    unittest.main()
