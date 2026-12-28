"""Satıcının ürünlerini kalıcı depoda tutar: her ürünün yalnızca son hâli, satıcı no + barkod ile."""
from pathlib import Path
import sqlite3
from threading import RLock

import pandas as pd

from .sellers import CREATE_SELLERS
from .trendyol_products import PRODUCT_COLUMNS


# barcode, ürün listesindeki product_code sütunudur.
CREATE_PRODUCTS = '''
CREATE TABLE IF NOT EXISTS products (
    seller_id       INTEGER NOT NULL REFERENCES sellers (seller_id),
    barcode         TEXT NOT NULL,
    model_code      TEXT NOT NULL,
    name            TEXT NOT NULL,
    category        TEXT,
    brand           TEXT,
    color           TEXT,
    size            TEXT,
    dimension       TEXT,
    supplier_code   TEXT,
    vat_rate        REAL,
    commission_rate REAL,
    status          TEXT,
    PRIMARY KEY (seller_id, barcode)
)
'''

_COLUMNS = ('barcode', *PRODUCT_COLUMNS[1:])

# Ürün zaten varsa yeni satır açma, bilgilerini güncelle.
SAVE_PRODUCT = f'''
INSERT INTO products (seller_id, {', '.join(_COLUMNS)})
VALUES ({', '.join('?' * (len(_COLUMNS) + 1))})
ON CONFLICT (seller_id, barcode) DO UPDATE SET
    {', '.join(f'{name} = excluded.{name}' for name in _COLUMNS[1:])}
'''

LOAD_PRODUCTS = f'''
SELECT {', '.join(_COLUMNS)}
FROM products
WHERE seller_id = ?
ORDER BY barcode
'''


class SellerProductStore:
    # Satıcılarla aynı veritabanı dosyasını aç; tablolar yoksa oluştur.
    def __init__(self, path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.execute('PRAGMA foreign_keys = ON')
        self._db.execute(CREATE_SELLERS)
        self._db.execute(CREATE_PRODUCTS)
        self._db.commit()
        self._lock = RLock()

    # Yeni ürün listesini işle: olanı güncelle, yeniyi ekle. Listede artık olmayan ürün silinmez; eski satışların adı ondadır.
    def save(self, seller_id, products):
        rows = [(seller_id, *(None if pd.isna(value) else value for value in row))
                for row in products[list(PRODUCT_COLUMNS)].itertuples(index=False, name=None)]
        with self._lock, self._db:
            self._db.executemany(SAVE_PRODUCT, rows)

    # Yalnızca bu satıcının ürünlerini, ürün listesi okuyucusunun sütunlarıyla getir.
    def load(self, seller_id):
        with self._lock:
            rows = self._db.execute(LOAD_PRODUCTS, (seller_id,)).fetchall()
        return pd.DataFrame(rows, columns=list(PRODUCT_COLUMNS))

    # Açık veritabanı bağlantısını kapat.
    def close(self):
        with self._lock:
            self._db.close()
