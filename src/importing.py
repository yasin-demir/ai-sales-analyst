"""CSV ve Excel sütunlarını ortak alanlara eşler, sayı ve tarihleri dosyanın biçimine göre okur."""
from dataclasses import dataclass, field, asdict, fields
from itertools import islice
from pathlib import Path
import csv
from datetime import datetime, date
import hashlib
import json
import re
import unicodedata
import numpy as np
import pandas as pd

# Ürün maliyeti, komisyon ve kargo, gider eşleme ve dağıtımında ortak kullanılır.
EXPENSE_FIELDS = ('product_cost', 'commission', 'shipping_cost')
FINANCIAL_FIELDS = (*EXPENSE_FIELDS, 'list_price', 'discount_amount')
# Kaynakta bir giderin satıra mı siparişe mi ait olduğunu belirten kayıt biçimleri.
FEE_LEVELS = ('line', 'order_repeated', 'order_single')
FIELDS = ('sales','profit','date','product','product_id','category','region','order_id','quantity','discount','currency',
          *FINANCIAL_FIELDS)
# Yaygın kaynak başlıklarından ortak alanlara ilk eşleme önerisini üretmek için kullanılır.
ALIASES = {
 'sales': ('sales','revenue','sales amount','net sales','ciro','satış','satış tutarı','satış geliri',
           'net satış','net satış tutarı'),
 'profit': ('profit','net profit','kâr','kar','net kâr','net kar'),
 'date': ('order date','date','transaction date','tarih','sipariş tarihi','işlem tarihi'),
 'product': ('product name','product','ürün','ürün adı'),
 'product_id': ('product id','sku','ürün kodu','ürün kimliği'),
 'category': ('category','kategori'), 'region': ('region','bölge'),
 'order_id': ('order id','order number','orderid','ordernumber','sipariş no','sipariş numarası','sipariş kodu'),
 'quantity': ('quantity','adet','miktar'), 'discount': ('discount','discount rate','indirim','indirim oranı'),
 'currency': ('currency','currency code','para birimi'),
 'product_cost': ('product cost','unit cost','ürün maliyeti','birim maliyet','alış fiyatı'),
 'commission': ('commission','commission amount','komisyon','komisyon tutarı','pazaryeri kesintisi'),
 'shipping_cost': ('shipping cost','kargo maliyeti','kargo gideri'),
 'list_price': ('unit list price','birim liste fiyatı'),
 'discount_amount': ('discount amount','indirim tutarı'),
}

# Sütun adını öneri eşlemesinde kullanılacak karşılaştırılabilir biçime getir.
def normalized(value):
    value=str(value).strip().lower().replace('ı','i')
    return ''.join(c for c in unicodedata.normalize('NFKD',value) if not unicodedata.combining(c)).replace('_',' ').replace('-',' ')

