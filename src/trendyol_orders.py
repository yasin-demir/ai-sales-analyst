"""Trendyol sipariş dosyası okuyucusu (Siparişler → Excel'e aktar, "Siparişleriniz_*.xlsx").

Sipariş dosyası isteğe bağlıdır: panel en fazla ~6 ay geriye ve her dışa aktarmada ~1 ay verir. Ekstrenin
veremediği üç şeyi verir: satırın ADEDİ, o siparişte uygulanan GERÇEK komisyon oranı ve paketin GİDİŞ KARGOSU.

Kişisel bilgi: dosyada alıcı adı, adres, telefon, e-posta, vergi numarası gibi sütunlar var. Okuyucu yalnızca
aşağıdaki sütunları okur; diğerlerine hiç dokunmaz (karar 13 Aralık: kişiyi tanıtan ya da ona ulaştıran her şey dışarıda,
satış, para ve bölge içeride).

Ortak biçim `order_lines` (bir satır = bir siparişteki bir barkod):
  order_id, package_id, product_code
  order_date, delivered_date   saatsiz gün
  status                       panelin metni (ör. 'Teslim Edildi')
  quantity                     adet
  unit_price, sales_amount     birim fiyat, adet × birim fiyat
  discount                     satıcının indirimi;  trendyol_discount: Trendyol'un karşıladığı indirim
  billed_amount                Faturalanacak Tutar (= satış − satıcı indirimi); komisyonun tabanı
  commission_rate              yüzde (20.4 = %20,4)
  commission                   billed_amount × oran; İADE DÜŞÜLMEDEN (Trendyol iade edilen satırın komisyonunu geri verir)
  shipping                     gidiş kargosu, paketin tutarı satırlara billed_amount payıyla bölünmüş;
                               paket henüz faturalanmadıysa NaN
  desi, carrier, city, district, country, micro_export
"""
from dataclasses import dataclass, field

import pandas as pd

from .excel_sheets import SheetError, day, find_sheet, number, optional_columns, text


LINE_COLUMNS = ('order_id', 'package_id', 'product_code', 'order_date', 'delivered_date', 'status', 'quantity',
                'unit_price', 'sales_amount', 'discount', 'trendyol_discount', 'billed_amount', 'commission_rate',
                'commission', 'shipping', 'desi', 'carrier', 'city', 'district', 'country', 'micro_export')
REQUIRED = {'order_id': 'Sipariş Numarası', 'package_id': 'Paket No', 'product_code': 'Barkod',
            'order_date': 'Sipariş Tarihi', 'quantity': 'Adet', 'billed_amount': 'Faturalanacak Tutar'}
OPTIONAL = {'delivered_date': 'Teslim Tarihi', 'status': 'Sipariş Statüsü', 'unit_price': 'Birim Fiyatı',
            'sales_amount': 'Satış Tutarı', 'discount': 'İndirim Tutarı', 'trendyol_discount': 'Trendyol İndirim Tutarı',
            'commission_rate': 'Komisyon Oranı', 'package_shipping': 'Faturalanan Kargo Tutarı',
            'desi': 'Kargodan alınan desi', 'carrier': 'Kargo Firması', 'city': 'İl', 'district': 'İlçe',
            'country': 'Ülke', 'micro_export': 'Mikro İhracat'}
MONEY = ('unit_price', 'sales_amount', 'discount', 'trendyol_discount', 'billed_amount', 'commission_rate',
         'package_shipping', 'desi')
TEXT = ('order_id', 'package_id', 'product_code', 'status', 'carrier', 'city', 'district', 'country')
# Bu başlıklar asla okunmaz; testler çıktıda bunların hiçbirinin olmadığını denetler.
PERSONAL_HEADERS = ('Alıcı', 'Teslimat Adresi', 'Fatura Adresi', 'Alıcı - Fatura Adresi', 'E-Posta',
                    'Müşteri Telefon No', 'Vergi Kimlik Numarası', 'Vergi Dairesi', 'Şirket İsmi', 'Kargo Kodu',
                    'Fatura', 'Fatura No', 'Yaş', 'Cinsiyet')


class OrderFileError(SheetError):
    """Dosya Trendyol sipariş dosyası olarak okunamadı; mesaj kullanıcıya gösterilir."""


@dataclass
class OrderLines:
    lines: pd.DataFrame
    files: int
    # Birden çok dosyada geçen aynı satır (sipariş + paket + barkod) bir kez sayıldı.
    duplicate_lines: int = 0
    # Kargo tutarı henüz faturalanmamış paket sayısı ("Henüz fatura kesilmemiştir.").
    unbilled_packages: int = 0
    # Kişisel bilgi taşıdığı için okunmayan başlıklar (dosyada bulunanlar).
    skipped_personal: list = field(default_factory=list)


