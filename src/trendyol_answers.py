"""Yüklenmiş Trendyol verisine Türkçe soru ve genel bakış: API'nin iki okuma ucu.

Soru iki adımda cevaplanır:
  1. Model aracı seçer. Ağ isteği saniyeler sürer; bu sırada hesaplama kuyruğu tutulmaz. Modele yalnızca soru metni,
     araç tanımı ve sohbetin son turları (soru + seçilen araç) gider; dosyanın satırları ve rakamlar gitmez.
  2. Python hesaplar ve metni yazar: kuyrukta, ayrı süreçte, süre ve bellek sınırıyla.
Genel bakış modele gitmez ve soru cevaplarıyla aynı fonksiyonları kullanır: iki ekranda aynı rakam farklı çıkmaz.
"""
from datetime import timedelta, timezone
import logging
from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from .answer_selection import (_group_totals, _in, _month_end, _month_table, _months, _number, _rank_table, _rate,
                               _returned, _sold, _span, load_frame)
from .answer_writer import suffix
from .contracts import ContractModel, Count, Number
from .contracts_v2 import (ButtonAction, Month, MoneyRow, MonthRow, RankTable, Returned, Selection, Span, Text,
                           UnknownRows)
from .date_text import day_words
from .money_selection import _receipt
from .query_money import SPECS, _in as _money_in, _rows, _tl, _value, unknown_rows
from .resources import ResourceLimit, execute
from .sales_tools import answer_with_tools, plan_question
from .trendyol_money_table import read_money_table

TURKEY = timezone(timedelta(hours=3))  # "bugün" ve "dün" satıcının gününe göre; Türkiye'de yaz saati yok
TOP_PRODUCTS = 5
MODEL_DOWN = 'Şu an sorunuzu işleyemiyorum. Birazdan yeniden dener misiniz?'
NOT_ANSWERED = 'Bu soruyu cevaplayamadım. Başka bir şekilde sorar mısınız?'
SALES_BASIS = ('Satışlar sipariş tarihine göre, iadeler düşülmeden yazıldı; iade, satıldığı siparişin gününe sayılır. '
               'Bir sipariş ekstreye birkaç gün sonra geçer; dosyanın son günlerindeki satışlar eksik olabilir.')
PAYOUT_BASIS = ('Hakediş ekstredeki işlem tarihine göre yazıldı; bu yüzden aynı ayın satışı iki yerde biraz farklı '
                'olabilir. Bu para kâr değil; ürünleri alırken ödediğiniz para henüz düşülmedi.')

QuestionText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class AnswerRefused(Exception):
    """Kullanıcıya gösterilecek Türkçe metin, istemcinin ayırt edeceği kod ve HTTP durumu."""

    def __init__(self, code, text, status):
        super().__init__(code)
        self.code, self.text, self.status = code, text, status


class TrendyolQuestion(ContractModel):
    question: QuestionText
    new_conversation: bool = False  # True: önceki sorular unutulur ("Peki Ekim?" onlara bağlanmaz)


class AnswerButton(ContractModel):
    """Ekran düğmeye basılınca label'ı soru olarak gönderir; action='upload_file' ise yükleme ekranını açar."""
    label: Text
    action: ButtonAction | None = None
    period: Span | None = None
    compare_to: Span | None = None


class PeriodOption(ContractModel):
    """Dönemi söylenmemiş "Ne kadar sattım?": seçilebilecek bir dönem ve rakamı."""
    label: Text
    span: Span
    metric: Literal['sales', 'units', 'orders', 'profit']
    value: Number
    remaining: Number | None = None


class TrendyolAnswer(ContractModel):
    """text: cümleler, tablo satırları olmadan. selection: rakamlar, tablo ve grafik tarifi (table, chart); yalnızca
    yeni kalıpla yazılan cevaplarda. Yoksa cevabın tamamı text'tedir."""
    schema_version: Literal[1] = 1
    status: Literal['ok', 'partial', 'unavailable', 'needs_clarification']
    text: Text
    buttons: list[AnswerButton] = []
    details: str | None = None
    selection: Selection | None = None
    period_options: list[PeriodOption] = []