# Dosyayı okuma, sütunları eşleme, tarih ve sayıları yorumlama kararlarını taşır.
@dataclass
class ImportConfig:
    mapping: dict = field(default_factory=dict)  # canonical name -> original column
    mapping_reviewed: bool = False
    delimiter: str = ','
    encoding: str = 'utf-8-sig'
    decimal: str = '.'
    thousands: str | None = None
    date_format: str = '%Y-%m-%d'
    discount_unit: str = 'fraction'
    currency: str | None = None
    allow_returns: bool = False
    invalid_rows: str = 'stop'
    sheet: str | int = 0
    contribution: dict | None = None
    # Dosyanın sipariş biçimi; sorunun değil dosyanın özelliğidir, eşlemeyle birlikte onaylanıp saklanır.
    # {'count': 'order_id' | 'rows' | 'column', 'column': günlük özet sütunu, 'total_per_order': bool}
    orders: dict | None = None

    # Geçersiz okuma, eşleme veya gider ayarlarını oluşturma sırasında bildir.
    def __post_init__(self):
        if self.orders is not None:
            self.orders = _order_settings(self.orders)
        if not isinstance(self.mapping,dict) or set(self.mapping)-set(FIELDS):
            raise ValueError('Mapping must contain supported canonical field names.')
        if any(not isinstance(v,str) or not v.strip() for v in self.mapping.values()):
            raise ValueError('Mapped columns must be nonempty strings.')
        if len(set(self.mapping.values())) != len(self.mapping):
            raise ValueError('One source column cannot represent multiple analytical fields.')
        if self.decimal not in ('.',',') or self.thousands not in (None,'.',',',' '):
            raise ValueError('Unsupported decimal/thousands separator.')
        if self.decimal == self.thousands:
            raise ValueError('Decimal and thousands separators must differ.')
        if not isinstance(self.delimiter,str) or len(self.delimiter)!=1:
            raise ValueError('CSV delimiter must be a single character.')
        if self.discount_unit not in ('fraction','percent') or self.invalid_rows not in ('stop','exclude'):
            raise ValueError('Invalid discount unit or row policy.')
        if not isinstance(self.mapping_reviewed,bool):
            raise ValueError('mapping_reviewed must be true or false.')
        if not isinstance(self.allow_returns,bool):
            raise ValueError('allow_returns must be true or false.')
        if not isinstance(self.date_format,str) or not self.date_format:
            raise ValueError('An explicit date format is required.')
        if self.currency is not None and (not isinstance(self.currency,str) or not self.currency.strip()):
            raise ValueError('Currency must be a nonempty label or null.')
        if not isinstance(self.sheet,(str,int)) or isinstance(self.sheet,bool):
            raise ValueError('Excel sheet must be its name or zero-based index.')
        if self.contribution is not None:
            modes = {'product_cost': ('unit', 'line'), 'commission': FEE_LEVELS,
                     'shipping_cost': FEE_LEVELS}
            if (not isinstance(self.contribution, dict)
                    or set(self.contribution) - {'compare_reported_profit'} != set(modes)
                    or any(self.contribution[key] not in choices for key, choices in modes.items())
                    or not isinstance(self.contribution.get('compare_reported_profit', False), bool)):
                raise ValueError('Contribution requires reviewed product cost, commission and shipping modes.')

    # Ayarları JSON dosyasına yazılabilecek alanlara dönüştür.
    def payload(self):
        result = asdict(self)
        for optional in ('contribution', 'orders'):
            if result.get(optional) is None:
                result.pop(optional, None)
        return result

    # Gözden geçirilen ayarları yeniden kullanılabilmeleri için JSON olarak kaydet.
    def save(self,path):
        path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(json.dumps(self.payload(),ensure_ascii=False,indent=2)+'\n',encoding='utf-8')

    # Daha önce kaydedilmiş JSON ayarlarını oku ve doğrulanmış ayar nesnesine çevir.
    @classmethod
    def load(cls,path):
        data=json.loads(Path(path).read_text(encoding='utf-8-sig'))
        if not isinstance(data,dict):raise ValueError('Configuration must be a JSON object.')
        unknown=set(data)-{f.name for f in fields(cls)}
        if unknown:raise ValueError(f'Unknown configuration settings: {sorted(unknown)}')
        return cls(**data)

ORDER_COUNTS = ('order_id', 'rows', 'column')


def _order_settings(value):
    """Sipariş biçimi ayarını doğrula ve eksik alanları varsayılanla doldur.

    count: siparişler nasıl sayılır. order_id = benzersiz sipariş numarası (varsayılan), rows = her satır bir
    sipariş, column = günlük özet; o günün sipariş sayısı 'column' sütunundadır.
    total_per_order: satış tutarı siparişin toplamıdır ve siparişin her ürün satırında tekrar eder.
    """
    if not isinstance(value, dict) or set(value) - {'count', 'column', 'total_per_order'}:
        raise ValueError("Order settings accept only 'count', 'column' and 'total_per_order'.")
    count, column = value.get('count', 'order_id'), value.get('column')
    total = value.get('total_per_order', False)
    if count not in ORDER_COUNTS:
        raise ValueError("Order count must be 'order_id', 'rows' or 'column'.")
    if (count == 'column') != (column is not None):
        raise ValueError("A daily order column is given exactly when count is 'column'.")
    if column is not None and (not isinstance(column, str) or not column.strip()):
        raise ValueError('The daily order column must be a nonempty column name.')
    if not isinstance(total, bool):
        raise ValueError('total_per_order must be true or false.')
    if total and count != 'order_id':
        raise ValueError('An order total repeated on item rows needs order numbers to count it once.')
    return {'count': count, 'column': column, 'total_per_order': total}


def order_options(config):
    """Dosya ayarındaki sipariş biçimini hesap fonksiyonlarının argümanlarına çevir."""
    orders = config.orders or {}
    return {'one_row_per_order': orders.get('count') == 'rows',
            'count_column': orders.get('column') if orders.get('count') == 'column' else None,
            'sales_total_per_order': bool(orders.get('total_per_order'))}


