"""Superstore dosyasını pandas tablosuna yükler ve analiz için gerekli kuralları doğrular."""
from pathlib import Path
import numpy as np
import pandas as pd

# Superstore analizinin kullanacağı asgari sütunlar. Eksik sütun varsa hesap yerine hata verilir.
REQUIRED_COLUMNS = (
    'Row ID', 'Order ID', 'Order Date', 'Ship Date', 'Product ID', 'Product Name',
    'Category', 'Sub-Category', 'Region', 'State', 'Postal Code',
    'Sales', 'Profit', 'Quantity', 'Discount',
)
# Bu alanlar tanımlayıcıdır. Metin biçimi ve dolu olmaları rapor gruplarını doğru kurmak için gerekir.
IDENTIFIERS = ('Row ID', 'Order ID', 'Product ID', 'Product Name', 'Category', 'Sub-Category', 'Region', 'State', 'Postal Code')

def read_sales_csv(path: str | Path) -> pd.DataFrame:
    """Ham CSV dosyasını oku. Başındaki sıfırlar kaybolmasın diye posta kodlarını metin olarak tut."""
    for encoding in ('utf-8-sig', 'cp1252', 'latin1'):
        try:
            # Ham tabloyu oku. Posta kodunu metin tutarak baştaki sıfırları koru.
            raw = pd.read_csv(path, encoding=encoding, dtype={'Postal Code': 'string'})
            return raw
        except UnicodeDecodeError:
            continue
    raise ValueError('The CSV encoding could not be read.')

def load_sales(path: str | Path) -> pd.DataFrame:
    """CSV dosyasını oku ve satış tablosunun doğrulanmış bir kopyasını döndür."""
    # İç çağrı CSV’yi açar, dış çağrı tabloyu doğrular. Çağıran kod hazır tabloyu alır.
    return validate_sales(read_sales_csv(path))

def validate_sales(frame: pd.DataFrame) -> pd.DataFrame:
    """Satış tablosunun doğrulanmış bir kopyasını döndür. Tekrarları, eksikleri ve geçersiz satırları hata olarak bildir.

    Satış ve tam sayı miktarlar pozitif olmalıdır. İndirimler 0 ile 1 arasında oran olarak tutulur.
    Kâr negatif veya sıfır olabilir. Metin olarak gelen tarihleri ay/gün/yıl biçiminde oku.
    Aynı ürün kimliği farklı adlarla geçerse her kimlik-ad birleşimi ayrı bir ürün grubu olarak kalır.
    """
    # Beklenen sütunlardan tabloda bulunmayanları çıkar ve hata mesajını tutarlı sırada göster.
    missing = sorted(set(REQUIRED_COLUMNS) - set(frame.columns))
    if missing:
        raise ValueError(f'Missing required columns: {", ".join(missing)}')
    if frame.empty:
        raise ValueError('The sales dataset contains no order lines.')
    # Gelen tabloya dokunmadan sayı ve tarih türlerini dönüştürmek için bir kopya oluştur.
    result = frame.copy(deep=True)
    for column in IDENTIFIERS:
        # Boşluk ve eksik değer kontrolü bütün tanımlayıcılara aynı şekilde uygulansın diye sütunu metne çevir.
        values = result[column].astype('string')
        if (values.isna() | values.str.strip().eq('')).any():
            raise ValueError(f'{column}: missing or blank identifiers are not allowed.')
    if result['Row ID'].duplicated().any():
        raise ValueError('Row ID must be unique; no duplicate rows were removed.')
    for column in ('Sales', 'Profit', 'Quantity', 'Discount'):
        try:
            # Metin gelse bile hesapların toplam alabilmesi için sütunu sayıya dönüştür.
            result[column] = pd.to_numeric(result[column], errors='raise')
        except (ValueError, TypeError) as exc:
            raise ValueError(f'{column}: expected numeric values.') from exc
        if not np.isfinite(result[column].to_numpy(dtype=float)).all():
            raise ValueError(f'{column}: missing or non-finite numeric values.')
    if result['Sales'].le(0).any():
        raise ValueError('Sales must be positive under this dataset contract.')
    if (result['Quantity'].le(0) | result['Quantity'].mod(1).ne(0)).any():
        raise ValueError('Quantity must contain positive integers.')
    if not result['Discount'].between(0, 1).all():
        raise ValueError('Discount must be a fraction between 0 and 1.')
    for column in ('Order Date', 'Ship Date'):
        try:
            if not pd.api.types.is_datetime64_any_dtype(result[column]):
                # Superstore ay/gün/yıl biçimini kullanır. Tarih filtreleri için metni tarihe çevir.
                result[column] = pd.to_datetime(result[column], format='%m/%d/%Y', errors='raise')
        except (ValueError, TypeError) as exc:
            raise ValueError(f'{column}: expected valid month/day/year dates.') from exc
        if result[column].isna().any():
            raise ValueError(f'{column}: dates may not be missing.')
    if result['Ship Date'].lt(result['Order Date']).any():
        raise ValueError('Ship Date may not precede Order Date.')
    # Posta kodunu metin olarak tut ve kısa kodları baştan sıfırla beş haneye tamamla.
    result['Postal Code'] = result['Postal Code'].astype('string').str.zfill(5)
    return result
