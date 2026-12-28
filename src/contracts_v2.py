"""İkinci sürüm sözleşmeler: query tool yolunun istek ve yanıt şemaları.

v1 (contracts.py) API yolunun sözleşmesidir ve değişmez. v2 sohbetin kullandığı query yolunu kapsar; ortak taban
(ContractModel: bilinmeyen alan yok, katı tipler, sonsuz sayı yok) v1'den gelir.

İlke: girdi esnek, çıktı katı. Modelden gelen argümanları sales_tools._query_call toparlar (metin olarak gelen sayı,
boş alanlar, JSON metni olarak gelen nesne). QueryRequest toparlanmış çağrıyı doğrular: buradan geçemeyen bir çağrı
toparlayıcıdaki bir hatadır ve hiçbir hesap çalışmaz.

Dönem formunun anlamını (ay 1-12 mi, tarih gerçek mi, gelecekte mi) period_resolver denetler ve sorun varsa
kullanıcıya sorar. Bu yüzden PeriodForm yalnızca türü katı denetler; diğer alanlar olduğu gibi çözümleyiciye gider.
"""
import re
from typing import Annotated, Literal

from pydantic import ConfigDict, Field, StrictBool, field_validator, model_validator

from .contracts import ContractModel, ISODate, Month, Number, Text

# sales_tools'taki listelerle aynı olmalı (test_contracts_v2 bunu denetler). Buradan içe aktarılmıyor: sales_tools
# bu dosyayı kullanıyor, döngü olmasın.
QueryMetric = Literal['sales', 'units', 'profit', 'returns', 'orders', 'margin', 'avg_order_value', 'return_rate',
                      'payout', 'commission', 'shipping', 'discounts', 'tax', 'store_fees',
                      'deductions']
PeriodType = Literal['relative_month', 'relative_day', 'date', 'month', 'year', 'year_to_date', 'range', 'last_n',
                     'same_days_last_month', 'unspecified']
GroupBy = Literal['product', 'category', 'region', 'month']
Breakdown = Literal['product', 'category', 'region']
FilterField = Literal['product', 'category', 'region']
MAX_LIMIT = 50
MAX_BREAKDOWN = 10


class PeriodForm(ContractModel):
    """Modelin doldurduğu dönem formu. Tür katı; diğer alanların anlamı period_resolver'ın işi."""
    model_config = ConfigDict(extra='allow')

    type: PeriodType


class QueryRequest(ContractModel):
    """Toparlanmış query çağrısı. Yalnızca gerçekten kullanılan alanlar yazılır (model_dump(exclude_unset=True))."""
    metric: QueryMetric
    period: PeriodForm
    compare_to: PeriodForm | None = None
    group_by: GroupBy | None = None
    breakdown: Breakdown | None = None
    order: Literal['desc', 'asc'] | None = None
    limit: Annotated[int, Field(strict=True, ge=1, le=MAX_LIMIT)] | None = None
    only: Literal['negative', 'positive'] | None = None
    sort_by: Literal['change'] | None = None  # 'value' varsayılandır ve yazılmaz
    filters: dict[FilterField, Annotated[list[Text], Field(min_length=1)]] | None = None

    # Alanların birlikte anlamlı olduğu durumlar: toparlayıcı bu kurallara uygun çağrı üretmeli.
    @model_validator(mode='after')
    def consistent(self):
        ranking = self.group_by in ('product', 'category', 'region')
        if self.compare_to is not None and self.compare_to.type == 'unspecified':
            raise ValueError("compare_to 'unspecified' means no comparison; omit it.")
        if self.breakdown is not None and self.group_by != 'month':
            raise ValueError('breakdown is only used with group_by=month.')
        if (self.order is None) != (self.limit is None):
            raise ValueError('order and limit are given together.')
        if (ranking or self.breakdown is not None) != (self.order is not None):
            raise ValueError('order and limit belong to rankings and breakdowns only.')
        if self.breakdown is not None and self.limit > MAX_BREAKDOWN:
            raise ValueError(f'A breakdown shows at most {MAX_BREAKDOWN} groups.')
        if not ranking and (self.only is not None or self.sort_by is not None):
            raise ValueError('only and sort_by belong to rankings only.')
        if self.sort_by == 'change' and self.compare_to is None:
            raise ValueError('sort_by=change needs compare_to.')
        if self.filters is not None:
            if not self.filters:
                raise ValueError('Empty filters are omitted.')
            for items in self.filters.values():
                if len(set(items)) != len(items) or any(item != item.strip() for item in items):
                    raise ValueError('Filter values are unique and trimmed.')
        return self

    def as_call(self):
        """sales_tools'un kullandığı sade sözlük: yalnızca yazılmış alanlar."""
        return self.model_dump(mode='json', exclude_unset=True)


def parse_query_call(call):
    """Toparlanmış çağrı sözlüğünü doğrula ve aynı biçimde geri ver. Uymazsa pydantic ValidationError (ValueError)."""
    return QueryRequest.model_validate(call).as_call()


# --- 2. adım: sonuç durumu, kapsam ve zarf ----------------------------------------------------------------------
#
# Bir sonucun durumu şu sırayla belirlenir (answer_v2.result_state):
#   unsupported > outside_file > no_records > insufficient_data > ok
# Cevap sayılan durumlar ok ve no_records'tur ("bu dönemde kayıt yok" da bir cevaptır). Zarf durumu sonuçlardan
# türetilir; sonuçlar birbirini ezmez.

ResultState = Literal['ok', 'no_records', 'outside_file', 'unsupported', 'insufficient_data']
UnsupportedReason = Literal['missing_field', 'order_format', 'not_implemented', 'not_computable']
EnvelopeStatus = Literal['answered', 'partial', 'not_answered', 'needs_clarification']
ANSWERED_STATES = frozenset({'ok', 'no_records'})


