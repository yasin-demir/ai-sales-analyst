"""Satıcının girdiği alış fiyatlarını geçerli oldukları günle tutar ve bir satış günü için doğru fiyatı seçer."""
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
import sqlite3
from threading import RLock

from .sellers import CREATE_SELLERS


# Fiyat kuruş olarak tam sayı tutulur: 249,90 TL = 24990. Böylece ondalık yuvarlama hatası oluşmaz.
CREATE_PRICES = '''
CREATE TABLE IF NOT EXISTS purchase_prices (
    seller_id    INTEGER NOT NULL REFERENCES sellers (seller_id),
    barcode      TEXT NOT NULL,
    price_kurus  INTEGER NOT NULL CHECK (price_kurus > 0),
    valid_from   TEXT NOT NULL,
    PRIMARY KEY (seller_id, barcode, valid_from)
)
'''

# Adım 1: satış gününde başlamış fiyatların en yenisi.
LATEST_STARTED_PRICE = '''
SELECT price_kurus, valid_from
FROM purchase_prices
WHERE seller_id = ?
  AND barcode = ?
  AND valid_from <= ?
ORDER BY valid_from DESC
LIMIT 1
'''

# Adım 2: satış ilk fiyattan önceyse ürünün ilk fiyatı.
FIRST_PRICE = '''
SELECT price_kurus, valid_from
FROM purchase_prices
WHERE seller_id = ?
  AND barcode = ?
ORDER BY valid_from ASC
LIMIT 1
'''

# Aynı gün için ikinci kez fiyat girilirse yeni satır açma, o günün fiyatını düzelt.
SAVE_PRICE = '''
INSERT INTO purchase_prices (seller_id, barcode, price_kurus, valid_from)
VALUES (?, ?, ?, ?)
ON CONFLICT (seller_id, barcode, valid_from) DO UPDATE SET price_kurus = excluded.price_kurus
'''


@dataclass(frozen=True)
class PurchasePrice:
    amount: Decimal
    valid_from: date
    # Satış bu fiyattan önceyse True: gerçek alış fiyatı farklı olabilir, ekranda söylenmeli.
    assumed: bool


# TL tutarını kuruşa çevir; sıfırı, eksiyi ve kuruştan küçük parçaları reddet.
def _to_kurus(amount):
    if isinstance(amount, (bool, float)):
        raise ValueError('Price must be a Decimal, an integer or text.')
    try:
        amount = Decimal(amount)
        kurus = amount * 100
        valid = kurus > 0 and kurus == kurus.to_integral_value() and amount < 1_000_000_000
    except (InvalidOperation, TypeError, ValueError):
        valid = False
    if not valid:
        raise ValueError('Price must be positive with at most two decimals.')
    return int(kurus)


# Barkodu yazı olarak tut ki baştaki sıfırlar kaybolmasın.
def _clean_barcode(barcode):
    if not isinstance(barcode, str) or not barcode.strip():
        raise ValueError('Barcode must be non-empty text.')
    return barcode.strip()


# Günü yıl-ay-gün yazısına çevir; bu yazının sırası takvim sırasıyla aynıdır.
def _day_text(day):
    if not isinstance(day, date) or isinstance(day, datetime):
        raise ValueError('Day must be a date without a time.')
    return day.isoformat()


class PurchasePriceStore:
    # Satıcılarla aynı veritabanı dosyasını aç; tablolar yoksa oluştur.
    def __init__(self, path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False)
        # SQLite yabancı anahtarı ancak bu ayar açıksa denetler.
        self._db.execute('PRAGMA foreign_keys = ON')
        self._db.execute(CREATE_SELLERS)
        self._db.execute(CREATE_PRICES)
        self._db.commit()
        self._lock = RLock()

    # Bir ürünün alış fiyatını, geçerli olduğu günle kaydet. Eski günlerin fiyatları durur.
    def save(self, seller_id, barcode, amount, valid_from):
        values = (seller_id, _clean_barcode(barcode), _to_kurus(amount), _day_text(valid_from))
        with self._lock, self._db:
            self._db.execute(SAVE_PRICE, values)

    # Satış günü için kullanılacak fiyatı seç. Ürüne hiç fiyat girilmemişse None döner; çağıran 0 saymaz, satıcıya sorar.
    def price_on(self, seller_id, barcode, sale_day):
        barcode, day = _clean_barcode(barcode), _day_text(sale_day)
        with self._lock:
            row = self._db.execute(LATEST_STARTED_PRICE, (seller_id, barcode, day)).fetchone()
            assumed = row is None
            if assumed:
                row = self._db.execute(FIRST_PRICE, (seller_id, barcode)).fetchone()
        if row is None:
            return None
        return PurchasePrice(Decimal(row[0]) / 100, date.fromisoformat(row[1]), assumed)

    # Açık veritabanı bağlantısını kapat.
    def close(self):
        with self._lock:
            self._db.close()