class OverviewSales(ContractModel):
    amount: Number               # iadeler düşülmeden
    units: Count
    orders: Count
    returned: Returned | None    # None: iade yok
    remaining: Number            # iadelerden sonra kalan
    return_rate: Number | None   # iade edilen adet ÷ satılan adet, yüzde


class OverviewPayout(ContractModel):
    """Hakediş ve para akışı. flow: satıştan hakedişe inen kalemler, işaretli; toplamı amount.
    deduction_rate: Trendyol'un kestikleri ÷ (satış − iade), yüzde; ikisi de ekstreden, aynı tarih esasıyla."""
    amount: Number
    flow: list[MoneyRow]
    other_items: list[Text]
    deductions: Number
    deduction_rate: Number | None
    unknown_rows: UnknownRows | None


class TrendyolOverview(ContractModel):
    """Açılış ekranı. period: rakamların dönemi; months ve monthly her zaman dosyanın tamamı."""
    schema_version: Literal[1] = 1
    period: Span
    months: list[Month]
    unfinished_month: Month | None  # dosyanın son günü ayın sonu değilse o ay
    sales: OverviewSales
    payout: OverviewPayout | None   # None: dönemde ekstre hareketi yok
    monthly: list[MonthRow]
    top_products: RankTable | None
    notes: list[Text]


def _earlier_note(tables, first_month):
    """Ekstreden önce verilmiş siparişlerin satışı rakamlara girmez; tutarı açıkça yazılır."""
    first_day = f'{first_month}-01'
    frame = load_frame(tables.returns_path, tables.config)
    earlier = float(_sold(frame[frame.date < first_day]).sales.sum())
    if not earlier:
        return []
    return [f'Ekstrenizde {suffix(day_words(first_day), "abl")} önce verilmiş siparişlerden {_tl(earlier)} satış da var. '
            f'O ayların yalnızca bir kısmı bu dosyada olduğu için satış rakamlarına katılmadı.']