def envelope_status(states):
    """Zarf durumu: hepsi cevap → answered, bir kısmı → partial, hiçbiri → not_answered; sonuç yoksa netleştirme."""
    if not states:
        return 'needs_clarification'
    answered = [state in ANSWERED_STATES for state in states]
    return 'answered' if all(answered) else 'partial' if any(answered) else 'not_answered'


class Span(ContractModel):
    start: ISODate
    end: ISODate

    @model_validator(mode='after')
    def ordered(self):
        if self.start > self.end:
            raise ValueError('Start date must not exceed end date.')
        return self


class Coverage(ContractModel):
    """İstenen dönem ile dosyanın tarih aralığı. Dosya dışı aylar ile dosya içindeki kayıtsız aylar ayrı tutulur.

    months_without_records: dosyanın aralığında olup hiç kaydı olmayan aylar. Bunun satışsız bir ay mı yoksa eksik
    veri mi olduğu bilinmez; sözleşme sıfır satış iddiasında bulunmaz.
    """
    requested: Span
    file: Span
    overlaps_file: StrictBool
    clipped_to_file: StrictBool
    months_outside_file: list[Month]
    months_without_records: list[Month]

    @model_validator(mode='after')
    def consistent(self):
        req, file = self.requested, self.file
        if self.overlaps_file != (req.start <= file.end and req.end >= file.start):
            raise ValueError('overlaps_file must match the two date ranges.')
        if self.clipped_to_file != (req.start < file.start or req.end > file.end):
            raise ValueError('clipped_to_file must match the two date ranges.')
        for months in (self.months_outside_file, self.months_without_records):
            if months != sorted(set(months)) or any(not req.start[:7] <= m <= req.end[:7] for m in months):
                raise ValueError('Months are unique, sorted and inside the requested period.')
        if set(self.months_outside_file) & set(self.months_without_records):
            raise ValueError('A month is either outside the file or without records, not both.')
        if any(file.start[:7] <= m <= file.end[:7] for m in self.months_outside_file):
            raise ValueError('A month inside the file range is not outside the file.')
        if not self.overlaps_file and self.months_without_records:
            raise ValueError('A period outside the file has no months without records.')
        return self


class Result(ContractModel):
    """Bir araç çağrısının sonucu. data/presentation sonraki adımlarda eklenecek."""
    state: ResultState
    reason: UnsupportedReason | None = None
    request: QueryRequest
    coverage: Coverage | None  # tarih sütunu okunamıyorsa None
    compare_coverage: Coverage | None = None

    @model_validator(mode='after')
    def consistent(self):
        if (self.state == 'unsupported') != (self.reason is not None):
            raise ValueError('reason is given exactly when the state is unsupported.')
        if (self.request.compare_to is None) != (self.compare_coverage is None) and self.coverage is not None:
            raise ValueError('compare_coverage is given exactly when the request compares two periods.')
        if self.state == 'insufficient_data' and self.request.compare_to is None:
            raise ValueError('insufficient_data applies only to comparisons.')
        if self.coverage is not None:
            if self.state == 'outside_file' and self.coverage.overlaps_file:
                raise ValueError('outside_file requires a period outside the file.')
            if self.state in ('ok', 'no_records', 'insufficient_data') and not self.coverage.overlaps_file:
                raise ValueError('A period outside the file is outside_file.')
        elif self.state == 'outside_file':
            raise ValueError('outside_file needs coverage.')
        if self.state == 'ok' and self.compare_coverage is not None and any(
                not cov.overlaps_file or cov.months_outside_file or cov.months_without_records
                for cov in (self.coverage, self.compare_coverage) if cov is not None):
            raise ValueError('A comparison with missing months in either period is insufficient_data, not ok.')
        return self


class Clarification(ContractModel):
    missing: Literal['period', 'filter', 'other']
    message: Text


class AnswerResponse(ContractModel):
    schema_version: Literal[2]
    question: Text
    status: EnvelopeStatus
    clarification: Clarification | None
    results: list[Result]

    @field_validator('schema_version', mode='before')
    @classmethod
    def strict_version(cls, value):  # v1 tabanındaki aynı adlı doğrulayıcıyı (yalnızca 1) geçersiz kılar
        if type(value) is not int or value != 2:
            raise ValueError('schema_version must be the integer 2.')
        return value

    @model_validator(mode='after')
    def consistent(self):
        if self.status != envelope_status([result.state for result in self.results]):
            raise ValueError('Envelope status must follow from the result states.')
        if (self.status == 'needs_clarification') != (self.clarification is not None):
            raise ValueError('clarification is given exactly when the status is needs_clarification.')
        return self



# --- 3. adım: seçim (yuvalar) ------------------------------------------------------------------------------------
#
# Cevabın uzunluğunu denetim değil yapı sınırlar (13 Aralık 2026 kararı, eval/ALTIN_CEVAPLAR.md "Kalıp"). Python
# soruyu hesaplar, türün sabit yuvalarını doldurur; metni tür başına tek şablon yazar; model metin yazmaz.
#
#   answer      cevap yuvası: sorulan rakam(lar). Tek rakamlı türlerde 1–2 rakam (ör. 4 sipariş + 1.410 TL),
#               liste türlerinde etiketli rakamlar (ürün ya da ay). Liste satırları metin satırı sayılmaz.
#   comparison  kıyas yuvası, en fazla bir tane: eski → yeni, normal aralık ya da serinin en yüksek/en düşük ayı.
#   note        tek not: adaylardan önceliği en yüksek olan (NOTE_PRIORITY, sonra tutarın büyüklüğü).
#   hidden_notes seçilmeyen notlar: kaybolmaz, ayrıntıda durur.
#   chart       türden belirlenir (CHART_FOR); tek rakamda ve veri olmayan durumda grafik yok.
#   buttons     cevabın doğal devamı, 1–2 tane.
#
# Böylece metin en fazla 3 satırdır: cevap + kıyas + not. Tür × durum: "veri yok" bir tür değil, durumdur
# (ResultState); her tür her durumda yer alabilir, durum yuvaları boşaltır. unsupported bir seçim üretmez
# (netleştirme yolu). Testler metne değil bu yuvalara bakar.

