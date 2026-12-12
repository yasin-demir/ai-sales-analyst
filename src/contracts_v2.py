"""İkinci sürüm sözleşmeler: query tool yolunun istek ve yanıt şemaları.

v1 (contracts.py) API yolunun sözleşmesidir ve değişmez. v2 sohbetin kullandığı query yolunu kapsar; ortak taban
(ContractModel: bilinmeyen alan yok, katı tipler, sonsuz sayı yok) v1'den gelir.

İlke: girdi esnek, çıktı katı. Modelden gelen argümanları sales_tools._query_call toparlar (metin olarak gelen sayı,
boş alanlar, JSON metni olarak gelen nesne). QueryRequest toparlanmış çağrıyı doğrular: buradan geçemeyen bir çağrı
toparlayıcıdaki bir hatadır ve hiçbir hesap çalışmaz.

Dönem formunun anlamını (ay 1-12 mi, tarih gerçek mi, gelecekte mi) period_resolver denetler ve sorun varsa
kullanıcıya sorar. Bu yüzden PeriodForm yalnızca türü katı denetler; diğer alanlar olduğu gibi çözümleyiciye gider.
"""
from typing import Annotated, Literal

from pydantic import ConfigDict, Field, StrictBool, field_validator, model_validator

from .contracts import ContractModel, ISODate, Month, Text

# sales_tools'taki listelerle aynı olmalı (test_contracts_v2 bunu denetler). Buradan içe aktarılmıyor: sales_tools
# bu dosyayı kullanıyor, döngü olmasın.
QueryMetric = Literal['sales', 'units', 'profit', 'returns', 'orders', 'margin', 'avg_order_value', 'return_rate']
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
# türetilir; sonuçlar birbirini ezmez. Kararlar: learning/V2_GECIS_PLANI.md, bölüm 3b.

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