# Kaynak başlıklarının analizde güvenilir biçimde seçilebilir olduğunu doğrula.
def _headers(columns):
    values=[str(c).strip() for c in columns]
    if not values or any(not c for c in values):raise ValueError('All input columns need nonempty headers.')
    if len(set(values))!=len(values):raise ValueError('Duplicate column names; rename them before mapping.')
    return values

# Dosya uzantısı ve okuma ayarlarıyla ham satış tablosunu oku.
def read_input(path,config,limits=None):
    path=Path(path)
    if limits is not None:
        import zipfile
        from xml.etree.ElementTree import ParseError
        try:
            return _read_bounded(path, config, limits)
        except (zipfile.BadZipFile, ParseError, KeyError, IndexError) as exc:
            raise ValueError('Invalid workbook or selected sheet.') from exc
    if path.suffix.lower()=='.csv':
        try:
            with path.open(encoding=config.encoding,newline='') as handle:
                reader=csv.reader(handle,delimiter=config.delimiter)
                header=next(reader,None)
                if header is None:raise ValueError('The input file is empty.')
                names=_headers(header)
                # Sütun sayısı farklı satırları bildir. Bu satırları atlama veya kalan hücreleri kaydırma.
                for record,row in enumerate(reader,start=1):
                    if len(row)!=len(header):raise ValueError(f'Data record {record}: expected {len(header)} fields, got {len(row)}.')
            raw=pd.read_csv(path,encoding=config.encoding,sep=config.delimiter,dtype=str,
                            keep_default_na=False,skip_blank_lines=False)
            raw.columns=names
        except UnicodeDecodeError as exc:
            raise ValueError('Encoding mismatch. An explicit encoding such as cp1254 or cp1252 is required.') from exc
    elif path.suffix.lower()=='.xlsx':
        try:
            values=pd.read_excel(path,sheet_name=config.sheet,header=None,dtype=object,keep_default_na=False,engine='openpyxl')
        except ImportError as exc:
            raise ValueError('Excel support requires openpyxl; install requirements.txt.') from exc
        if values.empty:raise ValueError('The selected Excel sheet is empty.')
        raw=values.iloc[1:].copy();raw.columns=_headers(values.iloc[0]);raw=raw.reset_index(drop=True)
    else:
        raise ValueError('Supported formats are .csv and .xlsx. Older .xls files must be exported first.')
    if raw.empty:raise ValueError('The selected table contains no data records.')
    return _keep_rows(raw, config)


@dataclass
class FilteredImportConfig(ImportConfig):
    """Yalnızca sorgu sırasında kullanılan ayar: read_input belirtilen etiketlerdeki satırları döndürür.

    row_filters: {kaynak sütun adı: [dosyadaki birebir etiketler]}. Kaydedilmez; bütün ölçü fonksiyonları
    dosyayı read_input ile okuduğu için filtre her hesaba aynı biçimde uygulanır.
    """
    row_filters: dict = field(default_factory=dict)


def _keep_rows(raw, config):
    filters = getattr(config, 'row_filters', None)
    if not filters:
        return raw
    selected = pd.Series(True, index=raw.index)
    for column, values in filters.items():
        if column not in raw:
            raise ValueError(f'Filter column is missing from the file: {column}')
        allowed = {str(value).strip() for value in values}
        selected &= raw[column].map(lambda cell: str(cell).strip()).isin(allowed)
    return raw.loc[selected].reset_index(drop=True)