AnswerKind = Literal['count', 'total', 'ratio', 'comparison', 'ranking', 'distribution', 'trend', 'breakdown']
SelectionState = Literal['ok', 'no_records', 'outside_file', 'insufficient_data']
SINGLE_KINDS = frozenset({'count', 'total', 'ratio', 'comparison'})   # cevap yuvası 1–2 etiketsiz rakam
LIST_KINDS = frozenset({'ranking', 'distribution', 'trend', 'breakdown'})         # cevap yuvası etiketli rakam listesi
ChartType = Literal['line', 'lines', 'hbar', 'pair', 'bars']
CHART_FOR = {'trend': 'line', 'ranking': 'hbar', 'distribution': 'hbar', 'comparison': 'pair', 'breakdown': 'lines'}
NOTE_PRIORITY = ('missing_months', 'loss', 'change_cause')  # 1. rakamı yanlış gösteren eksik veri, 2. zarar, 3. neden
LOSS_THRESHOLD = 100  # TL; bundan küçük zarar not olmaz
# Dönem toplamında önceki döneme göre değişim: en az %10 ve (tutarda) en az 500 TL değilse "hemen hemen aynı" yazılır
# ve değişimin nedeni aranmaz (17 Aralık 2026 kalıbı, "Tespit seçimi").
CHANGE_MIN_SHARE = 0.10
CHANGE_MIN_AMOUNT = 500


def significant(metric, before, after):
    """Değişim "hemen hemen aynı"dan büyük mü: en az %10 ve tutarda en az CHANGE_MIN_AMOUNT."""
    diff = abs(after - before)
    if before == 0:
        return diff > 0
    return diff >= CHANGE_MIN_SHARE * abs(before) and (metric not in ('sales', 'profit') or diff >= CHANGE_MIN_AMOUNT)


ButtonAction = Literal['show_orders', 'show_products', 'show_loss_products', 'show_changed_products',
                       'pick_month', 'show_period', 'compare', 'upload_file', 'monthly_rate', 'rate_ranking']
MAX_BUTTONS = 2


class Figure(ContractModel):
    """Bir rakam. value None yalnızca aylık seride kaydı olmayan aydır (0 değil, boşluk)."""
    metric: QueryMetric
    value: Number | None
    label: Text | None = None  # ürün adı ya da '2026-09' biçiminde ay; tek rakamda yok
    series: Text | None = None  # çok çizgili grafikte çizginin adı (ürün, kategori, şehir); label o zaman ay


class Change(ContractModel):
    """Eski → yeni. Fark ve yüzde buradan hesaplanır, ayrıca saklanmaz.

    asked_period: sorulan kıyas dönemi, gün sayısı farklı olduğu için yalnızca aynı uzunluktaki başı alındıysa
    ("bu ay geçen aya göre": 8 günlük Aralık, Kasım'ın 1–8 günleriyle). before_period o zaman bu baştır."""
    type: Literal['change']
    metric: QueryMetric
    before: Number
    after: Number
    before_period: Span
    after_period: Span
    asked_period: Span | None = None

    @model_validator(mode='after')
    def aligned(self):
        if self.asked_period is not None and not (
                self.asked_period.start == self.before_period.start <= self.before_period.end
                < self.asked_period.end):
            raise ValueError('An aligned comparison uses the start of the asked period.')
        return self


class TypicalRange(ContractModel):
    """"Normalde günde 3–4 sipariş": dayanak dönemindeki günlük değerin olağan aralığı."""
    type: Literal['typical_range']
    metric: QueryMetric
    low: Number
    high: Number
    basis: Span

    @model_validator(mode='after')
    def ordered(self):
        if self.low > self.high:
            raise ValueError('low must not exceed high.')
        return self


class Extremes(ContractModel):
    """Serinin en yüksek ve en düşük ayı, son ayın yönü (bir önceki kayıtlı aya göre)."""
    type: Literal['extremes']
    highest: Month
    lowest: Month
    last_direction: Literal['up', 'down', 'flat']


class MissingMonths(ContractModel):
    """Rakamı eksik gösteren veri: dosyada kaydı olmayan aylar (months) ve sorulan dönemin dosya dışında kalan
    ayları (outside_file, ör. "yılbaşından beri" sorusunda dosya Haziran'da başlıyorsa Ocak–Mayıs). Tek not."""
    type: Literal['missing_months']
    months: list[Month] = []
    outside_file: list[Month] = []

    @model_validator(mode='after')
    def not_empty(self):
        if not self.months and not self.outside_file:
            raise ValueError('A missing data note names at least one month.')
        return self


class Loss(ContractModel):
    type: Literal['loss']
    label: Text
    value: Number  # eksi tutar

    @model_validator(mode='after')
    def large_enough(self):
        if self.value > -LOSS_THRESHOLD:
            raise ValueError(f'A loss note needs a loss of at least {LOSS_THRESHOLD}.')
        return self


class ChangeCause(ContractModel):
    type: Literal['change_cause']
    label: Text
    value: Number  # değişime katkı (eksi ya da artı)
    before: Number | None = None  # ürünün iki dönemdeki kendi rakamı: cümle artışı toplamla karıştırmasın (27 Aralık)
    after: Number | None = None


Comparison = Annotated[Change | TypicalRange | Extremes, Field(discriminator='type')]
Note = Annotated[MissingMonths | Loss | ChangeCause, Field(discriminator='type')]


