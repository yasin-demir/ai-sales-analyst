"""Trendyol Cari Hesap Ekstresi okuyucusu: Excel'i ortak hareket biçimine (`movements`) çevirir.

Ekstre, satıcının Trendyol cari hesabındaki her para hareketini bir satırda tutar: satış, iade, kupon, komisyon
faturası, kargo faturası, stopaj, Trendyol'un banka ödemesi... Analiz kodu bu dosyanın sütunlarını bilmez; yalnızca
burada üretilen ortak biçimi bilir. İkinci bir pazaryeri gelirse onun da kendi okuyucusu aynı biçimi üretir.

Ortak biçim (bir satır = bir hareket):
  date          işlem günü (Timestamp, saat yok)
  platform      'trendyol'
  kind          sale / return / discount / fee / tax / payout / other
  fee_type      kind='fee' ise: commission / shipping / service / advertising / penalty / international; yoksa None
  amount        TL; artı = satıcının hesabına giren, eksi = çıkan (Alacak − Borç)
  order_id      sipariş numarası (yalnızca satış, iade, kupon, indirim satırlarında; yoksa None)
  product_code  barkod (aynı satırlarda; yoksa None)
  order_date    siparişin günü (iade oranını satışın ayına yazmak için; yoksa NaT)
  source_label  ekstredeki Fiş Türü, değiştirilmeden

Kararlar (kullanıcıyla, 14 Aralık 2026):
  - Stopaj 'tax': eline geçen paradan düşer, kâr hesabında gider değildir (yıl sonunda vergiden düşülür).
  - Tanınmayan ya da seyrek türler 'other': hesaba girer, ayrı listelenir. Yeni bir tür de buraya düşer ve
    `unknown_labels` ile bildirilir.
"""
from dataclasses import dataclass, field
from datetime import date, datetime

import pandas as pd

from .importing import normalized


PLATFORM = 'trendyol'
COLUMNS = ('date', 'platform', 'kind', 'fee_type', 'amount', 'order_id', 'product_code', 'order_date',
           'source_label')
KINDS = ('sale', 'return', 'discount', 'fee', 'tax', 'payout', 'other')
FEE_TYPES = ('commission', 'shipping', 'service', 'advertising', 'penalty', 'international')

# Ekstredeki başlık → okuyucunun alan adı. Hepsi zorunlu; biri eksikse dosya ekstre sayılmaz.
HEADERS = {
    'date': 'İşlem Tarihi',
    'label': 'Fiş Türü',
    'debit': 'Borç',
    'credit': 'Alacak',
    'order_id': 'Sipariş No',
    'product_code': 'Barkod',
    'order_date': 'Sipariş Tarihi',
}

# Fiş Türü → (kind, fee_type), ekstrede yazıldığı gibi. Eşleme `normalized` ile yapılır (harf, Türkçe karakter ve
# tire duyarsız). 'AZ-' önekli türler Azerbaycan satışlarının bedelleridir → international.
LABELS = {
    'Satış': ('sale', None),
    'İade': ('return', None),
    'Kupon': ('discount', None),
    'Kupon İptal': ('discount', None),
    'İndirim': ('discount', None),
    'İndirim İptal': ('discount', None),
    'Komisyon Faturası': ('fee', 'commission'),
    'Kargo Fatura': ('fee', 'shipping'),
    'Platform Hizmet Bedeli': ('fee', 'service'),
    'Fatura Kontör Satış Bedeli': ('fee', 'service'),
    'Reklam Bedeli': ('fee', 'advertising'),
    'Tedarik Edememe': ('fee', 'penalty'),
    'Kusurlu Ürün Faturası': ('fee', 'penalty'),
    'Yanlış Ürün Faturası': ('fee', 'penalty'),
    'Uluslararası Hizmet Bedeli': ('fee', 'international'),
    'Yurtdışı Operasyon Iade Bedeli': ('fee', 'international'),
    'YURT DISI OPERASYON BEDELI': ('fee', 'international'),
    'AZ-Platform Hizmet Bedeli': ('fee', 'international'),
    'AZ-Uluslararası Hizmet Bedeli': ('fee', 'international'),
    'AZ-Yurtdışı Operasyon Bedeli': ('fee', 'international'),
    'E-ticaret Stopajı': ('tax', None),
    'Ödeme': ('payout', None),
    # Bilinen ama seyrek türler: 'other' kalır (karar 14 Aralık). Virman: giren ve çıkan eşit, net 0.
    'Virman Ödemesi': ('other', None),
    'Tedarikçi Faturası': ('other', None),
    'TEX Tazmin - İade- %0': ('other', None),
}
ROW_TYPES = {normalized(label): kind for label, kind in LABELS.items()}

# Ekstrede boş hücre yerine yazılan işaretler.
EMPTY = {'', '-', 'nan', 'none'}
HEADER_SEARCH_ROWS = 10


class StatementError(ValueError):
    """Dosya Cari Hesap Ekstresi olarak okunamadı; mesaj kullanıcıya gösterilir."""


@dataclass
class Statement:
    movements: pd.DataFrame
    sheet: str
    # Tabloda olmayan, 'other' sayılan Fiş Türleri (kullanıcıya "bunlar ne?" diye sorulabilir).
    unknown_labels: list = field(default_factory=list)

    @property
    def first_day(self):
        return self.movements['date'].min() if len(self.movements) else None

    @property
    def last_day(self):
        return self.movements['date'].max() if len(self.movements) else None


