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

from pydantic import ConfigDict, Field, model_validator

from .contracts import ContractModel, Text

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