def note_rank(note):
    """Küçük olan önce seçilir: önce tür önceliği, aynı türde büyük tutar. note: sözleşme nesnesi ya da sözlüğü."""
    if isinstance(note, dict):
        return NOTE_PRIORITY.index(note['type']), -abs(note.get('value', 0))
    return NOTE_PRIORITY.index(note.type), -abs(getattr(note, 'value', 0))


class Chart(ContractModel):
    type: ChartType
    figures: Annotated[list[Figure], Field(min_length=1)]


class Button(ContractModel):
    action: ButtonAction
    period: Span | None = None
    compare_to: Span | None = None

    @model_validator(mode='after')
    def consistent(self):
        if (self.period is not None) != (self.action in ('show_period', 'compare', 'rate_ranking')):
            raise ValueError('period is given exactly for show_period, compare and rate_ranking.')
        if (self.compare_to is not None) != (self.action == 'compare'):
            raise ValueError('compare_to is given exactly for compare.')
        return self


MAX_TABLE_ROWS = 6  # en fazla 6 ürün; daha çoksa ilk 5 + tek "Diğer" satırı


class TableRow(ContractModel):
    """Ürün tablosunda bir satır: iadeler düşülmeden adet ve tutar, ayrıca dönemde iade edilen adet.
    products: satırın topladığı ürün sayısı; 1'den büyükse satır "Diğer" satırıdır."""
    label: Text
    units: Annotated[int, Field(ge=0)]
    sales: Number
    returned_units: Annotated[int, Field(ge=0)] = 0
    orders: Annotated[int, Field(ge=0)] | None = None  # sipariş sıralamasında grubun sipariş sayısı
    returned_sales: Number = 0  # iade edilenlerin tutarı (artı); satırın kalanı sales − returned_sales (18 Aralık)
    products: Annotated[int, Field(ge=1)] = 1


class ProductTable(ContractModel):
    """Sayı ve tutar cevabının altındaki tablo (17 Aralık 2026 kalıbı): dönemde satılan ürünler, tutara göre sıralı.
    Web'de bir gün için tablo, daha uzun dönem için yatay çubuk olarak çizilir; veri aynıdır.
    others: "Diğer" satırının topladığı ürünler, tek tek ve aynı sırayla (27 Aralık); ekran isteyince açar."""
    type: Literal['products']
    rows: Annotated[list[TableRow], Field(min_length=1, max_length=MAX_TABLE_ROWS)]
    others: list[TableRow] = []

    @model_validator(mode='after')
    def other_last(self):
        if any(row.products > 1 for row in self.rows[:-1]):
            raise ValueError('Only the last row gathers other products.')
        last = self.rows[-1]
        if self.others and (len(self.others), sum(row.units for row in self.others),
                            sum(row.returned_units for row in self.others)) != (
                last.products, last.units, last.returned_units):
            raise ValueError('The other products add up to the last row.')
        return self


class RankTable(ContractModel):
    """Sıralama cevabının tablosu (17 Aralık 2026 kalıbı): sıradaki gruplar, iadeler düşülmeden adet ve tutar."""
    type: Literal['ranking']
    rows: Annotated[list[TableRow], Field(min_length=1)]

    @model_validator(mode='after')
    def no_other(self):
        if any(row.products > 1 for row in self.rows):
            raise ValueError('A ranking lists groups one by one.')
        return self


class MonthRow(ContractModel):
    """Trend tablosunda bir ay: iadeler düşülmeden adet ve tutar; kaydı olmayan ayda ikisi de boş."""
    label: Month
    units: Annotated[int, Field(ge=0)] | None
    sales: Number | None
    orders: Annotated[int, Field(ge=0)] | None = None  # yalnızca sipariş trendinde
    returned_units: Annotated[int, Field(ge=0)] = 0
    returned_sales: Number = 0  # o ay satılıp iade edilenler (artı); ayın kalanı sales − returned_sales


class MonthTable(ContractModel):
    """Trend cevabının tablosu (17 Aralık 2026 kalıbı): tam aylar sırayla, kayıtsız ay boş satır."""
    type: Literal['months']
    rows: Annotated[list[MonthRow], Field(min_length=1)]


class BreakdownRow(ContractModel):
    """Aylık kırılımda bir grup: tablonun aylarıyla aynı sırada değerler; dosyada kaydı olmayan ay boş."""
    label: Text
    values: list[Number | None]
    units: list[Annotated[int, Field(ge=0)] | None] | None = None  # satış kırılımında ay ay adet (18 Aralık)
    returned_sales: list[Number | None] | None = None  # satış kırılımında ay ay iade tutarı (artı; 22 Aralık)


class BreakdownMove(ContractModel):
    """İlk ve son kayıtlı ay arasında en çok artan ya da düşen grup."""
    label: Text
    before: Number
    after: Number


class BreakdownTable(ContractModel):
    """Aylık kırılım (17 Aralık 2026): grup başına tam aylar. Satış, adet, sipariş iadeler düşülmeden; kâr düşülmüş.
    picked: soru belli sayıda grup istediyse (en çok satan 3 ürün) o sayı; en çok artan/düşen bu gruplar içinden."""
    type: Literal['breakdown']
    metric: QueryMetric
    group: Literal['product', 'category', 'region']
    months: Annotated[list[Month], Field(min_length=2)]
    rows: Annotated[list[BreakdownRow], Field(min_length=1)]
    rise: BreakdownMove | None = None
    fall: BreakdownMove | None = None
    picked: Annotated[int, Field(ge=1)] | None = None

    @model_validator(mode='after')
    def consistent(self):
        if self.months != sorted(set(self.months)) or any(len(row.values) != len(self.months) for row in self.rows):
            raise ValueError('Breakdown rows follow the table months.')
        if (self.rise is not None and self.rise.after <= self.rise.before) or (
                self.fall is not None and self.fall.after >= self.fall.before):
            raise ValueError('The riser rose and the faller fell.')
        return self


