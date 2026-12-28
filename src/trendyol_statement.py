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
  due_date      ekstredeki Vade Tarihi (saatsiz gün); sütun yoksa ya da tarih okunamıyorsa NaT
  description   ekstredeki Açıklama; satış ve iadede None (orada yalnızca ürün adı var), sütun yoksa None

Kararlar (kullanıcıyla, 14 Aralık 2026):
  - Stopaj 'tax': eline geçen paradan düşer, kâr hesabında gider değildir (yıl sonunda vergiden düşülür).
  - Tanınmayan ya da seyrek türler 'other': hesaba girer, ayrı listelenir. Yeni bir tür de buraya düşer ve
    `unknown_labels` ile bildirilir.
  - Excel okunduktan sonra silinir (24 Aralık); due_date ve description sonradan gerekebileceği için saklanır, bugün
    hiçbir hesap kullanmaz.
"""
from dataclasses import dataclass, field
import pandas as pd

from .excel_sheets import SheetError, day, find_sheet, number, optional_columns, text as _text
from .importing import normalized


PLATFORM = 'trendyol'
COLUMNS = ('date', 'platform', 'kind', 'fee_type', 'amount', 'order_id', 'product_code', 'order_date',
           'source_label', 'due_date', 'description')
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
# Varsa okunur; eksikliği ya da bozuk değeri dosyayı geri çevirmez.
OPTIONAL_HEADERS = {'due_date': 'Vade Tarihi', 'description': 'Açıklama'}

# Fiş Türü → (kind, fee_type), ekstrede yazıldığı gibi. Eşleme `normalized` ile yapılır (harf, Türkçe karakter ve
# tire duyarsız). 'AZ-' önekli türler Azerbaycan satışlarının bedelleridir → international.
LABELS = {
    'Satış': ('sale', None),
    'İade': ('return', None),
    'Kupon': ('discount', None),
    'Kupon İptal': ('discount', None),
    'İndirim': ('discount', None),
    'İndirim İptal': ('discount', None),
    'Kurumsal Fatura - Trendyol Kupon': ('discount', None),
    'Kurumsal Fatura - Trendyol Kupon İptali': ('discount', None),
    'Komisyon Faturası': ('fee', 'commission'),
    'Kargo Fatura': ('fee', 'shipping'),
    'Platform Hizmet Bedeli': ('fee', 'service'),
    'Fatura Kontör Satış Bedeli': ('fee', 'service'),
    'Reklam Bedeli': ('fee', 'advertising'),
    'Müşteri Duyuruları Faturası': ('fee', 'advertising'),
    'Tedarik Edememe': ('fee', 'penalty'),
    'Kusurlu Ürün Faturası': ('fee', 'penalty'),
    'Yanlış Ürün Faturası': ('fee', 'penalty'),
    'Eksik Ürün Faturası': ('fee', 'penalty'),
    'Termin Gecikme Bedeli': ('fee', 'penalty'),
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
    # 2025 ekstresinde çıkan düzeltmeler (karar 22 Aralık): ilk dördünün toplamı 0 TL.
    'Hakediş Negatif Düzeltme': ('other', None),
    'Komisyon Pozitif Düzeltme': ('other', None),
    'İşlem Düzeltme Kaydı - Alacak': ('other', None),
    'İşlem Düzeltme Kaydı - Borç': ('other', None),
    'Kurumsal Yanlış KDV- İade- %10': ('other', None),
}
ROW_TYPES = {normalized(label): kind for label, kind in LABELS.items()}

class StatementError(SheetError):
    """Dosya Cari Hesap Ekstresi olarak okunamadı; mesaj kullanıcıya gösterilir."""


@dataclass
class Statement:
    movements: pd.DataFrame
    sheet: str
    # Tabloda olmayan, 'other' sayılan Fiş Türleri (kullanıcıya "bunlar ne?" diye sorulabilir).
    unknown_labels: list = field(default_factory=list)
    # Excel hücrelerinden ayrıca toplanan rakamlar (file_totals); kurulan tablolar bununla karşılaştırılır.
    totals: dict = field(default_factory=dict)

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


def is_unknown(movements):
    """Fiş Türü tablomuzda olmayan hareketler (True/False sütunu)."""
    known = {label: row_type(label)[2] for label in movements['source_label'].unique()}
    return ~movements['source_label'].map(known).astype(bool)


def unknown_types(movements):
    """Tanınmayan türler: [{'label', 'rows', 'amount'}], tutar mutlak toplam, büyükten küçüğe."""
    rows = movements[is_unknown(movements)]
    found = [{'label': str(label), 'rows': len(part), 'amount': round(float(part['amount'].abs().sum()), 2)}
             for label, part in rows.groupby('source_label')]
    return sorted(found, key=lambda item: (-item['amount'], item['label']))


def _amount(value, row_number, header):
    """Borç / Alacak hücresi: boş = 0; metinde Türkçe biçim (1.234,56) de olur."""
    try:
        amount = number(value)
    except ValueError:
        raise StatementError(f"{row_number}. satırdaki '{header}' değeri sayı değil: {value!r}") from None
    return amount or 0.0


def file_totals(raw, header_index, position):
    """Dosyanın kendi toplamları, doğrudan Excel hücrelerinden: {'rows', 'sales', 'returns', 'balance'}.

    Bilerek `movements` ve LABELS kullanılmaz: satır atlayan ya da türü yanlış okuyan bir hata burada tekrarlanmasın,
    karşılaştırmada ortaya çıksın. balance: Trendyol'un banka ödemeleri dışındaki her şeyin Alacak − Borç toplamı.
    """
    cells = raw.iloc[header_index + 1:]
    labels = cells.iloc[:, position['label']].map(_text)
    filled = labels.notna()
    amounts = sum(sign * cells.loc[filled].iloc[:, position[name]].map(lambda value: round(100 * (number(value) or 0)))
                  for name, sign in (('credit', 1), ('debit', -1)))
    names = labels[filled].map(normalized)
    lira = lambda chosen: round(int(amounts[chosen].sum()) / 100, 2)  # noqa: E731
    return {'rows': int(filled.sum()), 'sales': lira(names == normalized('Satış')),
            'returns': lira(names == normalized('İade')), 'balance': lira(names != normalized('Ödeme'))}


def _day(value, row_number, header, required):
    """Tarih hücresi veya '14.03.2026 12:34' gibi metin → saatsiz Timestamp."""
    try:
        parsed = day(value)
    except ValueError:
        raise StatementError(f"{row_number}. satırdaki '{header}' tarih değil: {value!r}") from None
    if pd.isna(parsed) and required:
        raise StatementError(f"{row_number}. satırda '{header}' boş.")
    return parsed


def _optional_day(value):
    """İsteğe bağlı tarih hücresi → saatsiz Timestamp; boş ya da tarih değilse NaT."""
    try:
        return day(value)
    except ValueError:
        return pd.NaT


def read_statement(path):
    """Trendyol Cari Hesap Ekstresi (.xlsx) → Statement (movements tablosu + bilinmeyen türler)."""
    try:
        sheet_name, raw, header_index, columns = find_sheet(path, list(HEADERS.values()), 'Detay',
                                                            'Trendyol Cari Hesap Ekstresi')
    except SheetError as error:
        raise StatementError(str(error)) from None
    position = {field_name: columns[header] for field_name, header in HEADERS.items()}
    found = optional_columns(raw, header_index, OPTIONAL_HEADERS.values())
    optional = {field_name: found[header] for field_name, header in OPTIONAL_HEADERS.items() if header in found}

    rows, unknown = [], []
    for offset, values in enumerate(raw.iloc[header_index + 1:].itertuples(index=False), start=header_index + 2):
        cells = {field_name: values[index] for field_name, index in {**position, **optional}.items()}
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
            'due_date': _optional_day(cells.get('due_date')),
            'description': None if kind in ('sale', 'return') else _text(cells.get('description')),
        })
    if not rows:
        raise StatementError('Ekstrede hiç hareket satırı yok.')
    movements = pd.DataFrame(rows, columns=list(COLUMNS))
    movements['date'] = pd.to_datetime(movements['date'])
    movements['order_date'] = pd.to_datetime(movements['order_date'])
    movements['due_date'] = pd.to_datetime(movements['due_date'])
    return Statement(movements=movements, sheet=sheet_name, unknown_labels=unknown,
                     totals=file_totals(raw, header_index, position))


def totals(movements):
    """Tür (ve kesinti türü) başına toplam: {'sale': 937932.0, 'fee:commission': -136526.0, ...}."""
    keys = movements['kind'].where(movements['fee_type'].isna(), movements['kind'] + ':' + movements['fee_type'])
    return {key: round(value, 2) for key, value in movements.groupby(keys)['amount'].sum().items()}