def _read_bounded(path, config, limits):
    """Pandas tablosunu oluşturmadan önce kayıtları ve XLSX içindeki ZIP verisini boyut sınırlarına göre denetle."""
    import sys
    import zipfile
    from openpyxl import load_workbook
    from .resources import ResourceLimit
    if path.stat().st_size > limits.upload_bytes:
        raise ResourceLimit('Source byte limit exceeded.')
    rows, used = [], 0
    # Okunan satırı ancak hücre ve kayıt sınırlarına uyuyorsa biriktir.
    def append(row, names):
        nonlocal used
        if len(rows) >= limits.data_rows:
            raise ResourceLimit('Data row limit exceeded.')
        if len(row) != len(names):
            raise ValueError(f'Data record {len(rows)+1}: expected {len(names)} fields, got {len(row)}.')
        used += sys.getsizeof(row) + sum(sys.getsizeof(cell) for cell in row)
        if used > min(limits.session_memory_bytes, limits.total_memory_bytes) // 3:
            raise ResourceLimit('Input table memory budget exceeded.')
        rows.append(row)
    # Okunan başlıkları denetle ve sonraki satırlara uygulanacak adları döndür.
    def headers(row):
        if row is None:
            raise ValueError('The input file is empty.')
        if len(row) > limits.data_columns:
            raise ResourceLimit('Data column limit exceeded.')
        return _headers(row)
    if path.suffix.lower() == '.csv':
        with path.open(encoding=config.encoding, newline='') as stream:
            reader = csv.reader(stream, delimiter=config.delimiter)
            names = headers(next(reader, None))
            for row in reader:
                append(row, names)
        raw = pd.DataFrame(rows, columns=names, dtype=object)
    elif path.suffix.lower() == '.xlsx':
        # ZIP başlığındaki boyuta tek başına güvenme. Her girdiyi akış sırasında sınırla.
        # Bu denetimi openpyxl metinleri, stilleri veya çalışma sayfasını açmadan önce yap.
        with zipfile.ZipFile(path) as archive:
            entries = archive.infolist()
            if len(entries) > limits.xlsx_entries or sum(i.file_size for i in entries) > limits.xlsx_expanded_bytes:
                raise ResourceLimit('Expanded XLSX limit exceeded.')
            expanded = 0
            for entry in entries:
                with archive.open(entry) as stream:
                    while chunk := stream.read(64 * 1024):
                        expanded += len(chunk)
                        if expanded > limits.xlsx_expanded_bytes:
                            raise ResourceLimit('Expanded XLSX limit exceeded.')
        book = load_workbook(path, read_only=True, data_only=True, keep_links=False)
        try:
            sheet = book.worksheets[config.sheet] if isinstance(config.sheet, int) else book[config.sheet]
            # Bildirilen sayfa boyutu yerine okunan hücre sayısını denetle.
            sheet.reset_dimensions()
            iterator = sheet.iter_rows(values_only=True)
            names = headers(next(iterator, None))
            for row in iterator:
                if len(row) > limits.data_columns:
                    raise ResourceLimit('Data column limit exceeded.')
                row = list(row)
                row += [None] * max(0, len(names)-len(row))
                append(['' if cell is None else cell for cell in row], names)
            raw = pd.DataFrame(rows, columns=names, dtype=object)
        finally:
            book.close()
    else:
        raise ValueError('Supported formats are .csv and .xlsx.')
    if raw.empty:
        raise ValueError('The selected table contains no data records.')
    return _keep_rows(raw, config)

# Bilinen başlık adlarından ortak analiz alanları için eşleme öner.
def suggest_mapping(columns):
    suggestions={}; ambiguous={}
    for field_name,aliases in ALIASES.items():
        candidates=[str(c) for c in columns if normalized(c) in {normalized(a) for a in aliases}]
        if len(candidates)==1:suggestions[field_name]=candidates[0]
        elif candidates:ambiguous[field_name]=candidates
    return {'suggestions':suggestions,'ambiguous':ambiguous,
            'unmapped':[str(c) for c in columns if str(c) not in suggestions.values()],
            'requires_review':True,
            'note':'Suggestions are not business definitions. Ambiguous labels such as Amount, Price, and Kazanç need explicit review.'}

# Kaynak sayı metnini ayırıcı ayarlarına göre çöz ve indirimse ortak ölçeğe getir.
def parse_number(value,config,discount=False):
    if isinstance(value,(bool,np.bool_)):raise ValueError('A boolean is not a sales amount.')
    if value is None or pd.isna(value):raise ValueError('Missing number.')
    text=str(value).strip()
    if not text:raise ValueError('Missing number.')
    percent=text.endswith('%') or text.startswith('%')
    if percent:
        if text.count('%')!=1:raise ValueError('Percent notation must have one percent sign.')
        if not discount or config.discount_unit!='percent':
            raise ValueError('Percent notation requires a discount field configured in percent units.')
        text=text.strip('%').strip()
    # Excel’in sayısal hücreleri, seçilen metin bölge biçiminden bağımsızdır.
    if isinstance(value,(int,float,np.number)):
        number=float(value)
    else:
        sep=re.escape(config.decimal)
        integer=r'\d+'
        if config.thousands is not None:
            group=re.escape(config.thousands)
            integer=rf'(?:\d+|\d{{1,3}}(?:{group}\d{{3}})+)'
        pattern=rf'[+-]?{integer}(?:{sep}\d+)?'
        if not re.fullmatch(pattern,text):raise ValueError('Number does not match the selected decimal/thousands format.')
        if config.thousands is not None:text=text.replace(config.thousands,'')
        number=float(text.replace(config.decimal,'.'))
    if not np.isfinite(number):raise ValueError('Number must be finite.')
    return number/100 if discount and config.discount_unit=='percent' else number


