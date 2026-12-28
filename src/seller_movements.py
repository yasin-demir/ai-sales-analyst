"""Satıcının ekstre hareketlerini kalıcı depoda tutar: ekstrenin her satırı tabloda bir satırdır."""
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
import sqlite3
from threading import RLock

import pandas as pd

from .sellers import CREATE_SELLERS
from .trendyol_statement import COLUMNS


# Birbirinin aynısı iki satır gerçek olabilir (aynı siparişte iki adet); satırı bu yüzden movement_id ayırır.
CREATE_MOVEMENTS = '''
CREATE TABLE IF NOT EXISTS movements (
    movement_id  INTEGER PRIMARY KEY AUTOINCREMENT,
    seller_id    INTEGER NOT NULL REFERENCES sellers (seller_id),
    date         TEXT NOT NULL,
    platform     TEXT NOT NULL,
    kind         TEXT NOT NULL,
    fee_type     TEXT,
    amount_kurus INTEGER NOT NULL,
    order_id     TEXT,
    barcode      TEXT,
    order_date   TEXT,
    source_label TEXT NOT NULL,
    due_date     TEXT,
    description  TEXT
)
'''

# Satıcının belli tarihlerdeki satırları bütün tablo taranmadan bulunsun.
CREATE_INDEX = 'CREATE INDEX IF NOT EXISTS movements_by_seller_and_day ON movements (seller_id, platform, date)'

_COLUMNS = ('date', 'platform', 'kind', 'fee_type', 'amount_kurus', 'order_id', 'barcode', 'order_date',
            'source_label', 'due_date', 'description')
_DAYS = ('date', 'order_date', 'due_date')

DELETE_PERIOD = '''
DELETE FROM movements
WHERE seller_id = ?
  AND platform = ?
  AND date BETWEEN ? AND ?
'''

ADD_MOVEMENT = f'''
INSERT INTO movements (seller_id, {', '.join(_COLUMNS)})
VALUES ({', '.join('?' * (len(_COLUMNS) + 1))})
'''

LOAD_MOVEMENTS = f'''
SELECT {', '.join(_COLUMNS)}
FROM movements
WHERE seller_id = ?
ORDER BY date, movement_id
'''


# Tablo hücresini veritabanına yazılacak hâle getir: tutar kuruş, gün yıl-ay-gün yazısı, boş hücre None.
def _cell(name, value):
    if pd.isna(value):
        return None
    if name == 'amount':
        return int((Decimal(str(value)) * 100).to_integral_value(ROUND_HALF_UP))
    return value.date().isoformat() if name in _DAYS else value


class SellerMovementStore:
    # Satıcılarla aynı veritabanı dosyasını aç; tablolar yoksa oluştur.
    def __init__(self, path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.execute('PRAGMA foreign_keys = ON')
        self._db.execute(CREATE_SELLERS)
        self._db.execute(CREATE_MOVEMENTS)
        self._db.execute(CREATE_INDEX)
        self._db.commit()
        self._lock = RLock()

    # Yeni ekstrenin ilk ve son hareketi arasındaki eski satırları sil, yenilerini ekle. Öteki tarihlere dokunulmaz.
    def replace_period(self, seller_id, movements):
        if movements.empty or movements['date'].isna().any() or movements['platform'].nunique(dropna=False) != 1:
            raise ValueError('Movements must be non-empty, dated and from one platform.')
        rows = [(seller_id, *(_cell(name, value) for name, value in zip(COLUMNS, row)))
                for row in movements[list(COLUMNS)].itertuples(index=False, name=None)]
        first, last = (_cell('date', movements['date'].agg(edge)) for edge in ('min', 'max'))
        # Tek işlem (transaction): ekleme yarıda kalırsa silme de geri alınır.
        with self._lock, self._db:
            self._db.execute(DELETE_PERIOD, (seller_id, movements['platform'].iloc[0], first, last))
            self._db.executemany(ADD_MOVEMENT, rows)

    # Yalnızca bu satıcının hareketlerini, ekstre okuyucusunun sütunlarıyla getir.
    def load(self, seller_id):
        with self._lock:
            rows = self._db.execute(LOAD_MOVEMENTS, (seller_id,)).fetchall()
        frame = pd.DataFrame(rows, columns=list(COLUMNS))
        frame['amount'] = frame['amount'].astype('int64') / 100
        for name in _DAYS:
            frame[name] = pd.to_datetime(frame[name])
        return frame

    # Açık veritabanı bağlantısını kapat.
    def close(self):
        with self._lock:
            self._db.close()
