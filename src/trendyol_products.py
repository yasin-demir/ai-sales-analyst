"""Trendyol Ürün Listesi okuyucusu (Ürünler → Excel ile İndir → Ürün Listesi) ve ekstreyle barkod eşleşmesi.

Ortak biçim `products` (bir satır = bir barkod, yani bir varyant):
  product_code     barkod (ekstrenin product_code'u ile eşleşir)
  model_code       Model Kodu: aynı ürünün varyantlarını toplar (maliyet model başına sorulur)
  name, category, brand
  color, size, dimension   varyantı ayıran özellikler (Ürün Rengi, Beden, Boyut/Ebat)
  supplier_code    Tedarikçi Stok Kodu: satıcının kendi kodu (maliyet Excel'i yapıştırılırken eşlenir)
  vat_rate         KDV oranı, yüzde (20 = %20)
  commission_rate  bugünkü komisyon oranı, yüzde. Geçmişte uygulanan oran değildir: sipariş dosyasındaki oranlar
                   kampanyalarla farklı olabilir.
  status           panelin durum metni olduğu gibi (ör. 'Ürün arşivlendi'); boş = sorun yok

Barkod, Model Kodu ve Ürün Adı zorunludur; diğer sütunlar yoksa boş kalır (başka kategorilerde dosya farklı olabilir).
"""
from dataclasses import dataclass, field

import pandas as pd

from .excel_sheets import SheetError, find_sheet, optional_columns, text


PRODUCT_COLUMNS = ('product_code', 'model_code', 'name', 'category', 'brand', 'color', 'size', 'dimension',
                   'supplier_code', 'vat_rate', 'commission_rate', 'status')
REQUIRED = {'product_code': 'Barkod', 'model_code': 'Model Kodu', 'name': 'Ürün Adı'}
OPTIONAL = {'category': 'Kategori İsmi', 'brand': 'Marka', 'color': 'Ürün Rengi', 'size': 'Beden',
            'dimension': 'Boyut/Ebat', 'supplier_code': 'Tedarikçi Stok Kodu', 'vat_rate': 'KDV Oranı',
            'commission_rate': 'Komisyon Oranı', 'status': 'Durum'}
RATES = ('vat_rate', 'commission_rate')
# Ekstreye eklenen ürün sütunları.
ATTACHED = ('model_code', 'name', 'category')


class ProductListError(SheetError):
    """Dosya Trendyol Ürün Listesi olarak okunamadı; mesaj kullanıcıya gösterilir."""


@dataclass
class ProductList:
    products: pd.DataFrame
    sheet: str
    # Aynı barkod birden çok satırda geçtiyse (ilk satır kullanıldı).
    duplicate_codes: list = field(default_factory=list)


@dataclass
class ProductMatch:
    movements: pd.DataFrame       # ekstre hareketleri + model_code, name, category
    unmatched: pd.DataFrame       # ürün listesinde olmayan barkodlar: product_code, rows, sales, last_day
    matched_sales_share: float    # satış tutarının ürün listesiyle eşleşen payı (0–1)


def _rate(value, row_number, header):
    """'21.5', '21,5', 21.5, '%20' → 21.5 / 20.0; boş → None. 0–100 dışı hata."""
    cell = text(value)
    if cell is None:
        return None
    cleaned = cell.replace('%', '').replace(',', '.').strip()
    try:
        rate = float(cleaned)
    except ValueError:
        raise ProductListError(f"{row_number}. satırdaki '{header}' değeri oran değil: {value!r}") from None
    if not 0 <= rate <= 100:
        raise ProductListError(f"{row_number}. satırdaki '{header}' değeri 0–100 arasında değil: {value!r}")
    return rate