def row_type(label):
    """Fiş Türü → (kind, fee_type, bilinen mi)."""
    known = ROW_TYPES.get(normalized(label))
    return (*known, True) if known else ('other', None, False)


def _text(value):
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)  # Excel sayı olarak saklarsa '12345.0' yazılmasın
    text = str(value).strip()
    return None if text.lower() in EMPTY else text


def _amount(value, row_number, header):
    """Borç / Alacak hücresi: boş = 0; sayı hücresi olduğu gibi; metinde Türkçe biçim (1.234,56) de olur."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return 0.0
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    text = str(value).strip().replace('TL', '').replace(' ', '')
    if text.lower() in EMPTY:
        return 0.0
    if ',' in text:
        text = text.replace('.', '').replace(',', '.')
    try:
        return float(text)
    except ValueError:
        raise StatementError(f"{row_number}. satırdaki '{header}' değeri sayı değil: {value!r}") from None


def _day(value, row_number, header, required):
    """Tarih hücresi veya '14.03.2026 12:34' gibi metin → saatsiz Timestamp."""
    text = _text(value) if not isinstance(value, (datetime, date, pd.Timestamp)) else value
    if text is None:
        if required:
            raise StatementError(f"{row_number}. satırda '{header}' boş.")
        return pd.NaT
    parsed = pd.to_datetime(text, dayfirst=True, errors='coerce') if isinstance(text, str) else pd.Timestamp(text)
    if pd.isna(parsed):
        raise StatementError(f"{row_number}. satırdaki '{header}' tarih değil: {value!r}")
    return parsed.normalize()


def _header_row(raw):
    """Başlık satırını bul (Trendyol bazı dışa aktarmalarda ilk satıra uyarı metni koyuyor)."""
    wanted = {normalized(header) for header in HEADERS.values()}
    for index in range(min(HEADER_SEARCH_ROWS, len(raw))):
        cells = {normalized(cell) for cell in raw.iloc[index] if _text(cell)}
        if wanted <= cells:
            return index
    return None


def _sheet(path):
    try:
        sheets = pd.read_excel(path, sheet_name=None, header=None, dtype=object)
    except Exception as error:  # bozuk / Excel olmayan dosya
        raise StatementError(f'Dosya Excel olarak açılamadı: {error}') from None
    # Önce 'Detay' sayfası; yoksa başlıkları taşıyan ilk sayfa.
    ordered = sorted(sheets, key=lambda name: normalized(name) != 'detay')
    for name in ordered:
        index = _header_row(sheets[name])
        if index is not None:
            return name, sheets[name], index
    found = ', '.join(str(cell) for cell in sheets[ordered[0]].iloc[0] if _text(cell)) if ordered else ''
    raise StatementError('Bu dosya Trendyol Cari Hesap Ekstresi gibi görünmüyor: '
                         f"{', '.join(HEADERS.values())} sütunları bulunamadı."
                         + (f' İlk satırdaki başlıklar: {found}' if found else ''))


def read_statement(path):
    """Trendyol Cari Hesap Ekstresi (.xlsx) → Statement (movements tablosu + bilinmeyen türler)."""
    sheet_name, raw, header_index = _sheet(path)
    headers = [normalized(cell) if _text(cell) else None for cell in raw.iloc[header_index]]
    position = {field_name: headers.index(normalized(header)) for field_name, header in HEADERS.items()}

    rows, unknown = [], []
    for offset, values in enumerate(raw.iloc[header_index + 1:].itertuples(index=False), start=header_index + 2):
        cells = {field_name: values[index] for field_name, index in position.items()}
        label = _text(cells['label'])
        if label is None:
            if any(_text(value) for value in values):
                raise StatementError(f"{offset}. satırda 'Fiş Türü' boş.")
            continue  # tamamen boş satır
        kind, fee_type, known = row_type(label)
        if not known and label not in unknown:
            unknown.append(label)
        amount = (_amount(cells['credit'], offset, HEADERS['credit'])
                  - _amount(cells['debit'], offset, HEADERS['debit']))
        rows.append({
            'date': _day(cells['date'], offset, HEADERS['date'], required=True),
            'platform': PLATFORM,
            'kind': kind,
            'fee_type': fee_type,
            'amount': round(amount, 2),
            'order_id': _text(cells['order_id']),
            'product_code': _text(cells['product_code']),
            'order_date': _day(cells['order_date'], offset, HEADERS['order_date'], required=False),
            'source_label': label,
        })
    if not rows:
        raise StatementError('Ekstrede hiç hareket satırı yok.')
    movements = pd.DataFrame(rows, columns=list(COLUMNS))
    movements['date'] = pd.to_datetime(movements['date'])
    movements['order_date'] = pd.to_datetime(movements['order_date'])
    return Statement(movements=movements, sheet=sheet_name, unknown_labels=unknown)


def totals(movements):
    """Tür (ve kesinti türü) başına toplam: {'sale': 937932.0, 'fee:commission': -136526.0, ...}."""
    keys = movements['kind'].where(movements['fee_type'].isna(), movements['kind'] + ':' + movements['fee_type'])
    return {key: round(value, 2) for key, value in movements.groupby(keys)['amount'].sum().items()}