# Masaüstünde önizleme için dosyayı uygun okuma ayarlarıyla yükle.
def read_desktop_input(path):
    path=Path(path)
    config=ImportConfig()
    if path.suffix.lower()!='.csv':
        return read_input(path,config),config
    try:
        return _read_desktop_csv(path,config),config
    except (UnicodeDecodeError,ValueError) as exc:
        if not isinstance(exc,UnicodeDecodeError) and not isinstance(exc.__cause__,UnicodeDecodeError):
            raise
    # Windows kodlamasını ancak desteklenen iki kod sayfası aynı metni verirse otomatik kabul et.
    payload=path.read_bytes()
    if payload.decode('cp1252')!=payload.decode('cp1254'):
        raise ValueError('CSV kodlaması belirsiz. Dosya biçimi bölümünden kodlamayı seçin.')
    config.encoding='cp1252'
    return _read_desktop_csv(path,config),config


# CSV metnini desteklenen masaüstü kodlamalarıyla oku.
def _read_desktop_csv(path,config):
    candidates=[]
    with path.open(encoding=config.encoding,newline='') as handle:
        for delimiter in (',',';','\t'):
            handle.seek(0)
            rows=list(islice(csv.reader(handle,delimiter=delimiter),20))
            if rows and all(len(row)==len(rows[0]) for row in rows):
                candidates.append((len(rows[0]),delimiter))
    if candidates:
        width=max(count for count,_ in candidates)
        delimiters=[delimiter for count,delimiter in candidates if count==width]
        if width>1 and len(delimiters)>1:
            raise ValueError('CSV ayırıcısını Dosya biçimi bölümünde seçin.')
        config.delimiter=delimiters[0]
    return read_input(path,config)


# Örnek değerlere uyan ve tek anlamlı olan okuma biçimini seç.
def _matching_format(formats,parse):
    selected=None
    readings=None
    for setting in formats:
        try:
            values=parse(setting)
        except (ValueError,TypeError):
            continue
        if selected is None:
            selected,readings=setting,values
        elif values!=readings:
            return None
    return selected


def suggest_desktop_config(raw,config,date_formats):
    """Önerilen ayarları ve otomatik rapor için kullanıcıya sorulması gereken belirsizlikleri döndür."""
    suggested=suggest_mapping(raw.columns)
    config.mapping={key:column for key,column in suggested['suggestions'].items()
                    if key not in FINANCIAL_FIELDS}
    messages=[]
    if 'sales' not in config.mapping:
        messages.append('Satış tutarı sütununu seçin.')
    ambiguous=[key for key in suggested['ambiguous'] if key not in (*FINANCIAL_FIELDS,'sales')]
    if ambiguous:
        names=', '.join(column for key in ambiguous for column in suggested['ambiguous'][key])
        messages.append(f'Birden fazla aday bulundu: {names}. Kullanılacak sütunu seçin.')

    numbers=[]
    discounts=[]
    for key in ('sales','profit','quantity','discount'):
        if key in config.mapping:
            # Dosyada tekrarlanan aynı değerleri biçim denemesinde bir kez sınamak yeterli.
            values=raw[config.mapping[key]].dropna().unique()
            target=discounts if key=='discount' else numbers
            target.extend(value for value in values if str(value).strip())
    formats=[('.',None),(',',None),('.',','),(',','.'),('.',' '),(',',' ')]

    # Aday sayı biçimini örnek tutarlarda deneyip ayrıştırılmış değerleri karşılaştır.
    def parse_amounts(setting):
        decimal,thousands=setting
        candidate=ImportConfig(decimal=decimal,thousands=thousands,discount_unit='percent')
        amounts=tuple(parse_number(value,candidate) for value in numbers)
        rates=tuple(parse_number(value,candidate,discount=True) for value in discounts)
        return amounts,rates

    amount_format=_matching_format(formats,parse_amounts)
    if amount_format is None:
        messages.append('Sayı biçimi belirlenemedi. Ondalık ve binlik ayırıcıları kontrol edin.')
    else:
        config.decimal,config.thousands=amount_format
        _,rates=parse_amounts(amount_format)
        if any('%' in str(value) for value in discounts) or any(rate>0.01 for rate in rates):
            config.discount_unit='percent'
            if any(0<rate<=0.01 and '%' not in str(value) for value,rate in zip(discounts,rates)):
                messages.append('İndirim değerlerinin oran mı yüzde mi olduğunu kontrol edin.')

    if 'date' in config.mapping:
        dates=[str(value).strip() for value in raw[config.mapping['date']].dropna().unique()
               if not isinstance(value,(pd.Timestamp,datetime,date,np.datetime64)) and str(value).strip()]
        date_format=_matching_format(date_formats,lambda fmt: tuple(
            pd.to_datetime(value,format=fmt,errors='raise') for value in dates
        ))
        if date_format is None:
            messages.append('Tarih biçimi belirlenemedi. Tarih gösterimini seçin.')
        else:
            config.date_format=date_format

    config.mapping_reviewed=not messages
    return config,' '.join(messages)

