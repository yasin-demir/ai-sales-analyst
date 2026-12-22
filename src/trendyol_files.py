"""Satıcının yüklediği dosyanın ne olduğunu sütun başlıklarından anlar ve ortak tabloya okur (Faz 2, 1–2. adım).

Dosya adına bakılmaz: satıcı adı değiştirmiş olabilir. Kabul edilen iki dosya var:
  statement  Cari Hesap Ekstresi (yıllık)
  products   Ürün listesi
Trendyol'un başka dosyaları da tanınır, ama yalnızca "bu o dosya değil, doğrusu şurada" demek için. Sipariş dosyası
alıcının adını ve adresini taşır; tanınır tanınmaz geri çevrilir, içi okunmaz.

`read_upload` ayrı bir süreçte çalışır (resources.execute): sonucu ve hatası süreçler arasında taşınabilir olmalı.
"""
from dataclasses import dataclass, field
from datetime import date
import zipfile

import pandas as pd

from .date_text import period_words
from .excel_sheets import SheetError, header_row, text
from .importing import normalized
from .trendyol_products import REQUIRED as PRODUCT_HEADERS, read_products
from .trendyol_statement import HEADERS as STATEMENT_HEADERS, read_statement, unknown_types


STATEMENT, PRODUCTS = 'statement', 'products'
KINDS = (STATEMENT, PRODUCTS)
LABELS = {STATEMENT: 'Cari hesap ekstresi', PRODUCTS: 'Ürün listesi'}
WHERE = {
    STATEMENT: 'Trendyol satıcı panelinde Finans → Cari Hesap Ekstresi sayfasını açın, "Yıllık" seçip Excel olarak indirin.',
    PRODUCTS: 'Trendyol satıcı panelinde Ürünler sayfasını açın, Excel ile İndir → Ürün Listesi seçin.',
}
NEEDED = 'Bize iki dosya gerekiyor: yıllık cari hesap ekstresi ve ürün listesi.'

# Kabul edilmeyen Trendyol dosyaları: başlıkları → (kod, adı, neden gerekmediği). Ürün listesinden ÖNCE bakılır:
# satış raporunda da Barkod, Model Kodu ve Ürün Adı var.
OTHER_FILES = (
    (('Sipariş Numarası', 'Paket No', 'Alıcı'), 'orders', 'sipariş dosyası',
     'Müşterilerinizin adını ve adresini içeriyor, bu yüzden kaydetmedik.'),
    (('Brüt Satış Adedi', 'Net Ciro'), 'sales_report', 'satış raporu', 'Bu dosyayı şimdilik kullanmıyoruz.'),
    (('Sipariş Dağılım%', 'Müşteri Dağılım%'), 'distribution', 'sipariş ve müşteri dağılımı dosyası',
     'Bu dosyayı şimdilik kullanmıyoruz.'),
)
OLD_EXCEL = b'\xd0\xcf\x11\xe0'
PEEK_ROWS = 10
NEARLY_STATEMENT = 4      # ekstrenin 7 başlığından bu kadarı varsa "eksik sütunlu ekstre" denir


class FileRefused(ValueError):
    """Dosya kabul edilmedi; `text` kullanıcıya olduğu gibi gösterilir, `code` ekranın hangi yardımı açacağını söyler."""
    def __init__(self, code, text):
        super().__init__(code, text)
        self.code, self.text = code, text

    def __str__(self):
        return self.text


@dataclass
class ReadFile:
    kind: str
    frame: pd.DataFrame       # statement: movements; products: ürün tablosu
    rows: int
    first_day: date | None = None
    last_day: date | None = None
    totals: dict | None = None                    # statement: Excel'in kendi toplamları (file_totals)
    unknown: list = field(default_factory=list)   # statement: tanınmayan Fiş Türleri (unknown_types)


def _check_workbook(path, max_entries, max_bytes):
    """Excel mi, açılınca sınırı aşan bir dosya mı? İçerik okunmadan önce."""
    with open(path, 'rb') as handle:
        start = handle.read(4)
    if start == OLD_EXCEL:
        raise FileRefused('old_excel', 'Bu dosya eski Excel biçiminde (.xls) ya da parolalı. Panelden indirdiğiniz '
                                       '.xlsx dosyasını değiştirmeden yükleyin.')
    try:
        with zipfile.ZipFile(path) as archive:
            entries = archive.infolist()
    except zipfile.BadZipFile:
        raise FileRefused('not_excel', 'Bu dosya Excel (.xlsx) değil ya da bozuk. Trendyol panelinden Excel olarak '
                                       'indirip değiştirmeden yükleyin.') from None
    if len(entries) > max_entries or sum(entry.file_size for entry in entries) > max_bytes:
        raise FileRefused('too_big', 'Bu dosya okuyabildiğimizden büyük.')


def recognize(path):
    """Başlıklara bakıp türü döndür: 'statement' ya da 'products'. Başka dosyaysa FileRefused.
    Yalnızca her sayfanın ilk satırları okunur."""
    try:
        sheets = pd.read_excel(path, sheet_name=None, header=None, dtype=object, nrows=PEEK_ROWS, engine='openpyxl')
    except Exception:
        raise FileRefused('not_excel', 'Bu Excel dosyası açılamadı. Trendyol panelinden yeniden indirip değiştirmeden '
                                       'yükleyin.') from None

    def has(headers):
        return any(header_row(sheet, headers) is not None for sheet in sheets.values())

    if has(STATEMENT_HEADERS.values()):
        return STATEMENT
    for headers, code, name, reason in OTHER_FILES:
        if has(headers):
            raise FileRefused(code, f'Bu, Trendyol\'un {name}. {reason} {NEEDED}')
    if has(PRODUCT_HEADERS.values()):
        return PRODUCTS

    cells = {normalized(cell) for sheet in sheets.values() for row in sheet.itertuples(index=False)
             for cell in row if text(cell)}
    if not cells:
        raise FileRefused('empty', 'Bu dosya boş. Panelden yeniden indirip yükleyin.')
    missing = [header for header in STATEMENT_HEADERS.values() if normalized(header) not in cells]
    if len(STATEMENT_HEADERS) - len(missing) >= NEARLY_STATEMENT:
        raise FileRefused('missing_columns', f'Bu dosya cari hesap ekstresine benziyor ama şu sütunlar eksik: '
                                             f'{", ".join(missing)}. {WHERE[STATEMENT]}')
    raise FileRefused('unknown_file', f'Bu dosyayı tanıyamadık. {NEEDED}')


def read_upload(path, max_entries, max_bytes):
    """Yüklenen dosyayı tanı ve ortak tabloya oku → ReadFile; olmazsa FileRefused."""
    _check_workbook(path, max_entries, max_bytes)
    kind = recognize(path)
    try:
        if kind == PRODUCTS:
            products = read_products(path).products
            return ReadFile(PRODUCTS, products, len(products))
        statement = read_statement(path)
    except SheetError as error:
        raise FileRefused('unreadable', f'{LABELS[kind]} okunamadı: {error} Panelden yeniden indirip değiştirmeden '
                                        f'yükleyin.') from None
    movements = statement.movements
    if not movements['kind'].isin(['sale', 'return']).any():
        raise FileRefused('no_sales', f'Bu ekstrede hiç satış yok ({period_words(statement.first_day, statement.last_day)}'
                                      f'). Satış yaptığınız yılı seçip yeniden indirin.')
    return ReadFile(STATEMENT, movements, len(movements), statement.first_day.date(),
                    statement.last_day.date(), statement.totals, unknown_types(movements))