class RateChangeRow(ContractModel):
    """Oran kıyasında bir grup: iki dönemin oranı (yüzde, bir ondalık); dönemde satışı yoksa boş."""
    label: Text
    before: Number | None
    after: Number | None


class RateChangeTable(ContractModel):
    """Gruplu oran kıyası (19 Aralık 2026): kategori, şehir ya da ürün başına kâr marjı veya iade oranı, iki dönem;
    en çok artandan en çok düşene. rose / fell: bu yönde değişen grup sayısı (tablo en fazla 6'sını gösterir).
    only: tek yön soruldu ('marjı düşen kategoriler'); tablo yalnız o yöndekiler, en çok değişen önce. O yönde grup
    yoksa tablo bütün grupları gösterir, metin "hiçbirinde düşmedi" der."""
    type: Literal['rate_changes']
    metric: Literal['margin', 'return_rate', 'avg_order_value']
    group: Literal['product', 'category', 'region']
    rows: Annotated[list[RateChangeRow], Field(min_length=1, max_length=MAX_TABLE_ROWS)]
    rose: Annotated[int, Field(ge=0)]
    fell: Annotated[int, Field(ge=0)]
    only: Literal['drop', 'rise'] | None = None


class ProfitChangeTable(ContractModel):
    """Kâr kıyası (19 Aralık 2026): ürün başına iki dönemin kârı (iadeler düşülmüş, eksi = zarar), en çok artandan en
    çok düşene; 6'dan çok değişen ürün varsa en çok artan 3 ve en çok düşen 3. rose / fell: kârı artan / düşen ürün
    sayısı. Bir dönemde satışı olmayan ürün o dönemde 0."""
    type: Literal['profit_changes']
    group: Literal['product', 'category', 'region'] = 'product'
    rows: Annotated[list[RateChangeRow], Field(min_length=1, max_length=MAX_TABLE_ROWS)]
    rose: Annotated[int, Field(ge=0)]
    fell: Annotated[int, Field(ge=0)]


class ReturnRow(ContractModel):
    """İade tablosunda bir ürün: dönemde satılan adet (iadeler düşülmeden), iade adedi ve iade tutarı.
    sold_units None: iadeler geldikleri güne göre sayıldı; satışları başka ayda olabilir, "kaç taneden" denmez."""
    label: Text
    sold_units: Annotated[int, Field(ge=0)] | None = None
    returned_units: Annotated[int, Field(ge=1)]
    returned_sales: Number
    products: Annotated[int, Field(ge=1)] = 1


class ReturnTable(ContractModel):
    """İade oranı cevabının tablosu (17 Aralık 2026 kalıbı): iade gelen ürünler, iade tutarına göre; ilk 5 + Diğer."""
    type: Literal['returns']
    rows: Annotated[list[ReturnRow], Field(min_length=1, max_length=MAX_TABLE_ROWS)]

    @model_validator(mode='after')
    def other_last(self):
        if any(row.products > 1 for row in self.rows[:-1]):
            raise ValueError('Only the last row gathers other products.')
        return self


class ReturnMonthRow(ContractModel):
    """Aylık iade tablosunda bir ay; ekstrede hiç kaydı olmayan ayda ikisi de boş."""
    label: Month
    returned_units: Annotated[int, Field(ge=0)] | None
    returned_sales: Number | None


class ReturnMonthTable(ContractModel):
    """Ay ay iade (28 Aralık 2026): tam aylarda geri gelen adet ve tutar, geldikleri güne göre."""
    type: Literal['return_months']
    rows: Annotated[list[ReturnMonthRow], Field(min_length=2)]


class ReturnChangeRow(ContractModel):
    """İade kıyasında bir ürün (kategori, şehir): iki dönemde geri gelen adet."""
    label: Text
    before: Annotated[int, Field(ge=0)]
    after: Annotated[int, Field(ge=0)]


class ReturnChangeTable(ContractModel):
    """Gruplu iade kıyası (28 Aralık 2026): adedi değişenler, değişimin büyüklüğüne göre. rose / fell: iadesi artan /
    azalan grup sayısı (tablo en fazla 6'sını gösterir)."""
    type: Literal['return_changes']
    group: Literal['product', 'category', 'region']
    rows: Annotated[list[ReturnChangeRow], Field(min_length=1, max_length=MAX_TABLE_ROWS)]
    rose: Annotated[int, Field(ge=0)]
    fell: Annotated[int, Field(ge=0)]


class ProfitRow(ContractModel):
    """Kâr tablosunda bir ürün: iadeler düşüldükten sonra elde kalan adet ve kâr (eksi = zarar)."""
    label: Text
    units: int
    profit: Number
    products: Annotated[int, Field(ge=1)] = 1
    sales: Number | None = None  # satırın satışı, iadeler düşülmüş (18 Aralık); dosyada satış yoksa None


class ProfitTable(ContractModel):
    """Kâr cevabının tablosu (17 Aralık 2026 kalıbı): zarar edenler üstte (büyük zarar önce), sonra kâra göre;
    ilk 5 + Diğer."""
    type: Literal['profits']
    rows: Annotated[list[ProfitRow], Field(min_length=1, max_length=MAX_TABLE_ROWS)]

    @model_validator(mode='after')
    def other_last(self):
        if any(row.products > 1 for row in self.rows[:-1]):
            raise ValueError('Only the last row gathers other products.')
        return self


class MoneyRow(ContractModel):
    """Para tablosunda bir satır: fişte bir kalem (sales, returns, commission…) ya da üründe kesinti tutarı.
    amount işaretli: fişte gelir artı, kesinti eksi; ürün tablosunda kesinti artı yazılır."""
    label: Text
    amount: Number
    products: Annotated[int, Field(ge=1)] = 1
    before: Number | None = None  # hakediş kıyasında (19 Aralık) aynı kalemin önceki dönemdeki tutarı


