"""Trendyol ekstresinden para ölçülerinin tablosu (B8, parça 2): eline geçen para, komisyon, kargo, indirim, stopaj,
mağaza geneli kesintiler.

Satış tablosundan ayrı bir tablodur, çünkü tarih esası farklıdır (karar 14 Aralık): "ne sattım" sipariş gününe,
"elime ne geçti" İşlem Tarihi'ne yazılır; ikisi tek cevapta karışmaz. Bir de mağaza geneli kesintilerin (platform
hizmet, reklam, ceza, uluslararası, stopaj) ürünü yoktur; satış tablosunun bir satırına yazılamazlar.

İki düzey satır:
  Düzey = 'mağaza'  ekstrenin her hareketi (banka ödemeleri hariç), kalemiyle. Mağaza toplamları buradan: kesin.
  Düzey = 'ürün'    product_money'nin ürün satırları (satış, iade, indirim, komisyon, kargo, iade kargosu); bir kısmı
                    tahmini. Ürün ve kategori sıralamaları buradan.
Sütunlar: Tarih (İşlem Tarihi), Kalem, Tutar (eksi = çıkan), Düzey, Barkod, Ürün, Kategori, Tahmini, Tanınmayan
(mağaza satırının Fiş Türü tabloda yok), Adet (ürünün satış ve iade satırları), Satış Günü (iade satırında o satışın
İşlem Tarihi; satış ekstrede yoksa boş).
Ürün ve Kategori satış tablosuyla aynı kuralla yazılır: filtreler iki tabloda aynı adları bulur.
"""
from pathlib import Path

import pandas as pd

from .trendyol_money import _item_keys, product_money
from .trendyol_sales_table import HEADERS, NOT_LISTED, _quantities
from .trendyol_statement import is_unknown

STORE, PRODUCT = 'mağaza', 'ürün'
COLUMNS = {'date': 'Tarih', 'item': 'Kalem', 'amount': 'Tutar', 'level': 'Düzey', 'product_id': HEADERS['product_id'],
           'product': HEADERS['product'], 'category': HEADERS['category'], 'estimated': 'Tahmini',
           'unknown': 'Tanınmayan', 'quantity': 'Adet', 'sale_date': 'Satış Günü'}


def _sale_dates(rows):
    """İade hareketi → aynı sipariş ve barkodun ilk satış hareketinin İşlem Tarihi."""
    key = ['order_id', 'product_code']
    known = rows[rows['order_id'].notna() & rows['product_code'].notna()]
    first = known[known['kind'] == 'sale'].groupby(key)['date'].min().rename('sale_date')
    return known[known['kind'] == 'return'].join(first, on=key)['sale_date']


def build_money_table(movements, products=None, order_lines=None):
    """Hareketlerden para tablosu (DataFrame). Banka ödemeleri hesaba girmez (trendyol_money ile aynı kural)."""
    keys = _item_keys(movements)
    counted = keys != 'payout'
    store = pd.DataFrame({'date': movements.loc[counted, 'date'], 'item': keys[counted],
                          'amount': movements.loc[counted, 'amount'], 'level': STORE,
                          'product_id': movements.loc[counted, 'product_code'], 'estimated': False,
                          'unknown': is_unknown(movements)[counted]})

    lines = product_money(movements, order_lines).lines
    product = pd.DataFrame({'date': lines['date'], 'item': lines['item'], 'amount': lines['amount'],
                            'level': PRODUCT, 'product_id': lines['group'], 'estimated': lines['estimated'],
                            'unknown': False})
    rows = movements[movements['kind'].isin(['sale', 'return'])]
    product['quantity'] = _quantities(rows, order_lines).abs().reindex(lines['source']).to_numpy()
    product['sale_date'] = _sale_dates(rows).reindex(lines['source']).to_numpy()

    frame = pd.concat([store, product], ignore_index=True)
    names = pd.Series(pd.NA, index=frame.index, dtype=object)
    categories = pd.Series(pd.NA, index=frame.index, dtype=object)
    if products is not None and not products.empty:
        lookup = products.drop_duplicates('product_code').set_index('product_code')
        names = frame['product_id'].map(lookup['name'])
        categories = frame['product_id'].map(lookup['category'])
    has_code = frame['product_id'].notna()
    frame['product'] = names.fillna(frame['product_id']).where(has_code)
    frame['category'] = categories.fillna(NOT_LISTED).where(has_code)
    frame['date'] = pd.to_datetime(frame['date']).dt.strftime('%Y-%m-%d')
    frame['sale_date'] = pd.to_datetime(frame['sale_date']).dt.strftime('%Y-%m-%d')
    frame['amount'] = frame['amount'].astype(float).round(2)
    frame['estimated'] = frame['estimated'].astype(bool)
    frame['unknown'] = frame['unknown'].astype(bool)
    frame = frame.sort_values(['date', 'level'], kind='stable').reset_index(drop=True)
    return frame[list(COLUMNS)].rename(columns=COLUMNS)


def write_money_table(frame, path):
    """Tabloyu CSV olarak yaz (satış tablosuyla aynı biçim: UTF-8, virgül, nokta ondalık)."""
    path = Path(path)
    frame.to_csv(path, index=False, encoding='utf-8-sig')
    return path


def read_money_table(path):
    """Yazılmış tabloyu iç adlarla geri oku: date (Timestamp), item, amount, level, product_id, product, category,
    estimated, unknown (sütun yoksa hepsi False), quantity, sale_date (sütun yoksa hepsi boş)."""
    frame = pd.read_csv(path, encoding='utf-8-sig', dtype={COLUMNS['product_id']: str})
    frame = frame.rename(columns={header: name for name, header in COLUMNS.items()})
    frame['date'] = pd.to_datetime(frame['date'], format='%Y-%m-%d')
    frame['estimated'] = frame['estimated'].astype(bool)
    frame['unknown'] = frame['unknown'].astype(bool) if 'unknown' in frame else False
    frame['quantity'] = frame['quantity'].astype(float) if 'quantity' in frame else float('nan')
    frame['sale_date'] = pd.to_datetime(frame['sale_date'] if 'sale_date' in frame else pd.NaT)
    return frame
