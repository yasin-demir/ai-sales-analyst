"""Satıcı hesaplarını kalıcı depoda tutar: satıcı no, e-posta ve son giriş. Başka kişisel bilgi saklanmaz."""
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
import sqlite3
from threading import RLock

from .clock import utc_now


# AUTOINCREMENT, silinen bir satıcının numarasının sonradan başkasına verilmesini engeller.
CREATE_SELLERS = '''
CREATE TABLE IF NOT EXISTS sellers (
    seller_id  INTEGER PRIMARY KEY AUTOINCREMENT,
    email      TEXT NOT NULL UNIQUE,
    last_login TEXT NOT NULL
)
'''


@dataclass(frozen=True)
class Seller:
    seller_id: int
    email: str = field(repr=False)
    last_login: datetime


# Aynı adresin farklı yazımları iki hesap açmasın diye boşlukları at ve harfleri küçült.
def normalize_email(email):
    if not isinstance(email, str):
        raise ValueError('A valid e-mail address is required.')
    email = email.strip().lower()
    name, _, domain = email.partition('@')
    if (not name or '@' in domain or '.' not in domain.strip('.') or not email.isascii()
            or any(char.isspace() for char in email) or len(email) > 254):
        raise ValueError('A valid e-mail address is required.')
    return email


class SellerStore:
    # Depoyu aç; satıcılar tablosu yoksa oluştur.
    def __init__(self, path, *, clock=utc_now):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.execute(CREATE_SELLERS)
        self._db.commit()
        self._lock = RLock()
        self._clock = clock

    # E-posta ilk kez geliyorsa hesap aç, kayıtlıysa son girişi yenile. Yalnızca e-posta kodu doğrulandıktan sonra çağrılır.
    def log_in(self, email):
        email = normalize_email(email)
        now = self._clock().isoformat()
        with self._lock, self._db:
            row = self._db.execute('SELECT seller_id FROM sellers WHERE email = ?', (email,)).fetchone()
            if row is None:
                return self._db.execute('INSERT INTO sellers (email, last_login) VALUES (?, ?)', (email, now)).lastrowid
            self._db.execute('UPDATE sellers SET last_login = ? WHERE seller_id = ?', (now, row[0]))
            return row[0]

    # Satıcıyı numarasıyla bul; yoksa None döndür.
    def get(self, seller_id):
        with self._lock:
            row = self._db.execute('SELECT seller_id, email, last_login FROM sellers WHERE seller_id = ?',
                                   (seller_id,)).fetchone()
        return None if row is None else Seller(row[0], row[1], datetime.fromisoformat(row[2]))

    # Açık veritabanı bağlantısını kapat.
    def close(self):
        with self._lock:
            self._db.close()