class MoneyTable(ContractModel):
    """Para cevabının tablosu (17 Aralık 2026 kalıbı). receipt: hakediş fişi (kalemler, sonu hakediş);
    products: kesintinin ürünlere göre dağılımı, ilk 5 + Diğer; deductions: toplam kesintinin kalemleri (artı yazılır)."""
    type: Literal['receipt', 'money_products', 'deductions']
    rows: Annotated[list[MoneyRow], Field(min_length=1)]
    other_items: list[Text] = []  # fişte "Diğer kesintiler" satırının topladığı kalemler (tax, discounts…)

    @model_validator(mode='after')
    def other_last(self):
        if any(row.products > 1 for row in self.rows[:-1]):
            raise ValueError('Only the last row gathers other products.')
        if self.type == 'money_products' and len(self.rows) > MAX_TABLE_ROWS:
            raise ValueError(f'A product table has at most {MAX_TABLE_ROWS} rows.')
        return self


class PayoutRow(ContractModel):
    """Bir ürünün hesaba bıraktığı tutar (eksi olabilir) ve dönemdeki adetleri, işlem gününe göre. returned: dönemde
    gelen iade (satışı önceki dönemde olabilir); returned_later: dönemde satılıp dönemden sonra iade edilen. Tabloda
    adet yoksa üçü de None."""
    label: Text
    amount: Number
    sold: Annotated[int, Field(ge=0)] | None = None
    returned: Annotated[int, Field(ge=0)] | None = None
    returned_later: Annotated[int, Field(ge=0)] | None = None


class PayoutTable(ContractModel):
    """Ürünlere göre hakediş (27 Aralık 2026): dönemde hareketi olan bütün ürünler, en çok bırakandan eksiye düşene.
    total: hesaba geçen tutar (ekstre) = ürünlerin toplamı + unassigned (ürüne bağlanamayan kesintiler); other_items
    bunlardan ürünlerde hiç bulunmayan kalemlerin adları (tax, service…). later_amount: dönemde satılıp sonradan iade
    edilenlerin tutarı (artı)."""
    type: Literal['payout_products']
    rows: Annotated[list[PayoutRow], Field(min_length=1)]
    total: Number
    unassigned: Number
    later_amount: Number = 0
    other_items: list[Text] = []

    @model_validator(mode='after')
    def one_by_one(self):
        amounts = [row.amount for row in self.rows]
        if amounts != sorted(amounts, reverse=True):
            raise ValueError('A payout table lists products largest first.')
        if abs(sum(amounts) + self.unassigned - self.total) >= 0.01:
            raise ValueError('Products and the unassigned part add up to the total.')
        return self


class MarginRow(ContractModel):
    """Kâr marjı tablosunda bir ürün: iadeler düşüldükten sonra elde kalan adet, satış ve kâr (eksi = zarar)."""
    label: Text
    units: int
    sales: Number
    profit: Number
    products: Annotated[int, Field(ge=1)] = 1


class MarginTable(ContractModel):
    """Kâr marjı cevabının tablosu (17 Aralık 2026 kalıbı): zarar edenler üstte, sonra kâra göre; ilk 5 + Diğer."""
    type: Literal['margins']
    rows: Annotated[list[MarginRow], Field(min_length=1, max_length=MAX_TABLE_ROWS)]

    @model_validator(mode='after')
    def other_last(self):
        if any(row.products > 1 for row in self.rows[:-1]):
            raise ValueError('Only the last row groups other products.')
        return self


class RatioBasis(ContractModel):
    """Oranın dayandığı rakamlar (17 Aralık 2026). Kâr marjı: kâr ve iadelerden sonra kalan satış. Ortalama sipariş
    tutarı: iadeler düşülmeden satış ve sipariş sayısı."""
    sales: Number
    profit: Number | None = None
    orders: Annotated[int, Field(ge=1)] | None = None


class RatePair(ContractModel):
    """Komisyonun satışa oranı (yüzde, bir ondalık): önceki ve şimdiki dönem."""
    before: Number
    after: Number


class ChangeRow(ContractModel):
    """Kıyasta bir ürün: iki dönemde iadeler düşülmeden adet ve tutar."""
    label: Text
    before_units: Annotated[int, Field(ge=0)]
    before_sales: Number
    after_units: Annotated[int, Field(ge=0)]
    after_sales: Number
    # Sipariş sayısı kıyasında (şehir ya da kategori bazında) iki dönemin sipariş sayısı.
    before_orders: Annotated[int, Field(ge=0)] | None = None
    after_orders: Annotated[int, Field(ge=0)] | None = None


class ChangeTable(ContractModel):
    """Kıyas cevabının altındaki tablo (17 Aralık 2026 kalıbı): farkı en çok yapan ürünler (gruplu kıyasta
    kategoriler ya da şehirler), farka göre.
    total: iki dönemin tüm ürünleriyle toplamı (metin "48 ürün sattınız: 16.930 TL" bunu yazar).
    others: gruplu kıyasta rows'a sığmayan değişen gruplar, aynı sırayla (27 Aralık); ekran isteyince açar."""
    type: Literal['product_changes']
    rows: Annotated[list[ChangeRow], Field(min_length=1, max_length=MAX_TABLE_ROWS - 1)]
    total: ChangeRow
    others: list[ChangeRow] = []


class Returned(ContractModel):
    """Dönemde iade edilen: adet ve tutar (artı). label: iade tek üründense onun adı."""
    units: Annotated[int, Field(ge=1)]
    sales: Number
    label: Text | None = None


class ScopeFilter(ContractModel):
    """Cevabın süzgeci: alan ve dosyadaki etiketler ('region', ['İstanbul', 'Ankara'])."""
    field: FilterField
    labels: Annotated[list[Text], Field(min_length=1)]


class UnknownRows(ContractModel):
    """Dönemde ekstrenin tanımadığımız türden satırları: sayısı ve tutarların mutlak toplamı."""
    rows: Annotated[int, Field(ge=1)]
    amount: Number


