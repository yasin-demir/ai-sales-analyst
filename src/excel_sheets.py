"""Pazaryeri Excel dosyaları için ortak yardımcılar: boş hücre, başlık satırı ve doğru sayfayı bulma.

Trendyol dışa aktarmalarında başlık her zaman ilk satırda değil (bazılarında ilk satır KVKK uyarısı) ve boş hücreler
'-' ile yazılabiliyor. Okuyucular bu modülü kullanır; dosyaya özgü sütun bilgisi okuyucuda kalır.
"""
import pandas as pd

from .importing import normalized


EMPTY = {'', '-', 'nan', 'none'}
HEADER_SEARCH_ROWS = 10


class SheetError(ValueError):
    """Dosya beklenen Excel olarak okunamadı; mesaj kullanıcıya gösterilir."""


def text(value):
    """Hücre → kırpılmış metin; boş, NaN veya '-' → None. Excel'in sayı olarak sakladığı kod '.0' almaz."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    result = str(value).strip()
    return None if result.lower() in EMPTY else result


def header_row(raw, headers):
    """`headers` başlıklarının hepsini taşıyan ilk satırın sırası (ilk 10 satıra bakılır) veya None."""
    wanted = {normalized(header) for header in headers}
    for index in range(min(HEADER_SEARCH_ROWS, len(raw))):
        cells = {normalized(cell) for cell in raw.iloc[index] if text(cell)}
        if wanted <= cells:
            return index
    return None


def find_sheet(path, headers, preferred, what):
    """Başlıkları taşıyan sayfayı bul → (sayfa adı, ham tablo, başlık satırı, {başlık: sütun sırası}).

    Önce adı `preferred` olan sayfaya bakılır. `what` hata mesajında dosyanın adıdır, ör. 'Trendyol Ürün Listesi'.
    """
    try:
        sheets = pd.read_excel(path, sheet_name=None, header=None, dtype=object)
    except Exception as error:  # bozuk / Excel olmayan dosya
        raise SheetError(f'Dosya Excel olarak açılamadı: {error}') from None
    ordered = sorted(sheets, key=lambda name: normalized(name) != normalized(preferred))
    for name in ordered:
        index = header_row(sheets[name], headers)
        if index is not None:
            cells = [normalized(cell) if text(cell) else None for cell in sheets[name].iloc[index]]
            return name, sheets[name], index, {header: cells.index(normalized(header)) for header in headers}
    found = ', '.join(str(cell) for cell in sheets[ordered[0]].iloc[0] if text(cell)) if ordered else ''
    raise SheetError(f'Bu dosya {what} gibi görünmüyor: {", ".join(headers)} sütunları bulunamadı.'
                     + (f' İlk satırdaki başlıklar: {found}' if found else ''))


def optional_columns(raw, index, headers):
    """Başlık satırında bulunan isteğe bağlı başlıklar → {başlık: sütun sırası}; olmayanlar atlanır."""
    cells = [normalized(cell) if text(cell) else None for cell in raw.iloc[index]]
    return {header: cells.index(normalized(header)) for header in headers if normalized(header) in cells}