def _cell(value, name, row_number, header, source):
    if name in ('order_date', 'delivered_date'):
        try:
            return day(value)
        except ValueError:
            raise OrderFileError(f"{source}: {row_number}. satırdaki '{header}' tarih değil: {value!r}") from None
    if name == 'quantity':
        try:
            amount = number(value)
        except ValueError:
            amount = None
        if amount is None or amount <= 0 or not float(amount).is_integer():
            raise OrderFileError(f"{source}: {row_number}. satırdaki 'Adet' pozitif tam sayı değil: {value!r}")
        return int(amount)
    if name == 'package_shipping':
        try:
            return number(value)
        except ValueError:
            return None  # "Henüz fatura kesilmemiştir." gibi metin: henüz faturalanmadı
    if name in MONEY:
        try:
            return number(value)
        except ValueError:
            raise OrderFileError(f"{source}: {row_number}. satırdaki '{header}' değeri sayı değil: {value!r}") from None
    if name == 'micro_export':
        cell = text(value)
        return None if cell is None else cell.lower() in ('evet', 'true', '1')
    return text(value)


def _read_one(path):
    source = getattr(path, 'name', str(path))
    try:
        _, raw, header_index, columns = find_sheet(path, list(REQUIRED.values()), 'Tedarikci_Siparisleri',
                                                   'Trendyol sipariş dosyası')
    except SheetError as error:
        raise OrderFileError(f'{source}: {error}') from None
    columns.update(optional_columns(raw, header_index, OPTIONAL.values()))
    personal = list(optional_columns(raw, header_index, PERSONAL_HEADERS))
    position = {name: columns.get(header) for name, header in {**REQUIRED, **OPTIONAL}.items()}
    rows = []
    for row_number, values in enumerate(raw.iloc[header_index + 1:].itertuples(index=False), start=header_index + 2):
        if not any(text(values[index]) for index in position.values() if index is not None):
            continue  # boş satır
        row = {}
        for name, index in position.items():
            header = {**REQUIRED, **OPTIONAL}[name]
            row[name] = _cell(values[index] if index is not None else None, name, row_number, header, source)
            if name in REQUIRED and (row[name] is None or (name == 'order_date' and pd.isna(row[name]))):
                raise OrderFileError(f"{source}: {row_number}. satırda '{header}' boş.")
        rows.append(row)
    return rows, personal


def read_orders(paths):
    """Bir veya birden çok sipariş dosyası (ör. ay ay indirilmiş) → OrderLines.

    Aynı satır birden çok dosyada varsa bir kez sayılır; kargo tutarı dolu olan kopya tercih edilir (sonradan
    yeniden indirilen dosyada kargo faturalanmış olabilir).
    """
    paths = [paths] if isinstance(paths, (str, bytes)) or hasattr(paths, 'read') or hasattr(paths, 'suffix') \
        else list(paths)
    rows, personal = [], []
    for path in paths:
        file_rows, file_personal = _read_one(path)
        rows.extend(file_rows)
        personal.extend(header for header in file_personal if header not in personal)
    if not rows:
        raise OrderFileError('Sipariş dosyalarında hiç sipariş satırı yok.')

    frame = pd.DataFrame(rows)
    key = ['order_id', 'package_id', 'product_code']
    # Sütun dosyada yoksa bütün değerler None olur; pandas 2 böyle bir sütunla hesap yapamaz.
    for name in ('package_shipping', 'commission_rate'):
        frame[name] = pd.to_numeric(frame[name])
    frame['_billed'] = frame['package_shipping'].notna()
    frame = frame.sort_values('_billed', ascending=False, kind='stable')
    duplicates = int(frame.duplicated(key).sum())
    frame = frame.drop_duplicates(key).sort_values(['order_date', 'order_id'], kind='stable', ignore_index=True)

    # Paketin kargo tutarı paketin her satırına tekrar yazılmış: satırlara billed_amount payıyla böl.
    package_total = frame.groupby('package_id')['billed_amount'].transform('sum')
    package_lines = frame.groupby('package_id')['billed_amount'].transform('size')
    share = (frame['billed_amount'] / package_total).where(package_total > 0, 1 / package_lines)
    frame['shipping'] = (frame['package_shipping'] * share).round(2)
    frame['commission'] = (frame['billed_amount'] * frame['commission_rate'] / 100).round(2)
    unbilled = int(frame.loc[~frame['_billed'], 'package_id'].nunique())

    lines = frame[list(LINE_COLUMNS)].copy()
    for name in ('order_date', 'delivered_date'):
        lines[name] = pd.to_datetime(lines[name])
    return OrderLines(lines=lines, files=len(paths), duplicate_lines=duplicates, unbilled_packages=unbilled,
                      skipped_personal=personal)