class Selection(ContractModel):
    """Bir sonucun yuvaları. period: cevabın kapsadığı dönem (dosya dışıysa istenen dönem); file: dosyanın aralığı.

    Sayı ve tutar cevabı (17 Aralık 2026 kalıbı): satış iadeler düşülmeden; table dönemin ürünleri, returned dönemde
    iade edilenler (22 Aralık 2026: satış tutarı yazan her cevapta iade ve kalan da yazılır; kırılımda returned ilk
    sıradaki grubun son ayı); standing ay dosyadaki en iyi ya da en zayıf tam aysa. Üçü yalnızca sayı ve tutar cevabında."""
    kind: AnswerKind
    state: SelectionState
    period: Span
    file: Span
    answer: list[Figure]
    comparison: Comparison | None = None
    note: Note | None = None
    hidden_notes: list[Note] = []
    chart: Chart | None = None
    table: (ProductTable | ChangeTable | RankTable | MonthTable | ReturnTable | ProfitTable | MoneyTable | PayoutTable | MarginTable
            | BreakdownTable | RateChangeTable | ProfitChangeTable | ReturnMonthTable | ReturnChangeTable | None) = None
    commission_rate: RatePair | None = None
    returned: Returned | None = None
    before_returned: Returned | None = None  # kıyasta önceki dönemin iadeleri (22 Aralık)
    standing: Literal['best', 'worst'] | None = None
    unfinished_month: Month | None = None  # trendde sorulan dönemin içinde olup henüz bitmediği için listede olmayan ay
    other_leader: Figure | None = None  # sıralamada öbür ölçüde (tutar ↔ adet) ilk olan, listedeki ilkten farklıysa
    # Gruplu kıyas ("düşen / artan ürünler", "kategorilere göre Ekim'e göre"): grup, yön ve bu yönde değişen grup
    # sayısı (tablo en fazla 5'ini gösterir). İki yön birden sorulduysa yön toplamın yönüdür, others karşı yöndeki
    # grup sayısıdır; tek yönde others yok.
    group: Literal['product', 'category', 'region'] | None = None
    direction: Literal['drop', 'rise'] | None = None
    movers: Annotated[int, Field(ge=0)] | None = None
    others: Annotated[int, Field(ge=0)] | None = None
    # Süzgeçli soru (17 Aralık): bölge, kategori, ürün; cevabın ilk satırı süzgeci söyler.
    scope: list[ScopeFilter] = []
    # Kâr marjı ve ortalama sipariş tutarı (17 Aralık): oranın dayandığı rakamlar; kıyasta önceki dönemin de.
    basis: RatioBasis | None = None
    before_basis: RatioBasis | None = None
    # Para cevabının güvenilirliği (22 Aralık). estimated: 'answer' cevabın rakamı, 'table' yalnızca ürün dağılımı
    # tahmini; None kesin. unknown_rows: rakamı değiştirebilecek tanınmayan satırlar.
    estimated: Literal['answer', 'table'] | None = None
    unknown_rows: UnknownRows | None = None
    # İade oranı sıralamasına girmeyen, az satılmış grup sayısı (28 Aralık).
    too_few: Annotated[int, Field(ge=1)] | None = None
    # İade oranı sorulup oran yerine iade adedi sıralandıysa (28 Aralık): yeterince satılan grup sayısı, 0 ya da 1.
    enough_sold: Literal[0, 1] | None = None
    # Ortalama sipariş tutarı sıralamasında dönemdeki bütün grupların sayısı: liste hepsini göstermiyorsa "en düşük" denmez.
    # Hakediş fişindeki satış (ekstre günü), sipariş gününe göre satışı tutmuyor mu: cevap nedenini söyler.
    sales_day_differs: bool = False
    # Aylık iade gidişinde bitmemiş ayda şimdiye kadar gelen adet: listede olmayan iadeler gizli kalmasın.
    unfinished_returns: Annotated[int, Field(ge=0)] | None = None
    ranked_from: Annotated[int, Field(ge=1)] | None = None
    buttons: Annotated[list[Button], Field(max_length=MAX_BUTTONS)]

    @model_validator(mode='after')
    def consistent(self):
        kind, state, answer = self.kind, self.state, self.answer
        if self.enough_sold is not None and not (state == 'ok' and kind == 'ranking' and answer[0].metric == 'returns'):
            raise ValueError('Too few sales for rates belongs to a ranking of returns.')
        if self.standing is not None and not (state == 'ok' and kind in ('count', 'total')):
            raise ValueError('Standing belongs to a count or total answer.')
        if self.returned is not None and not (
                (state == 'ok' and kind in ('count', 'total', 'ratio', 'comparison', 'ranking', 'breakdown'))
                or state == 'insufficient_data'):
            raise ValueError('Returns belong to an answer that states sales or returns.')
        if self.before_returned is not None and not (state == 'ok' and kind == 'comparison'):
            raise ValueError('Returns of the previous period belong to a comparison.')
        table_kind = {'product_changes': ('comparison',), 'ranking': ('ranking',), 'months': ('trend',), 'return_months': ('trend',), 'return_changes': ('comparison',),
                      'returns': ('ratio', 'total', 'ranking', 'comparison'), 'margins': ('ratio', 'ranking'), 'profits': ('total', 'ranking'), 'receipt': ('total',), 'deductions': ('total',),
                      'money_products': ('total', 'ranking'), 'payout_products': ('ranking',), 'breakdown': ('breakdown',),
                      'rate_changes': ('comparison',), 'profit_changes': ('comparison',)}.get(
            self.table.type, ('count', 'total')) if self.table is not None else None
        if self.table is not None and not (state == 'ok' and kind in table_kind):
            raise ValueError('A product table belongs to a count or total answer, a change table to a comparison, '
                             'a rank table to a ranking.')
        if self.kind == 'breakdown' and state == 'ok' and (self.table is None or self.table.type != 'breakdown'):
            raise ValueError('An answered breakdown carries its month table.')
        if (self.direction is None) != (self.group is None) or (
                self.others is not None and self.direction is None):
            raise ValueError('A grouped comparison names its group and direction.')
        if (self.direction is None) != (self.movers is None) or (
                self.direction is not None and not (state == 'ok' and kind == 'comparison')):
            raise ValueError('Direction and movers come together, in a comparison.')
        ratio = answer[0].metric if answer and answer[0].metric in ('margin', 'avg_order_value') else None
        if (self.basis is not None or self.before_basis is not None) and not (
                state == 'ok' and ratio and kind in ('ratio', 'comparison') and self.basis is not None):
            raise ValueError('A ratio basis belongs to an answered margin or average order value.')
        if (self.before_basis is None) != (kind != 'comparison') and self.basis is not None:
            raise ValueError('A ratio comparison carries both bases; a single ratio only its own.')
        if self.scope and not (state == 'ok' and kind in ('count', 'total', 'comparison', 'ratio', 'breakdown',
                                                          'ranking', 'trend')):
            raise ValueError('A filter scope belongs to an answered count, total or comparison.')
        if self.other_leader is not None and not (state == 'ok' and kind == 'ranking' and self.other_leader.label
                                                  and self.other_leader.label != answer[0].label):
            raise ValueError('The other leader belongs to a ranking and differs from the first row.')
        # Durum yuvaları boşaltır.
        if state in ('outside_file', 'no_records'):
            if answer or self.comparison is not None or self.chart is not None:
                raise ValueError(f'{state} has no answer, comparison or chart.')
        elif not answer:
            raise ValueError(f'{state} needs an answer.')
        if state == 'insufficient_data':
            if kind != 'comparison':
                raise ValueError('insufficient_data applies only to comparisons.')
            if self.comparison is not None:
                raise ValueError('insufficient_data gives no comparison: a missing month fakes a change.')
        if kind == 'comparison' and state == 'ok' and (self.comparison is None or self.comparison.type != 'change'):
            raise ValueError('A comparison answer needs a change.')
        # Cevap yuvasının biçimi türden gelir.
        if kind in SINGLE_KINDS and (len(answer) > 2 or any(f.label is not None for f in answer)):
            raise ValueError('A single-figure answer has at most two unlabeled figures.')
        if kind in LIST_KINDS and any(f.label is None for f in answer):
            raise ValueError('A list answer labels every figure.')
        if kind == 'trend':
            months = [f.label for f in answer]
            if any(not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', m) for m in months) or months != sorted(set(months)):
                raise ValueError('A trend lists unique months in order.')
        gaps = [f.label for f in answer if f.value is None]
        if gaps and kind != 'trend':
            raise ValueError('Only a monthly series has months without records.')
        # Kıyas yuvasının türü.
        if self.comparison is not None:
            allowed = {'trend': {'extremes'}, 'comparison': {'change'}}.get(
                kind, {'change', 'typical_range'} if kind in SINGLE_KINDS else set())
            if self.comparison.type not in allowed:
                raise ValueError(f'A {kind} answer cannot carry a {self.comparison.type} comparison.')
            if self.comparison.type == 'extremes':
                known = [(f.value, f.label) for f in answer if f.value is not None]
                last = known[-1][0] - known[-2][0] if len(known) > 1 else 0
                direction = 'up' if last > 0 else 'down' if last < 0 else 'flat'
                if (self.comparison.highest, self.comparison.lowest, self.comparison.last_direction) != (
                        max(known)[1], min(known)[1], direction):
                    raise ValueError('Extremes must follow from the series.')
        # Tek not: eksik veri varsa not odur; seçilmeyenler ayrıntıda, seçilenden önce gelemez.
        if gaps and (self.note is None or self.note.type != 'missing_months' or not set(gaps) <= set(self.note.months)):
            raise ValueError('Months without records in the answer are the note.')
        # Satış/sipariş/adet toplamında (17 Aralık kalıbı) zarar notları ayrıntıya gider: soru satış, metin değişimin
        # nedenini yazar. Orada zarar notu hiç seçilmez; diğer notlarda öncelik sırası geçerli.
        sales_total = (state == 'ok' and kind in ('count', 'total', 'comparison', 'ranking', 'trend', 'ratio')
                       and bool(answer)
                       and answer[0].metric in ('sales', 'orders', 'units', 'return_rate'))
        ranked = [n for n in self.hidden_notes if not (sales_total and n.type == 'loss')]
        if sales_total and self.note is not None and self.note.type == 'loss':
            raise ValueError('A sales total keeps loss notes in the details.')
        if ranked and self.note is None:
            raise ValueError('Hidden notes need a chosen note.')
        if any(note_rank(hidden) < note_rank(self.note) for hidden in ranked):
            raise ValueError('The note is the highest-priority candidate.')
        # Grafik türden gelir.
        expected = None
        if state == 'ok':
            expected = CHART_FOR.get(kind)
            if kind == 'comparison' and self.direction is not None:  # gruplu kıyas: grup başına fark çubukları
                expected = 'hbar' if self.table is not None else None
        elif state == 'insufficient_data':
            expected = 'bars'  # kıyas yok; aylık seride eksik ay görünsün
        if (self.chart.type if self.chart else None) != expected:
            raise ValueError(f'A {kind} answer in state {state} has chart {expected}.')
        # Değişen ürünler cevabında düğme yok: "Ürünlere göre göster" kıyası unutup dönemin satışlarını açıyordu (27 Aralık).
        if not self.buttons and self.direction is None:
            raise ValueError('An answer has a next step.')
        actions = [button.action for button in self.buttons]
        if len(set(actions)) != len(actions):
            raise ValueError('Buttons are distinct.')
        return self
