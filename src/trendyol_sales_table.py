"""Trendyol ekstresini soru motorunun okuduğu satış tablosuna çevirir (B8, parça 1).

Soru motoru (sales_tools) bir dosya yolu ve ImportConfig ile çalışır; her satırı bir satış olan bir tablo okur. Bu modül
ekstre hareketlerinden (ve varsa ürün listesi ile sipariş dosyasından) o tabloyu, onun ayarını ve iade kuralını üretir.
Motorun kodu değişmez: dönem, karşılaştırma, sıralama, aylık seyir ve filtreler Trendyol verisinde de çalışır.

Bir satır = ekstrenin bir Satış ya da İade hareketi:
  Tarih          Sipariş Tarihi (karar 14 Aralık: "ne sattım" panel gibi sipariş gününe yazılır). İade satırı da
                 satışın sipariş gününe yazılır: o dönemin net satışı ve iade oranı aynı siparişler üzerinden hesaplanır.
                 Sipariş Tarihi boşsa İşlem Tarihi.
  Sipariş No     ekstredeki sipariş numarası
  Barkod         ürün kimliği
  Ürün           ürün listesindeki ad; listede yoksa barkod (uydurma ad yazılmaz)
  Kategori       ürün listesindeki kategori; listede yoksa NOT_LISTED
  Satış          TL; iade eksi (iade kuralı: negative_sales)
  Adet           sipariş dosyasında karşılığı varsa onun Adet'i, yoksa 1 (ekstre her adede bir satır yazar); iade eksi
  İade Tarihi    iade satırında İşlem Tarihi: "bu ay gelen iadeler" ve aylık iade seyri bu güne göre sayılır
                 (iade kuralının date_column'u)

Bu tabloda olmayanlar (parça 2'nin işi): komisyon, kargo, indirim, eline geçen para, kâr. Kupon ve indirim satırları
satış tutarından düşülmez; ciro ekstredeki Satış tutarıdır.
"""
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from .importing import ImportConfig


NOT_LISTED = 'Ürün listesinde yok'
HEADERS = {'date': 'Tarih', 'order_id': 'Sipariş No', 'product_id': 'Barkod', 'product': 'Ürün',
           'category': 'Kategori', 'sales': 'Satış', 'quantity': 'Adet'}
RETURN_DATE = 'İade Tarihi'
# İade satırı eksi tutarlı; "bu ay gelen iadeler" iade gününe (İade Tarihi), iade oranı satırın sipariş gününe göre.
RETURNS_RULE = {'method': 'negative_sales', 'date_column': RETURN_DATE}


@dataclass
class SalesTable:
    frame: pd.DataFrame
    config: ImportConfig
    returns_rule: dict
    # Kullanıcıya söylenecek eksikler: ('not_listed', barkod sayısı).
    notes: list = field(default_factory=list)


def sales_config():
    """Yazılan satış tablosunun ayarı; her tabloda aynı, bu yüzden dosyayla birlikte saklanması gerekmez."""
    return ImportConfig(mapping=dict(HEADERS), mapping_reviewed=True, date_format='%Y-%m-%d', currency='TRY',
                        allow_returns=True)


def _quantities(rows, order_lines):
    """Her satırın adedi; iade eksi.

    Sipariş dosyasında karşılığı olan satır adedini oradan alır. Olmayan satır 1 adet sayılır: ekstre her satılan
    adede bir Satış, her iade edilen adede bir İade satırı yazar (panelle Ocak–Eylül 2026 her ay karşılaştırıldı).
    """
    one_each = pd.Series(1.0, index=rows.index).where(rows['kind'] == 'sale', -1.0)
    if order_lines is None or order_lines.empty:
        return one_each
    key = ['order_id', 'product_code']
    per_key = order_lines.groupby(key)[['quantity', 'billed_amount']].sum(min_count=1)
    joined = rows.join(per_key.add_suffix('_order'), on=key)
    sale = rows['kind'] == 'sale'
    # Aynı siparişte aynı barkodun birden çok Satış satırı olabilir: adet tutar payıyla bölünür.
    sold = rows['amount'].where(sale, 0.0).groupby([rows[name] for name in key], dropna=False).transform('sum')
    base = joined['billed_amount_order'].where(joined['billed_amount_order'] > 0, sold)
    share = (rows['amount'] / sold).where(sale, rows['amount'].abs() / base).clip(upper=1.0)
    quantity = (joined['quantity_order'] * share).round()
    # Kısmi iade 0'a yuvarlanmasın: tutarı olan satırın en az 1 adedi vardır.
    quantity = quantity.where(~(quantity == 0) | (rows['amount'] == 0), 1.0)
    return quantity.where(sale, -quantity).fillna(one_each)


def build_sales_table(movements, products=None, order_lines=None):
    """Hareketlerden motorun satış tablosu, ayarı ve iade kuralı.

    `movements` read_statement'ın ortak biçimi; `products` read_products'ın tablosu; `order_lines` read_orders'ın
    satırları. Ürün listesi ve sipariş dosyası isteğe bağlıdır.
    """
    rows = movements[movements['kind'].isin(['sale', 'return'])].copy()
    if rows.empty:
        raise ValueError('Ekstrede satış ya da iade satırı yok.')
    notes = []

    names = pd.Series(pd.NA, index=rows.index, dtype=object)
    categories = pd.Series(pd.NA, index=rows.index, dtype=object)
    if products is not None and not products.empty:
        lookup = products.drop_duplicates('product_code').set_index('product_code')
        names = rows['product_code'].map(lookup['name'])
        categories = rows['product_code'].map(lookup['category'])
    unlisted = rows.loc[names.isna(), 'product_code'].dropna().nunique()
    if unlisted:
        notes.append(('not_listed', int(unlisted)))

    order_day = rows['order_date'].fillna(rows['date'])
    frame = pd.DataFrame({
        HEADERS['date']: order_day.dt.strftime('%Y-%m-%d'),
        HEADERS['order_id']: rows['order_id'],
        HEADERS['product_id']: rows['product_code'],
        HEADERS['product']: names.fillna(rows['product_code']),
        HEADERS['category']: categories.fillna(NOT_LISTED),
        HEADERS['sales']: rows['amount'].round(2),
    })
    frame[HEADERS['quantity']] = _quantities(rows, order_lines).astype(int)
    frame[RETURN_DATE] = rows['date'].dt.strftime('%Y-%m-%d').where(rows['kind'] == 'return')
    frame = frame.sort_values([HEADERS['date'], HEADERS['order_id']], kind='stable').reset_index(drop=True)

    return SalesTable(frame=frame, config=sales_config(), returns_rule=dict(RETURNS_RULE), notes=notes)


def write_sales_table(table, path):
    """Tabloyu motorun okuyacağı CSV olarak yaz (UTF-8, virgül, nokta ondalık)."""
    path = Path(path)
    table.frame.to_csv(path, index=False, encoding='utf-8-sig')
    return path
