"""Pazaryeri Excel dosyaları için ortak yardımcılar: boş hücre, başlık satırı ve doğru sayfayı bulma.

Trendyol dışa aktarmalarında başlık her zaman ilk satırda değil (bazılarında ilk satır KVKK uyarısı) ve boş hücreler
'-' ile yazılabiliyor. Okuyucular bu modülü kullanır; dosyaya özgü sütun bilgisi okuyucuda kalır.
"""
from datetime import date, datetime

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


def number(value):
    """Tutar hücresi → float; boş → None. Sayı hücresi olduğu gibi. Metinde ondalık ayırıcı son gelen ayırıcıdır:
    '1234.56', '1234,56', '1.234,56' ve '1,234.56' hepsi 1234.56. Sayı değilse ValueError."""
    if isinstance(value, bool):
        raise ValueError(value)
    if isinstance(value, (int, float)):
        return None if pd.isna(value) else float(value)
    cell = text(value)
    if cell is None:
        return None
    cleaned = cell.replace('TL', '').replace('₺', '').replace(' ', '')
    if ',' in cleaned and '.' in cleaned:
        decimal = ',' if cleaned.rfind(',') > cleaned.rfind('.') else '.'
        cleaned = cleaned.replace('.' if decimal == ',' else ',', '').replace(decimal, '.')
    else:
        cleaned = cleaned.replace(',', '.')
    return float(cleaned)


def day(value):
    """Tarih hücresi veya '14.03.2026 12:34' gibi gün-ay-yıl metni → saatsiz Timestamp; boş → NaT.
    Tarih değilse ValueError."""
    if isinstance(value, (datetime, date, pd.Timestamp)):
        return pd.Timestamp(value).normalize()
    cell = text(value)
    if cell is None:
        return pd.NaT
    parsed = pd.to_datetime(cell, dayfirst=True, errors='coerce')
    if pd.isna(parsed):
        raise ValueError(value)
    return parsed.normalize()