def _rounded(value):
    """Kuruşun altındaki toplama artıkları (105954.04999999996) dışarı verilmez."""
    if isinstance(value, dict):
        return {key: _rounded(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_rounded(item) for item in value]
    return round(value, 2) if isinstance(value, float) else value


def _sentences(result):
    """Metnin cümleleri. Tablo satırları (" · ", cümle gibi noktayla bitmez) selection'da zaten var."""
    text = result['text']
    selection = result.get('selection')
    if not selection or not (selection.get('table') or selection.get('chart')):
        return text
    return '\n'.join(line for line in text.splitlines() if line.strip() and (' · ' not in line or line.endswith('.')))


def answer_question(question, choice, tables, reference_date, history):
    """Seçilmiş aracı çalıştır → (cevap, sohbetin yeni hâli). Ayrı süreçte çalışır; modele gitmez."""
    result = answer_with_tools(question, tables.path, tables.config, reference_date, choice=choice, present=True,
                               returns_rule=tables.returns_rule, money_path=tables.money_path,
                               returns_path=tables.returns_path, history=history)
    labels = result.get('buttons') or []
    specs = result.get('button_specs') or [{}] * len(labels)
    answer = TrendyolAnswer(
        status=result['status'], text=_sentences(result), details=result.get('details'),
        buttons=[AnswerButton(label=label, **spec) for label, spec in zip(labels, specs, strict=True)],
        selection=_rounded(result.get('selection')),
        period_options=[PeriodOption(**_rounded({key: value for key, value in option.items() if key != 'period'}))
                        for option in result.get('period_options') or []])
    return answer, result['conversation']


def _overview_sales(frame, period):
    rows = _in(frame, period['start'], period['end'])
    sold, returned = _sold(rows), _returned(frame, period)
    back, units = _rate(frame, period)
    return {'amount': _number(sold.sales.sum()), 'units': units, 'orders': int(sold.order_id.nunique()),
            'returned': returned, 'remaining': _number(rows.sales.sum()),
            'return_rate': _number(round(back * 100 / units, 1)) if units else None}


def _overview_payout(money, period):
    spec = SPECS['payout']
    rows = _money_in(_rows(money, spec, False), period['start'], period['end'])
    if rows.empty:
        return None
    flow, others = _receipt(rows)
    amount = _value(rows, spec)
    kept = float(rows.loc[rows['item'].isin(['sales', 'returns']), 'amount'].sum())
    unknown = unknown_rows(money, period)
    return {'amount': _number(amount), 'flow': flow, 'other_items': others, 'deductions': _number(kept - amount),
            'deduction_rate': _number(round((kept - amount) * 100 / kept, 1)) if kept > 0 else None,
            'unknown_rows': {**unknown, 'amount': _number(unknown['amount'])} if unknown else None}


def build_overview(tables, month=None):
    """Açılış ekranının rakamları; dosyada olmayan ay için None. Ayrı süreçte çalışır."""
    frame, money = load_frame(tables.path, tables.config), read_money_table(tables.money_path)
    days = [*frame.date, *money['date']]
    start, end = min(days).date().isoformat(), max(days).date().isoformat()
    months = _months(start, end)
    if month is not None and month not in months:
        return None
    period = (_span(start, end) if month is None else
              _span(max(start, f'{month}-01'), min(end, _month_end(month).isoformat())))
    whole = _span(f'{months[0]}-01', _month_end(months[-1]).isoformat())
    top = _group_totals(frame, period, 'product').sort_values(['sales', 'label'], ascending=[False, True])
    return TrendyolOverview.model_validate(_rounded({
        'period': period, 'months': months, 'unfinished_month': months[-1] if end < whole['end'] else None,
        'sales': _overview_sales(frame, period), 'payout': _overview_payout(money, period),
        'monthly': _month_table(frame, whole, 'sales')['rows'],
        'top_products': _rank_table(top.head(TOP_PRODUCTS), 'sales') if not top.empty else None,
        'notes': [SALES_BASIS, *_earlier_note(tables, months[0]), PAYOUT_BASIS]}))


class TrendyolAnswers:
    """TrendyolStore'daki verinin üstünde çalışır. transport testlerde modelin yerine geçer."""

    def __init__(self, store, computation, clock, limits, transport=None):
        self._store, self._computation = store, computation
        self._clock, self._limits, self._transport = clock, limits, transport

    def ask(self, context, body):
        self._store.tables(context)  # dosya eksikse modele hiç gitme
        history = [] if body.new_conversation else self._store.conversation(context)
        choice = self._choose(body.question, history)
        with self._computation(context, self._limits.query_seconds):
            tables = self._store.tables(context)  # model beklenirken silinmiş ya da yenilenmiş olabilir
            try:
                answer, conversation = execute(answer_question, body.question, choice, tables,
                                               self._clock().astimezone(TURKEY).date(), history)
            except ResourceLimit:
                raise  # süre ve bellek sınırları kendi HTTP durumunu taşır
            except (KeyError, TypeError, ValueError) as exc:
                # Kayda yalnızca hatanın türü: mesajı soru metni ya da ürün adı içerebilir.
                logging.getLogger(__name__).error('Question could not be answered: %s', type(exc).__name__)
                raise AnswerRefused('not_answered', NOT_ANSWERED, 422) from None
            self._store.save_conversation(context, conversation)
        return answer

    def _choose(self, question, history):
        logger = logging.getLogger(__name__)
        try:
            return plan_question(question, transport=self._transport, history=history)
        except RuntimeError as exc:  # bağlantı mesajında yalnızca HTTP durumu var
            logger.error('Model request failed: %s', exc)
        except ValueError:
            logger.error('Model reply was not usable, or the API key is missing.')
        raise AnswerRefused('model_unavailable', MODEL_DOWN, 503)

    def overview(self, context, month=None):
        with self._computation(context, self._limits.query_seconds):
            found = execute(build_overview, self._store.tables(context), month)
        if found is None:
            raise AnswerRefused('unknown_month', 'Ekstrenizde bu ay yok.', 404)
        return found