# Her rapor yeteneği için hangi standart sütunların gerekli olduğunu belirtir.
REQUIREMENTS={
 'sales_summary':('sales',), 'time_sales':('sales','date'),
 'product_sales':('sales','product_key'), 'category_sales':('sales','category'),
 'region_sales':('sales','region'), 'profitability':('sales','profit'),
 'product_losses':('profit','product_key'), 'discount_comparison':('discount','profit'),
 'discount_profitability':('sales','profit','discount'),
}

# Hazır sütunlara bakarak hangi analizlerin çalışabileceğini listele.
def capabilities(frame,blocked=()):
    blocked=set(blocked);available=set(frame.columns)-blocked
    if 'product_id' in available or 'product' in available:available.add('product_key')
    result={}
    for name,required in REQUIREMENTS.items():
        missing=[c for c in required if c not in available]
        result[name]={'available':not missing,'missing_or_invalid_fields':missing}
    return result

def parse_source_date(value, date_format):
    """Tarih hücresini Excel değeri veya dosyanın belirttiği metin biçimiyle oku."""
    if value is None or pd.isna(value) or not str(value).strip():
        raise ValueError('Missing date.')
    if isinstance(value, (pd.Timestamp, datetime, date, np.datetime64)):
        parsed = pd.Timestamp(value)
    else:
        parsed = pd.to_datetime(str(value).strip(), format=date_format, errors='raise')
    if pd.isna(parsed):
        raise ValueError('Missing date.')
    return parsed


