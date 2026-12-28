"""E-postayla girişin tek kullanımlık kodlarını tutar; kodun kendisi değil yalnızca izi (hash) saklanır."""
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
from pathlib import Path
import secrets
import sqlite3
from threading import RLock
from typing import Literal

from .clock import utc_now
from .sellers import normalize_email


# Sınırlar kullanıcıyla kararlaştırıldı (26 Aralık 2026).
CODE_LIFE = timedelta(minutes=10)
MAX_WRONG = 5
WAIT_BETWEEN = timedelta(seconds=60)
# (süre, o sürede bir e-postaya gönderilebilecek en fazla kod)
SEND_LIMITS = ((timedelta(hours=1), 5), (timedelta(hours=24), 10))
KEEP = timedelta(hours=24)

# Her kod ayrı satırdır ki gönderilenler sayılabilsin.
CREATE_LOGIN_CODES = '''
CREATE TABLE IF NOT EXISTS login_codes (
    email          TEXT NOT NULL,
    sent_at        TEXT NOT NULL,
    code_hash      TEXT NOT NULL,
    expires_at     TEXT NOT NULL,
    wrong_attempts INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (email, sent_at)
)
'''

LATEST_CODE = '''
SELECT sent_at, code_hash, expires_at, wrong_attempts
FROM login_codes
WHERE email = ?
ORDER BY sent_at DESC
LIMIT 1
'''


class CodeLimitReached(Exception):
    """Bu e-postaya şimdi yeni kod gönderilemez; `retry_at` en erken yeniden isteme anıdır."""
    def __init__(self, retry_at):
        super().__init__('Too many login codes were requested.')
        self.retry_at = retry_at


# Anı hep UTC ve aynı uzunlukta yaz; böylece yazı sırası zaman sırasıyla aynı olur.
def _moment(value):
    return value.astimezone(timezone.utc).isoformat(timespec='microseconds')


# Kodun izini çıkar. 6 hanenin yalnızca 1 milyon ihtimali var; hızlı bir iz (sha256) çalınırsa hepsi anında denenir.
# scrypt her denemeyi bilerek yavaşlatır, e-posta ve an da izi satıra özel yapar.
def _code_hash(email, sent_at, code):
    return hashlib.scrypt(code.encode('ascii'), salt=f'{email}|{sent_at}'.encode('ascii'), n=2**14, r=8, p=1).hex()


class LoginCodeStore:
    # Satıcılarla aynı veritabanı dosyasını aç; tablo yoksa oluştur.
    def __init__(self, path, *, clock=utc_now):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.execute(CREATE_LOGIN_CODES)
        self._db.commit()
        self._lock = RLock()
        self._clock = clock

    # Yeni kod üret, izini kaydet ve kodu e-postayla gönderilmek üzere döndür. Sınır dolduysa CodeLimitReached.
    def create(self, email):
        email, now = normalize_email(email), self._clock()
        with self._lock, self._db:
            self._db.execute('DELETE FROM login_codes WHERE sent_at <= ?', (_moment(now - KEEP),))
            self._check_limits(email, now)
            code, sent_at = f'{secrets.randbelow(1_000_000):06d}', _moment(now)
            self._db.execute('INSERT INTO login_codes (email, sent_at, code_hash, expires_at) VALUES (?, ?, ?, ?)',
                             (email, sent_at, _code_hash(email, sent_at, code), _moment(now + CODE_LIFE)))
        return code

    # Bekleme süresi, saatlik sınır ve günlük sınırdan en geç biteni bul; henüz bitmediyse yeni koda izin verme.
    def _check_limits(self, email, now):
        rows = self._db.execute('SELECT sent_at FROM login_codes WHERE email = ? ORDER BY sent_at DESC', (email,))
        sent = [datetime.fromisoformat(row[0]) for row in rows]
        waits = [sent[count - 1] + period for period, count in ((WAIT_BETWEEN, 1), *SEND_LIMITS) if len(sent) >= count]
        if waits and max(waits) > now:
            raise CodeLimitReached(max(waits))

    # Yazılan kodu e-postanın en son koduyla karşılaştır. 'wrong': yeniden denenebilir. 'expired': yeni kod gerekir.
    def check(self, email, code) -> Literal['ok', 'wrong', 'expired']:
        email = normalize_email(email)
        code = code.strip() if isinstance(code, str) else ''
        with self._lock, self._db:
            row = self._db.execute(LATEST_CODE, (email,)).fetchone()
            if row is None or datetime.fromisoformat(row[2]) <= self._clock() or row[3] >= MAX_WRONG:
                return 'expired'
            # Altı rakam olmayan yazı hiçbir kodu tutturamaz; satıcının hakkından düşülmez.
            if not (len(code) == 6 and code.isascii() and code.isdigit()):
                return 'wrong'
            if hmac.compare_digest(_code_hash(email, row[0], code), row[1]):
                self._db.execute('DELETE FROM login_codes WHERE email = ?', (email,))
                return 'ok'
            self._db.execute('UPDATE login_codes SET wrong_attempts = wrong_attempts + 1 WHERE email = ? AND sent_at = ?',
                             (email, row[0]))
            return 'expired' if row[3] + 1 >= MAX_WRONG else 'wrong'

    # 24 saati geçen satırları sil; kod istenmese de düzenli çağrılmalıdır.
    def prune(self):
        with self._lock, self._db:
            self._db.execute('DELETE FROM login_codes WHERE sent_at <= ?', (_moment(self._clock() - KEEP),))

    # Açık veritabanı bağlantısını kapat.
    def close(self):
        with self._lock:
            self._db.close()