def read_products(path):
    """Trendyol Ürün Listesi (.xlsx) → ProductList (barkod başına bir satır)."""
    try:
        sheet_name, raw, header_index, columns = find_sheet(path, list(REQUIRED.values()), 'Ürünler',
                                                            'Trendyol Ürün Listesi')
    except SheetError as error:
        raise ProductListError(str(error)) from None
    columns.update(optional_columns(raw, header_index, OPTIONAL.values()))
    position = {name: columns.get(header) for name, header in {**REQUIRED, **OPTIONAL}.items()}

    rows, seen, duplicates = [], set(), []
    for row_number, values in enumerate(raw.iloc[header_index + 1:].itertuples(index=False),
                                        start=header_index + 2):
        cells = {name: (values[index] if index is not None else None) for name, index in position.items()}
        code = text(cells['product_code'])
        if code is None:
            if any(text(value) for value in values):
                raise ProductListError(f"{row_number}. satırda 'Barkod' boş.")
            continue
        if code in seen:
            if code not in duplicates:
                duplicates.append(code)
            continue
        seen.add(code)
        for name in ('model_code', 'name'):
            if text(cells[name]) is None:
                raise ProductListError(f"{row_number}. satırda '{REQUIRED[name]}' boş (barkod {code}).")
        row = {name: text(cells[name]) for name in PRODUCT_COLUMNS if name not in RATES}
        row.update({name: _rate(cells[name], row_number, OPTIONAL[name]) for name in RATES})
        rows.append(row)
    if not rows:
        raise ProductListError('Ürün listesinde hiç ürün satırı yok.')
    products = pd.DataFrame(rows, columns=list(PRODUCT_COLUMNS))
    return ProductList(products=products, sheet=sheet_name, duplicate_codes=duplicates)


def attach_products(movements, products):
    """Ekstre hareketlerine barkodla model, ad ve kategori ekle; eşleşmeyen barkodları raporla.

    Barkodu olmayan satırlar (kesinti, vergi, ödeme) eşleşme dışıdır ve ürün sütunları boş kalır.
    """
    lookup = products.set_index('product_code')[list(ATTACHED)]
    joined = movements.join(lookup, on='product_code')
    keyed = joined[joined['product_code'].notna()]
    missing = keyed[keyed['model_code'].isna()]
    sales = keyed[keyed['kind'] == 'sale']
    unmatched = (missing.groupby('product_code')
                 .agg(rows=('amount', 'size'),
                      sales=('amount', lambda amounts: amounts[missing.loc[amounts.index, 'kind'] == 'sale'].sum()),
                      last_day=('date', 'max'))
                 .reset_index().sort_values('sales', ascending=False, ignore_index=True))
    total = sales['amount'].sum()
    share = float(sales.loc[sales['model_code'].notna(), 'amount'].sum() / total) if total else 1.0
    return ProductMatch(movements=joined, unmatched=unmatched, matched_sales_share=share)


# Varyantı ayıran özellikler. Boyut/Ebat (ölçü, kapasite, paket adedi) maliyeti değiştirir; beden ve renk çoğunlukla
# değiştirmez (karar 14 Aralık, D11).
VARIANT_COLUMNS = ('color', 'size', 'dimension')
COST_CHANGING = ('dimension',)


def cost_question_defaults(products):
    """Model başına maliyet sorusunun varsayılanı: "Bütün çeşitleri aynı fiyata alıyorum" seçili mi?

    Satır = Model Kodu; sütunlar: variants (barkod sayısı), varies (çeşitleri ayıran özellikler, ör.
    ('size', 'dimension')), same_price (varsayılan seçim). Satıcı ekranda değiştirebilir. Boş hücre de bir değer
    sayılır: bir çeşitte Boyut/Ebat dolu, ötekinde boşsa çeşitler boyutla ayrılıyor demektir.
    """
    filled = products[['model_code', *VARIANT_COLUMNS]].fillna('')
    grouped = filled.groupby('model_code', sort=False)
    distinct = grouped[list(VARIANT_COLUMNS)].nunique()
    table = pd.DataFrame({'variants': grouped.size()})
    table['varies'] = [tuple(column for column in VARIANT_COLUMNS if counts[column] > 1)
                       for _, counts in distinct.iterrows()]
    table['same_price'] = [not any(column in varies for column in COST_CHANGING) for varies in table['varies']]
    return table