# Ham sütunları ortak alanlara dönüştür ve geçerli kayıtlarla veri kalitesi sonucunu üret.
def prepare(raw,config,*,require_sales=True):
    if not config.mapping_reviewed:raise ValueError('Mapping review is required before analysis. Confirm field meanings in the configuration or interface.')
    raw=raw.reset_index(drop=True)
    if require_sales and 'sales' not in config.mapping:raise ValueError('A reviewed mapping for sales is required.')
    missing=set(config.mapping.values())-set(raw.columns)
    if missing:raise ValueError(f'Mapped source columns not found: {sorted(missing)}')
    # Standart sütunlarla yeni tablo kurarken ham satırların konumunu koru. Sorun olduğunda kaynak satır bulunabilir.
    frame=pd.DataFrame(index=raw.index)
    issues=[];invalid=set();blocked=set()
    # Bir alan veya satır sorununu rapora eklenebilecek biçimde kaydet.
    def issue(level,name,index,message):
        issues.append({'severity':level,'field':name,'data_record':int(index)+1 if index is not None else None,'message':message})
    for name,column in config.mapping.items():
        series=raw[column]
        if name in FINANCIAL_FIELDS:
            values=[]
            for index,value in enumerate(series):
                if pd.isna(value) or not str(value).strip():
                    values.append(np.nan)
                    continue
                try:
                    values.append(parse_number(value,config))
                except ValueError as exc:
                    values.append(np.inf)
                    issue('warning',name,index,f'Financial amount could not be read: {exc}')
            frame[name]=values
        elif name in ('sales','profit','quantity','discount'):
            values=[]
            for index,value in enumerate(series):
                try:
                    num=parse_number(value,config,discount=name=='discount')
                    if name=='sales' and num<0 and not config.allow_returns:raise ValueError('Negative sales require explicit return handling.')
                    if name=='quantity' and (num%1!=0 or (num<0 and not config.allow_returns)):
                        raise ValueError('Quantity must be integer; negative quantities require return handling.')
                    if name=='discount' and not 0<=num<=1:raise ValueError('Discount is outside 0–1 after normalization.')
                    values.append(num)
                except ValueError as exc:
                    values.append(np.nan);invalid.add(index);issue('error',name,index,str(exc))
            frame[name]=values
        elif name=='date':
            values=[]
            for index,value in enumerate(series):
                try:
                    values.append(parse_source_date(value, config.date_format))
                except (ValueError,TypeError) as exc:
                    values.append(pd.NaT);invalid.add(index);issue('error',name,index,'Date does not match the explicit date format.')
            frame[name]=pd.to_datetime(values)
        else:
            frame[name]=series.astype('string').str.strip().replace('',pd.NA).to_numpy()
            if frame[name].isna().any():
                blocked.add(name);issue('warning',name,None,'Blank labels disable analyses requiring this field; no records are assigned invented labels.')
    duplicate_count=int(raw.duplicated().sum())
    if duplicate_count:issue('warning','records',None,f'{duplicate_count} fully repeated input records detected; no automatic deduplication is applied.')
    excluded=[]
    if invalid and config.invalid_rows=='exclude':
        excluded=sorted(i+1 for i in invalid);frame=frame.drop(index=sorted(invalid)).reset_index(drop=True)
        issue('warning','records',None,f'{len(excluded)} invalid records explicitly excluded. All metrics refer to the remaining records.')
    status='ready' if (not invalid or config.invalid_rows=='exclude') and len(frame)>0 else 'needs_attention'
    if not len(frame):issue('error','records',None,'No analyzable records remain.')
    if 'currency' in frame:
        if frame.currency.isna().any():
            status='needs_attention';issue('error','currency',None,'Currency labels may not be blank when a currency column is mapped.')
        if config.currency and frame.currency.dropna().nunique()>0 and not frame.currency.dropna().eq(config.currency).all():
            status='needs_attention';issue('error','currency',None,'Configured currency conflicts with the source currency column.')
    elif 'sales' in frame and not config.currency:
        issue('warning','currency',None,'Currency is unspecified; amounts are labelled as source units, not dollars.')
    if config.allow_returns and 'sales' in frame and frame.sales.lt(0).any():
        issue('warning','sales',None,'Returns are included as signed sales; negative values are retained and net totals can be zero or negative.')
    if 'order_id' in frame and 'order_id' not in blocked:
        keys=[c for c in ('date','region','currency') if c in frame and c not in blocked]
        for key in keys:
            if frame.groupby('order_id')[key].nunique().gt(1).any():
                issue('warning','order_id',None,f'Some order identifiers span multiple {key} values. Order counts use distinct provided identifiers, not inferred transactions.')
    numeric_invalid={i['field'] for i in issues if i['severity']=='error' and i['data_record'] is not None}
    enabled=capabilities(frame,blocked | (numeric_invalid if config.invalid_rows=='stop' else set()))
    if 'date' in frame and frame.date.notna().all() and len(frame):
        observed=frame.date.dt.to_period('M').nunique()
        expected=len(pd.period_range(frame.date.min().to_period('M'),frame.date.max().to_period('M'),freq='M'))
        if observed<expected:issue('warning','date',None,f'{expected-observed} unobserved calendar months are not filled with zero sales.')
    return {'status':status,'frame':frame,'issues':issues,'capabilities':enabled,
            'input_rows':len(raw),'analyzed_rows':len(frame) if status=='ready' else 0,
            'excluded_records':excluded,'duplicate_records_retained':int(raw.drop(index=sorted(invalid) if config.invalid_rows=='exclude' else []).duplicated().sum()),'blocked_fields':sorted(blocked)}

# Dosyanın sütunlarını incele, inceleme bilgisi ve eşleme önerisi döndür.
def inspect_file(path,config=None):
    config=config or ImportConfig()
    # Önizleme ve eşleme önerisi için önce dosyanın özgün sütunlarını oku.
    raw=read_input(path,config)
    return {'file':Path(path).name,'rows':len(raw),'columns':list(raw.columns),
            'preview':raw.head(5).to_dict(orient='records'),**suggest_mapping(raw.columns)}
