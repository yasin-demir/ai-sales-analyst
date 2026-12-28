"""Native tool calling katmanı. Model OpenRouter üzerinden çağrılır; mesajlar OpenAI formatındadır.

Model yalnızca aşağıdaki kayıtlı araçlardan birini (veya birkaçını) seçer ve kullanıcının
söylediği dönemi bir forma yazar. Formu tarihe çevirmeyi ve bütün hesapları Python yapar; model
sayı üretmez, kod çalıştırmaz, kayıt dışı fonksiyon çağıramaz.
"""
from dataclasses import replace
from datetime import date, timedelta
import json
import re

from .importing import normalized, order_options, parse_source_date, read_input
from .answer_details import accepts_details, show_details
from .answer_detail_parts import write_details
from .answer_package import build_package, package_text
from .answer_selection import _full_months, _months, load_frame, order_day_sales, select as select_slots
from .money_selection import select_money
from .answer_v2 import build as build_v2
from .answer_v2_text import coverage_notes, insufficient_text, no_records_text, outside_text
from .answer_writer import (BUTTON_TEXT, caution_lines, is_day_answer, is_sales_pair, month_name, pair_order, period_name,
                            second_figure_line, write as write_slots, write_pair, write_sales_pair)
from .contracts_v2 import CHANGE_MIN_AMOUNT, parse_query_call
from .insights import build_insights, insight_lines
from .late_orders import add_warning, empty_answer, options_warning, plain_warning
from .llm_openrouter import build_payload as _openrouter_payload, send
from .order_counts import order_count_answer
from .period_comparison import compare_answers
from .period_profit import period_profit_answer
from .period_quantity import period_quantity_answer
from .period_resolver import (PERIOD_TYPES, UNITS, PeriodError, align_period_years, ensure_question_months_used,
                              ensure_question_years_used, is_complete_month, resolve_period_spec)
from .period_sales import period_sales_answer
from .presentation import DETAIL_PHRASES, present as present_answer, presentable
from .query_money import MONEY_METRICS, money_result, unknown_rows
from .trendyol_money_table import read_money_table
from .trendyol_sales_table import RETURNS_RULE as TRENDYOL_RETURNS
from .query_breakdown import BREAKDOWN_LIMIT, MAX_BREAKDOWN, breakdown_trend_answer, grouped_compare_answer
from .query_filters import FILTER_FIELDS, FilterError, filter_note, resolve_filters
from .query_rank import SIGNS, ranked_answer
from .query_ratios import RATIOS, compare_ratios, ratio_answer, ratio_ranked_answer, ratio_trend_answer
from .query_trend import MONTH_NAMES, month_runs, joined, trend_answer
from .short_names import shorten
from .returns import counts_by_return_day, frame_by_return_day, product_returns_answer, return_days
from .summary import summarize as summarize_answer, with_summary


_DAY_FORM = {
    'type': 'object',
    'properties': {'month': {'type': 'integer', 'minimum': 1, 'maximum': 12},
                   'day': {'type': 'integer', 'minimum': 1, 'maximum': 31},
                   'year': {'type': 'integer'}},
    'required': ['month', 'day'],
}
PERIOD_DESCRIPTION = (
    "Kullanıcının söylediği dönem. Tarih hesaplama; yalnızca söyleneni forma yaz, yılı yalnızca söylendiyse yaz. "
    "relative_month + months_ago: bu ay=0, geçen ay=1, 3 ay önce=3. "
    "relative_day + days_ago: bugün=0, dün=1, 7 gün önce=7 (tek gün). "
    "date + month + day: '18 Kasım' → month=11, day=18. "
    "month + month: 'Mart' → month=3, 'Ocak 2025' → month=1, year=2025. "
    "year + year: '2025 yılında'. "
    "year_to_date: 'yılbaşından beri', 'bu yıl'. "
    "range + start + end (her biri month, day): '1-15 Ekim arası'. "
    "last_n + n + unit (day, week, month): 'son 7 gün', 'son 2 hafta', 'son 3 ay'. "
    "same_days_last_month: 'geçen ayın aynı günleri'. "
    "unspecified: soruda dönem yoksa; bu ayı veya bugünü varsayma."
)
_PERIOD_FIELDS = {
            'type': {'type': 'string', 'enum': list(PERIOD_TYPES)},
            'months_ago': {'type': 'integer', 'minimum': 0},
            'days_ago': {'type': 'integer', 'minimum': 0},
            'year': {'type': 'integer'},
            'month': {'type': 'integer', 'minimum': 1, 'maximum': 12},
            'day': {'type': 'integer', 'minimum': 1, 'maximum': 31},
            'start': _DAY_FORM,
            'end': _DAY_FORM,
            'n': {'type': 'integer', 'minimum': 1},
            'unit': {'type': 'string', 'enum': list(UNITS)},
}
COMPARE_DESCRIPTION = (
    "Yalnızca kullanıcı iki dönemi karşılaştırmak isterse doldur ('geçen aya göre', 'dünle bugün farkı', "
    "'Mart ile Nisan'); karşılaştırılan ÖNCEKİ/ikinci dönemi period ile aynı formda yaz. "
    "'Bu ay geçen aya göre' → period: relative_month months_ago=0, compare_to: relative_month months_ago=1. "
    "Yeni dönem söylenmeden 'geçen aya göre' denirse de yeni dönem BU AYDIR (months_ago=0). "
    "'Ekim'i Eylül'e göre' → period: month month=10, compare_to: month month=9 (ay adı varsa month tipini kullan). "
    "'Bu ay, geçen ayın aynı günlerine göre' → period: relative_month months_ago=0, compare_to: same_days_last_month. "
    "Karşılaştırma yoksa bu alanı hiç yazma."
)
# Ölçü → (period_comparison'daki karşılaştırma anahtarı, Python hesabı). Hesap fonksiyonları ölçü katmanıdır:
# her biri kendi kurallarını (iade/iptal ayrımı, benzersiz sipariş kimliği, eksik gider uyarısı) bilir.
METRICS = {
    # Sipariş biçimi (order_options) dosya ayarından gelir: tutar sipariş başına tekrar ediyorsa bir kez sayılır,
    # sipariş numarası yoksa satırlar veya günlük özet sütunu sayılır.
    'sales': ('get_total_sales',
              lambda ctx, period: period_sales_answer(
                  ctx['path'], ctx['config'], period, returns_rule=ctx.get('returns_rule'),
                  sales_total_per_order=order_options(ctx['config'])['sales_total_per_order'])),
    'units': ('get_units_sold',
              lambda ctx, period: period_quantity_answer(ctx['path'], ctx['config'], period,
                                                         returns_rule=ctx.get('returns_rule'),
                                                         completed_month=ctx['period_rule'] == 'complete_month')),
    'profit': ('get_net_profit',
               lambda ctx, period: period_profit_answer(
                   ctx['path'], ctx['config'], period, returns_rule=ctx.get('returns_rule'),
                   sales_total_per_order=order_options(ctx['config'])['sales_total_per_order'])),
    'returns': ('get_returns',
                lambda ctx, period: product_returns_answer(ctx['path'], ctx['config'], period,
                                                           ctx.get('returns_rule'),
                                                           known_days=ctx.get('known_days', ()))),
    'orders': ('get_order_count',
               lambda ctx, period: order_count_answer(ctx['path'], ctx['config'], period,
                                                      allow_average=ctx.get('returns_rule') is None,
                                                      **order_options(ctx['config']))),
}
# Oranlar (query_ratios): karşılaştırma anahtarı yok, iki dönemi compare_ratios kıyaslar.
for _ratio in RATIOS:
    METRICS[_ratio] = (None, lambda ctx, period, metric=_ratio: ratio_answer(
        ctx['path'], ctx['config'], period, metric, returns_rule=ctx.get('returns_rule')))
# Para ölçüleri (query_money) satış dosyasından değil ekstrenin para tablosundan hesaplanır; run_tool_calls onları
# ayrı daldan çalıştırır.
for _money in MONEY_METRICS:
    METRICS[_money] = (None, None)
GROUP_BY = ('product', 'category', 'region', 'month')
BREAKDOWNS = ('product', 'category', 'region')
ORDERS = ('desc', 'asc')
SORTS = ('value', 'change', 'drop', 'rise')
# Model "düşen ürünler"de yönü (order) ve süzgeci (only) birlikte kurmakta sık yanılıyor (eval #75, #77): tek değer
# yön ile süzgeci birlikte taşır; çağrı içeride sort_by=change + order + only olur.
CHANGE_DIRECTIONS = {'drop': ('asc', 'negative'), 'rise': ('desc', 'positive')}
MAX_LIMIT = 50

METRIC_DESCRIPTION = (
    "Hangi ölçü. sales = satış TUTARI, ciro ('ne kadar sattım', 'kaç liralık', 'en çok satan'). "
    "units = satılan ürün ADEDİ ('kaç tane', 'kaç ürün/parça sattım'); 'en çok satan' units değil sales. "
    "profit = kâr veya zarar ('ne kadar kazandım', 'kârım ne', 'zarar ettiren', 'kâr getiren'). "
    "returns = iade edilen ürünler, iade adedi ve tutarı (oran için return_rate). "
    "orders = SİPARİŞ sayısı ('kaç sipariş'). "
    "margin = kâr MARJI yüzdesi ('kâr marjım', 'yüzde kaç kâr ediyorum', 'en kârlı oranlı ürün'). "
    "avg_order_value = sipariş başına ORTALAMA tutar ('ortalama sepet', 'sipariş başına ne kadar'). "
    "return_rate = iade ORANI yüzdesi ('iade oranım', 'yüzde kaçı iade geliyor'). "
    "payout = pazaryerinden ELİNE/HESABINA GEÇEN para, hakediş ('hesabıma ne yatacak', 'elime ne geçti', "
    "'bana ne kaldı', 'Trendyol'dan ne alacağım'). commission = kesilen KOMİSYON. shipping = KARGO gideri. discounts = kupon ve "
    "indirimler ('ne kadar indirim yaptım'). tax = STOPAJ, e-ticaret stopajı. store_fees = mağaza geneli kesintiler "
    "(platform hizmet bedeli, reklam, ceza, uluslararası hizmet bedeli). "
    "deductions = TOPLAM KESİNTİ, hepsi birlikte ('ne kadar kesinti oldu')."
)
GROUP_BY_DESCRIPTION = (
    "Yalnızca kullanıcı ürün, kategori, bölge veya ay BAZINDA döküm/sıralama isterse yaz: "
    "'en çok satan ürünler' → product, 'kategorilere göre satış' → category, 'bölgelere göre', 'hangi şehirde' → "
    "region, "
    "'aylık satış trendi', 'ay ay kâr', 'satışlarım aylara göre nasıl gidiyor' → month. "
    "Tek bir toplam soruluyorsa hiç yazma. Ürün/kategori bazında iki dönem karşılaştırması ('ürünlerin satışı geçen "
    "aya göre nasıl değişti') için group_by=product ve compare_to birlikte yazılır."
)
BREAKDOWN_DESCRIPTION = (
    "Yalnızca group_by=month ile: aylık seyir her ürün/kategori/bölge için AYRI AYRI isteniyorsa yaz. "
    "'Ürün bazında aylık satış', 'kategorilerin ay ay kârı', 'her bölgenin aylık sipariş sayısı' → "
    "group_by=month, breakdown=product/category/region. 'En çok satan 3 ürünün aylık trendi' → group_by=month, "
    "breakdown=product, limit=3 (sıralama değil: her ürünün ay ay değeri istenir). "
    "Tek bir ürünün trendi için breakdown değil filters kullan."
)
FILTERS_DESCRIPTION = (
    "Yalnızca kullanıcı belirli bir ürün, kategori veya bölgeyi (şehir) sorarsa yaz; adı kullanıcının yazdığı gibi, "
    "eksiz yaz. 'Ankara'da Kasım satışı' → region: ['Ankara']. 'Masa Lambası'ndan ne kadar sattım' → "
    "product: ['Masa Lambası']. 'Mutfak kategorisinin kârı' → category: ['Mutfak']. "
    "'İstanbul ve İzmir' → region: ['İstanbul', 'İzmir']. Filtre yoksa bu alanı hiç yazma."
)
ORDER_DESCRIPTION = (
    "Yalnızca group_by (ay hariç) veya breakdown ile: desc = en çok / en yüksek (varsayılan), asc = en az / en düşük. "
    "'En az satan ürünler' → asc. 'En çok zarar ettiren ürünler' → metric=profit, order=asc."
)
ONLY_DESCRIPTION = (
    "Yalnızca group_by (ay hariç) ile ve kullanıcı listeyi açıkça süzmek isterse yaz. negative = yalnızca zararda / "
    "eksi olanlar, positive = yalnızca kârda / artı olanlar. 'Sadece zarar eden ürünleri listele', 'zararda olan "
    "kategoriler hangileri' → metric=profit, group_by=product/category, only=negative. 'Kâr eden bölgeler' → "
    "only=positive. düşen/artan ürünler için only değil sort_by=drop/rise yaz."
)
SORT_BY_DESCRIPTION = (
    "Yalnızca group_by (ay hariç) ve compare_to BİRLİKTE yazıldığında: value = yeni dönemin değerine göre sırala "
    "(varsayılan, yazma). drop = yalnızca DÜŞENLER, en çok düşen önce; rise = yalnızca ARTANLAR, en çok artan önce; "
    "change = iki yön birlikte, farka göre. drop ve rise ile order ve only yazma. 'Geçen aya göre en çok düşen 5 "
    "ürün' → sort_by=drop, limit=5 (sayıyı limit'e yaz). 'Ekim'e göre Kasım'da satışı düşen ürünler' → sort_by=drop. 'Ekim'e göre en çok "
    "artan kategoriler' → sort_by=rise. 'Ürünlerim geçen aya göre nasıl değişti' → sort_by=change."
)
LIMIT_DESCRIPTION = (
    "Yalnızca group_by (ay hariç) veya breakdown ile, kaç ürün/grup: 'en çok satan 5 ürün' → 5, 'en çok düşen 3 ürün' "
    "→ 3 (sort_by ile de). Sayı söylenmediyse "
    "yazma (sıralamada 10, breakdown'da 5 gösterilir)."
)

QUERY_PARAMETERS = {
    'type': 'object',
    'properties': {
        'metric': {'type': 'string', 'enum': list(METRICS), 'description': METRIC_DESCRIPTION},
        'period': {'type': 'object', 'description': PERIOD_DESCRIPTION,
                   'properties': _PERIOD_FIELDS, 'required': ['type']},
        'compare_to': {'type': 'object', 'description': COMPARE_DESCRIPTION,
                       'properties': _PERIOD_FIELDS, 'required': ['type']},
        'group_by': {'type': 'string', 'enum': list(GROUP_BY), 'description': GROUP_BY_DESCRIPTION},
        'breakdown': {'type': 'string', 'enum': list(BREAKDOWNS), 'description': BREAKDOWN_DESCRIPTION},
        'order': {'type': 'string', 'enum': list(ORDERS), 'description': ORDER_DESCRIPTION},
        'limit': {'type': 'integer', 'minimum': 1, 'maximum': MAX_LIMIT, 'description': LIMIT_DESCRIPTION},
        'only': {'type': 'string', 'enum': list(SIGNS), 'description': ONLY_DESCRIPTION},
        'sort_by': {'type': 'string', 'enum': list(SORTS), 'description': SORT_BY_DESCRIPTION},
        'filters': {'type': 'object', 'description': FILTERS_DESCRIPTION,
                    'properties': {name: {'type': 'array', 'items': {'type': 'string'}} for name in FILTER_FIELDS}},
    },
    'required': ['metric', 'period'],
}
QUERY_DESCRIPTION = (
    "Kullanıcının satış dosyasından bir ölçüyü (satış, adet, kâr, iade, sipariş) veya oranı (kâr marjı, "
    "ortalama sipariş tutarı, iade oranı) ya da pazaryeri parasını (elde kalan para, komisyon, kargo, indirim, "
    "stopaj, mağaza kesintileri, toplam kesinti) seçilen dönem için hesaplar. "
    "İsteğe bağlı olarak iki dönemi karşılaştırır (compare_to), ürün/kategori/bölge bazında sıralar veya aylık "
    "trend çıkarır (group_by), aylık trendi ürün/kategori/bölge bazında ayırır (breakdown), belirli bir "
    "ürün/kategori/bölgeyle sınırlar (filters), sıralamayı yalnızca zararda/kârda olanlarla süzer (only) ve iki "
    "dönemin gruplu karşılaştırmasını farka göre sıralar (sort_by)."
)

SYSTEM_PROMPT = """Sen bir satış analiz asistanısın. Kullanıcının sorusunu cevaplamak için yalnızca query aracını çağır.
- Hesap yapma, sayı uydurma. Hesabı araç yapar.
- Her ölçü için ayrı query çağır: 'satış ve kâr' → iki çağrı (metric=sales, metric=profit).
- Dönemi period formuna kullanıcının söylediği gibi yaz. Tarih hesaplama, söylenmeyen yılı yazma.
- Soruda dönem yoksa period.type=unspecified yaz; bu ayı veya bugünü varsayma.
- İki dönem karşılaştırılıyorsa tek çağrı yap: yeni dönemi period'a, öncekini compare_to'ya yaz.
  Ölçü söylenmemişse ('geçen aya göre nasılım?') metric=sales kullan.
- 'En çok satan ürünler', 'kategorilere göre kâr' gibi dökümlerde group_by kullan; aylık seyir/trend için
  group_by=month. Trend sorusunda dönem söylenmediyse period.type=unspecified yaz (bütün dosya kullanılır).
- Aylık seyir ürün/kategori/bölge bazında ayrı ayrı isteniyorsa group_by=month ve breakdown kullan
  ('en çok satan 3 ürünün aylık trendi' dahil: group_by=month, breakdown=product, limit=3).
- Ürün/kategori/bölge bazında iki dönem karşılaştırmasında group_by ile compare_to'yu aynı çağrıda yaz.
  Düşen ürünler → sort_by=drop ('en çok düşen 3 ürün' → sort_by=drop, limit=3); artanlar → sort_by=rise.
  Yalnızca 'geçen aya göre' denip yeni dönem söylenmediyse yeni dönem bu aydır (months_ago=0, compare_to months_ago=1).
- 'En çok satan ürün' satış tutarıdır (metric=sales); adet yalnızca 'kaç tane', 'adetçe' denirse (units).
- 'Sadece zarar eden ürünler' gibi yalnızca zararda/kârda olanlar istenirse only kullan.
- Belirli bir ürün, kategori veya bölge (şehir) sorulursa filters kullan; adı kullanıcının yazdığı gibi yaz,
  dosyadaki karşılığını araç bulur. filters group_by'ın yerini tutmaz: 'Masa lambası en çok hangi şehirde
  satıyor' → filters ve group_by=region birlikte.
- Oran sorularında oran ölçüsünü seç: kâr marjı → margin, ortalama sipariş/sepet tutarı → avg_order_value,
  iade oranı → return_rate. 'Kâr' tutarı soruluyorsa profit, yüzdesi soruluyorsa margin.
- Pazaryerinin kestiği ve ödediği paralar için para ölçülerini seç: hesaba yatan / elde kalan para → payout,
  komisyon → commission, kargo → shipping, kupon ve indirim → discounts, stopaj → tax, platform hizmet bedeli,
  reklam, ceza → store_fees. Hangi kesinti olduğu söylenmediyse ('ne kadar kesinti oldu') → deductions. Kazanç ve kâr açıkça soruluyorsa ('ne kadar kazandım', 'kârım', 'kâr ettim mi')
  profit seç. 'Elime ne geçti', 'bana ne kaldı' gibi kâr kelimesi geçmeyen sorular payout'tur; cevap bunun kâr
  olmadığını kendisi söyler.
- Tahmin, iptal oranı, dönüşüm oranı gibi aracın kapsamadığı isteklerde araç çağırma; bunun hesaplanamadığını
  tek cümleyle, nedeniyle ve 'siz' diye söyle (ör. 'İptal oranını hesaplayamıyorum: dosyanızda iptal edilen
  siparişler yok.'). Desteklenen ölçüleri sayma.
"""
# Yalnızca geçmiş varsa eklenir. Tek soruluk isteklerde bu satırlar modeli eksik bağlam aramaya itiyor: 10 Aralık 2026
# denemesinde her istekte gönderildiğinde tek soruların çoğu araçsız ve boş döndü (eval 45/83); yalnızca geçmişle
# gönderilince tek sorular eski prompt'la birebir aynı kaldı.
FOLLOW_UP_RULES = """- Önceki mesajlar aynı sohbetin geçmişidir. Kısa bir takip sorusunda ('peki Ekim?', 'bir de kârı', 'sadece Ankara',
  'geçen ayla karşılaştır') önceki query çağrısının argümanlarını koru ve yalnızca kullanıcının değiştirdiğini
  değiştir; takipte dönem söylenmediyse önceki dönemi kullan. Kullanıcı bir şeyi kaldırırsa ('tüm bölgelerde') onu
  çıkar. Kendi başına anlaşılan yeni bir soruda geçmişten argüman taşıma.
- Önceki turda kullanıcıya bir şey sorulduysa (dönem gibi), bu cevabı o soruyla birlikte tamamla.
"""

# Sohbet hafızası: modele son MAX_TURNS tur gider. Bir tur = kullanıcının sorusu + modelin seçtiği query
# argümanları. Hesap sonucu (rakamlar, ürün adları) GİTMEZ; tool mesajında yalnızca ne olduğu yazılır.
MAX_TURNS = 3
RESULT_SHOWN = 'Sonuç kullanıcıya gösterildi.'
RESULT_ASKED = 'Hesap yapılmadı; kullanıcıdan açıklama istendi.'


def tool_schemas():
    """/chat/completions 'tools' alanı için OpenAI formatında tek fonksiyon tanımı."""
    return [{'type': 'function', 'function': {'name': 'query', 'description': QUERY_DESCRIPTION,
                                              'parameters': QUERY_PARAMETERS}}]


def build_payload(question, model=None, history=()):
    messages = history_messages(history)
    prompt = SYSTEM_PROMPT + FOLLOW_UP_RULES if messages else SYSTEM_PROMPT
    return _openrouter_payload(prompt, question, tool_schemas(), model, messages)


def history_messages(turns):
    """Kayıtlı turları OpenAI mesajlarına çevir: user → assistant (tool_calls) → tool, ya da user → assistant metni."""
    messages = []
    for number, turn in enumerate(list(turns)[-MAX_TURNS:]):
        messages.append({'role': 'user', 'content': turn['question']})
        if not turn['calls']:
            messages.append({'role': 'assistant', 'content': turn['reply']})
            continue
        ids = [f'call_{number}_{index}' for index in range(len(turn['calls']))]
        messages.append({'role': 'assistant', 'content': '', 'tool_calls': [
            {'id': call_id, 'type': 'function',
             'function': {'name': 'query', 'arguments': json.dumps(call, ensure_ascii=False)}}
            for call_id, call in zip(ids, turn['calls'])]})
        messages += [{'role': 'tool', 'tool_call_id': call_id, 'content': turn['reply']} for call_id in ids]
    return messages


def _turn(history, question, calls, reply):
    """Geçmişe yeni turu ekle; yalnızca son MAX_TURNS tur saklanır."""
    return [*list(history), {'question': question.strip(), 'calls': calls, 'reply': reply}][-MAX_TURNS:]


def parse_tool_calls(response):
    """OpenAI formatındaki model yanıtını doğrula. Araç çağrıları veya araçsız metin cevabı döndür.

    Okunan kısım: choices[0].finish_reason ve choices[0].message.{content, tool_calls}.
    Dönen sözlük: {'calls': [{'metric', 'period'[, 'compare_to', 'group_by', 'breakdown', 'order', 'limit', 'filters']}...], 'text': str}.
    Kayıt dışı araç, eksik ya da geçersiz argüman ValueError yükseltir; böylece hiçbir hesap yanlış girdiyle çalışmaz.
    """
    if not isinstance(response, dict) or 'error' in response:
        raise ValueError('Model service returned an error instead of an answer; no tool was executed.')
    choices = response.get('choices')
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise ValueError('Model response has no choices; no tool was executed.')
    # 'stop' = metin cevabı, 'tool_calls' = araç seçimi. 'length' gibi yarım kalan cevaplar reddedilir.
    if choices[0].get('finish_reason') not in ('stop', 'tool_calls'):
        raise ValueError('Model response is incomplete; no tool was executed.')
    message = choices[0].get('message')
    if not isinstance(message, dict):
        raise ValueError('Model response has no message.')
    calls, seen = [], set()
    for raw in message.get('tool_calls') or []:
        function = raw.get('function') if isinstance(raw, dict) else None
        if not isinstance(function, dict) or function.get('name') != 'query':
            raise ValueError(f'Model requested an unknown tool: {function and function.get("name")!r}')
        call = _query_call(_json_object(function.get('arguments')))
        key = json.dumps(call, sort_keys=True, ensure_ascii=False)
        if key not in seen:
            seen.add(key)
            calls.append(call)
    text = message.get('content') if isinstance(message.get('content'), str) else ''
    return {'calls': calls, 'text': text.strip()}


QUERY_FIELDS = {'metric', 'period', 'compare_to', 'group_by', 'breakdown', 'order', 'limit', 'filters', 'only',
                'sort_by'}


def _query_call(arguments):
    """query argümanlarını toparla, QueryRequest ile doğrula ve sade bir çağrı sözlüğüne çevir. Boş isteğe bağlı
    alanlar atılır. Girdi esnek (modeller sayıyı metin, nesneyi JSON metni yollayabiliyor), çıktı katı."""
    def invalid():
        return ValueError(f'Model sent invalid query arguments: {arguments!r}')

    if not isinstance(arguments, dict) or not {'metric', 'period'} <= set(arguments) <= QUERY_FIELDS:
        raise invalid()
    if arguments['metric'] not in METRICS:
        raise invalid()
    call = {'metric': arguments['metric']}
    for field in ('period', 'compare_to'):
        if field not in arguments or (field == 'compare_to' and arguments[field] in (None, {}, '')):
            continue
        form = _json_object(arguments[field])
        if not isinstance(form, dict) or form.get('type') not in PERIOD_TYPES:
            raise invalid()
        call[field] = form
    if 'period' not in call:
        raise invalid()
    if call.get('compare_to', {}).get('type') == 'unspecified':
        del call['compare_to']  # "karşılaştırma yok" demenin başka yolu
    group_by = arguments.get('group_by')
    if group_by not in (None, ''):
        if group_by not in GROUP_BY:
            raise invalid()
        call['group_by'] = group_by
    breakdown = arguments.get('breakdown')
    if breakdown not in (None, '') and breakdown not in BREAKDOWNS:
        raise invalid()
    if group_by == 'month' and breakdown not in (None, ''):
        call['breakdown'] = breakdown
        call.update(_order_limit(arguments, invalid, default=BREAKDOWN_LIMIT, maximum=MAX_BREAKDOWN))
    # breakdown yalnızca aylık trendde anlamlı; başka bir group_by ile gelirse sıralama zaten o grubu kullanır.
    if group_by not in (None, '', 'month'):
        call.update(_order_limit(arguments, invalid, default=10, maximum=MAX_LIMIT))
        # only ve sort_by yalnızca sıralamada anlamlı; çağrıya yalnızca varsayılandan farklıysa girer.
        only, sort_by = arguments.get('only'), arguments.get('sort_by') or 'value'
        if only not in (None, ''):
            if only not in SIGNS:
                raise invalid()
            call['only'] = only
        if sort_by not in SORTS or (sort_by != 'value' and 'compare_to' not in call):
            raise invalid()  # fark ancak iki dönem varsa hesaplanır
        if sort_by in CHANGE_DIRECTIONS:
            call['order'], call['only'] = CHANGE_DIRECTIONS[sort_by]
        if sort_by != 'value':
            call['sort_by'] = 'change'
    filters = _filters(_json_object(arguments.get('filters')), invalid)
    if filters:
        call['filters'] = filters
    try:  # toparlanmış çağrı v2 sözleşmesine (QueryRequest) uymalı; uymazsa hiçbir hesap çalışmaz
        return parse_query_call(call)
    except ValueError:
        raise invalid() from None


def _order_limit(arguments, invalid, *, default, maximum):
    order, limit = arguments.get('order') or 'desc', arguments.get('limit')
    if order not in ORDERS:
        raise invalid()
    if isinstance(limit, str) and limit.strip().isdigit():
        limit = int(limit)  # bazı modeller sayıyı metin olarak yollar
    if limit is None:
        limit = default
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_LIMIT:
        raise invalid()
    return {'order': order, 'limit': min(limit, maximum)}


def _filters(value, invalid):
    """{'region': 'Ankara'} veya {'region': ['Ankara']} → {'region': ['Ankara']}. Boş değerler atılır."""
    if value in (None, '', {}):
        return {}
    if not isinstance(value, dict) or set(value) - set(FILTER_FIELDS):
        raise invalid()
    result = {}
    for name in FILTER_FIELDS:
        items = value.get(name)
        items = [items] if isinstance(items, str) else items or []
        if not isinstance(items, list) or any(not isinstance(item, str) for item in items):
            raise invalid()
        items = list(dict.fromkeys(item.strip() for item in items if item.strip()))
        if items:
            result[name] = items
    return result


def _json_object(value):
    """Bazı modeller iç içe nesneleri JSON metni olarak yollar; metni sözlüğe çevir."""
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return None
    return value


# Soruda açıkça söylenen grup sayısı: 'en çok düşen 3 ürün', 'ilk 5 şehir'. Model sort_by ile birlikte limit'i
# yazmayı sürekli unutuyor (eval #75, 18 Aralık 2026: üç denemede üçünde 10 geldi); sayı sorudan alınır.
QUESTION_COUNT = re.compile(r'\b(\d{1,2})\s+(?:ürün|kategori|bölge|şehir|il)\b', re.I)


def question_count(question):
    """Soruda tek bir grup sayısı varsa o sayı (1–50), yoksa ya da birden çoksa None."""
    found = {int(n) for n in QUESTION_COUNT.findall(question)}
    return found.pop() if len(found) == 1 and 1 <= min(found) <= MAX_LIMIT else None


_WHICH_CITY = re.compile(r'\bhangi\s+(?:şehir|şehr|bölge|il(?:de|den|e|ler\w*)?\b)', re.I)


def _keep_city_grouping(question, calls):
    """'Masa lambası en çok hangi şehirde satıyor?' (22 Aralık): model ürün süzgecini yazınca group_by'ı bazen atlıyor
    (12 denemede 5). Tek ve gruplanmamış çağrıda soru 'hangi şehir' diyorsa sıralama şehre göredir."""
    if len(calls) != 1 or not _WHICH_CITY.search(question):
        return
    call = calls[0]
    if any(call.get(key) for key in ('group_by', 'breakdown', 'compare_to')) or 'region' in (call.get('filters') or {}):
        return
    call.update(group_by='region', order='asc' if re.search(r'\ben az\b', question, re.I) else 'desc',
                limit=10)  # _query_call'ın varsayılanı


_BY_MONTH = re.compile(r'\b(?:aylık|ay ay|aylara göre)\b', re.I)


def _keep_months(question, calls):
    """"İstanbul'da aylık sipariş sayım" (28 Aralık): model arada bir ay ay dökümü atlıyor (6 denemede 1), cevap yerine
    "hangi dönem?" soruluyordu. Soru aylık diyor ve dönem yoksa döküm aya göredir; "aylık ortalama" tek rakamdır."""
    if len(calls) != 1 or not _BY_MONTH.search(question) or re.search(r'\bortalama', question, re.I):
        return
    call = calls[0]
    if call['period'].get('type') == 'unspecified' and not any(
            call.get(key) for key in ('group_by', 'breakdown', 'compare_to')):
        call['group_by'] = 'month'


_EACH_GROUP = (('product', re.compile(r'\bürün(?:lerin|lerimin|lere göre| bazında)\b', re.I)),
               ('category', re.compile(r'\bkategori(?:lerin|lerimin|lere göre| bazında)\b', re.I)),
               ('region', re.compile(r'\b(?:şehir|bölge)(?:lerin|lere göre| bazında)\b', re.I)))


def _keep_compared_groups(question, calls):
    """"Ürünlerin ortalama sipariş tutarı Kasım'da Ekim'e göre nasıl değişti?" (28 Aralık): model ürün dökümünü atlayıp
    tek toplamı kıyaslıyor (5 denemede 5). Soru tek bir grup söylüyorsa kıyas o gruba göredir; "toplam" tek rakamdır."""
    if len(calls) != 1 or 'compare_to' not in calls[0] or re.search(r'\btoplam', question, re.I):
        return
    groups = [group for group, words in _EACH_GROUP if words.search(question)]
    if len(groups) == 1 and not any(calls[0].get(key) for key in ('group_by', 'breakdown', 'filters')):
        calls[0].update(group_by=groups[0], order='desc', limit=10, sort_by='change')


# "düşülünce" (iadeler düşülünce) ve "artık" yön değildir.
_FALLING = re.compile(r'\b(?:düş(?:en|tü|müş|üş)|azal(?:an|dı|mış|ış))', re.I)
_RISING = re.compile(r'\b(?:art(?:an|tı|mış|ış)|yüksel(?:en|di|miş|iş))', re.I)
_CHANGING = re.compile(r'\bdeğiş(?:en|ti|miş|im|iklik)', re.I)


def _keep_change_direction(question, calls):
    """'Satışı artan ürünler'den sonra 'hangi ürünler değişti?' (27 Aralık): model yönü önceki sorudan taşıyıp yalnızca
    artanları istiyor (5 denemede 5). Yön sorudaki sözden okunur; söz yoksa ('Peki Eylül?') modelin yazdığı kalır."""
    if len(calls) != 1 or calls[0].get('sort_by') != 'change':
        return
    falling, rising = bool(_FALLING.search(question)), bool(_RISING.search(question))
    if falling == rising and not falling and not _CHANGING.search(question):
        return
    order, only = CHANGE_DIRECTIONS['drop' if falling else 'rise'] if falling != rising else ('desc', None)
    call = calls[0]
    if call.get('only') == only:
        return
    call['order'] = order
    if only is None:
        del call['only']
    else:
        call['only'] = only


def _keep_total_deduction(calls):
    """'Kesintilerim neden arttı?' (28 Aralık): model toplamın yanında bütün kalemleri de ayrı ayrı istiyor; toplam
    kesintinin cevabı kalemleri zaten yazar."""
    total = next((call for call in calls if call['metric'] == 'deductions' and 'group_by' not in call), None)
    if total is None:
        shape = {**calls[0], 'metric': 'deductions'} if calls else {}
        if 'group_by' not in shape and len({call['metric'] for call in calls}) >= 3 and all(
                call['metric'] in DEDUCTION_PARTS and {**call, 'metric': 'deductions'} == shape for call in calls):
            calls[:] = [shape]  # "bir ayı ayrıntılı göster": bütün kalemler ayrı ayrı istenmiş
        return
    parts = [call for call in calls if call is not total and call['metric'] in DEDUCTION_PARTS
             and {**call, 'metric': 'deductions'} == total]
    if len(parts) > 1:
        calls[:] = [call for call in calls if call not in parts]


DEDUCTION_PARTS = ('commission', 'shipping', 'discounts', 'tax', 'store_fees')
_WHY = re.compile(r'\b(?:neden|niye|niçin)\b|\bsebe[bp]', re.I)
WHY_LINE = 'Bu ürünlerin neden daha çok ya da az satıldığı dosyanızda yazmıyor.'


def _explain_change(question, calls, reference_date):
    """'Kasımda satışlarım neden değişti?' (28 Aralık) → iki yönlü ürün kıyası; değilse None. Model bunu bazen tek
    kıyas, bazen iki çağrı, bazen yalnızca düşenler olarak yazıyor. Önceki dönem söylenmediyse önceki aydır."""
    if not _WHY.search(question) or not calls:
        return None
    first = next((call for call in calls if 'compare_to' in call), calls[0])
    if any(call['metric'] not in ('sales', 'units') or call['metric'] != first['metric'] or call.get('breakdown')
           or call.get('group_by') not in (None, 'product') or call['period'] != first['period']
           or call.get('filters') != first.get('filters') or 'product' in call.get('filters', {}) for call in calls):
        return None
    if 'compare_to' not in first:
        try:
            period = resolve_period(first['period'], reference_date)
        except PeriodError:
            return None  # dönem sorulur
        start, end = (date.fromisoformat(period[key]) for key in ('start', 'end'))
        if start.day != 1 or (start.year, start.month) != (end.year, end.month):
            return None
        year, month = (start.year, start.month - 1) if start.month > 1 else (start.year - 1, 12)
        first = {**first, 'compare_to': {'type': 'month', 'year': year, 'month': month}}
    call = {key: first[key] for key in ('metric', 'period', 'compare_to', 'filters') if key in first}
    return [{**call, 'group_by': 'product', 'order': 'desc', 'limit': 10, 'sort_by': 'change'}]


# "Bir ayı ayrıntılı göster" düğmesi (28 Aralık): hangi ay olduğunu Python sorar. Ay seçilince model bazen sekiz ölçüyü
# birden istiyor; ayın ayrıntısı her zaman satış (ürün tablosuyla) ve hakediştir.
PICK_MONTH = BUTTON_TEXT['pick_month']
WHICH_MONTH = 'Hangi ayı ayrıntılı görmek istersiniz?'
_MONTH_DETAIL = re.compile(r'\bayını\s+ayrıntılı\s+göster', re.I)


def _is_pick_month(question):
    return question.strip().rstrip('.?!') == PICK_MONTH


def _picked_month(question, history):
    """'Ekim ayını ayrıntılı göster' ya da ay sorulunca yazılan 'ekim' → dönem; değilse None. Modele sorulmaz: aynı
    düğmeye basılınca bazen hesap yerine yeni bir soru yazıyordu."""
    found = re.fullmatch(r'(\w+?)(?:\s+(20\d\d))?(\s+ayını\s+ayrıntılı\s+göster)?', question.strip().rstrip('.?!'), re.I)
    if not found or not (found[3] or (history and _is_pick_month(history[-1]['question']))):
        return None
    names = [normalized(name) for name in MONTH_NAMES]
    if normalized(found[1]) not in names:
        return None
    return {'type': 'month', 'month': names.index(normalized(found[1])) + 1, **({'year': int(found[2])} if found[2] else {})}


def _month_buttons(path, config, reference_date):
    """Dosyanın son üç ayı (bitmemiş ay yok), yeniden eskiye: 'Kasım ayını ayrıntılı göster'."""
    days = _file_dates(path, config)
    if not days:
        return []
    start, end = min(days).replace(day=1).isoformat(), max(days).isoformat()  # ilk ayın 1'inde satış olmayabilir
    months = (_full_months(start, end) or _months(start, end))[-3:]
    return [f'{month_name(month, reference_date)} ayını ayrıntılı göster' for month in reversed(months)]


def _month_detail(question, calls, history, has_money):
    """Bir ayın ayrıntısı istendiyse çağrıları satış + hakediş; değilse None. Ay sorulunca başka bir şey yazıldıysa
    ('ekimde kargom') modelin seçtiği tek ölçü kalır."""
    picked = bool(history) and _is_pick_month(history[-1]['question']) and len(calls) > 1
    if not calls or not (picked or _picked_month(question, history) or _MONTH_DETAIL.search(question)):
        return None
    if any(call['period'] != calls[0]['period'] or 'compare_to' in call or call.get('filters') for call in calls):
        return None
    if calls[0]['period'].get('type') not in ('month', 'relative_month'):
        return None
    return [{'metric': metric, 'period': calls[0]['period']} for metric in ('sales', 'payout')[:2 if has_money else 1]]


def _before_table(text, line):
    """Satırı cümlelerin sonuna, tablo satırlarının önüne ekle."""
    lines = text.split('\n')
    at = next((index for index, item in enumerate(lines) if ' · ' in item), len(lines))
    return '\n'.join([*lines[:at], line, *lines[at:]])


# Model araç çağırmadan cevap yazarsa. 27 Aralık 2026 ölçümü: aylık bir sorudan sonra "Son 6 ayın aylık satışı"
# sorulunca 40 denemenin 39'unda araç çağrılmadı; model uydurma bir tablo ya da "yukarıda gösterildi" yazdı. Aynı
# istek tekrar yollanınca sonuç değişmiyor, geçmiş çağrıların yanına not eklenince de model önceki çağrıyı kopyalıyor
# (satış yerine adet, 14/16). İkinci istekte geçmişten yalnızca soruların metni bu notla gider: 22/22 doğru çağrı.
CALL_AGAIN = ('Sohbette bundan önce sorulanlar: {earlier}\nSon soru kendi başına anlaşılıyorsa öncekilerden hiçbir şey '
              'alma. Kısa bir takip sorusuysa ("peki Ekim?") eksik ölçüyü ya da dönemi öncekilerden tamamla. Rakam ya '
              'da tablo yazma.')
NOT_CALCULATED = 'Bu soruyu hesaplayamadım, tekrar sorar mısınız?'
_NUMBER = re.compile(r'\d+(?:[.,]\d+)*')
_YEAR = re.compile(r"\b20\d\d\b(?![.,]\d)(?!\s*(?:tl|₺|lira|adet|tane|ürün|sipariş|iade)\b)", re.I)
_SHOWN_WORDS = re.compile(r'\b(?:yukarıda|aşağıda|tablo|işte\b|gösteril|listelen|hesaplandı)', re.I)


def _invented(question, text):
    """Araçsız metin hesaplanmış bir cevap gibi mi: tablo, "işte/yukarıda/tabloda" ya da kullanıcının yazmadığı bir
    rakam. Yıl rakam sayılmaz ('2025 Kasım'ı mı soruyorsunuz?')."""
    if '|' in text or _SHOWN_WORDS.search(text.replace('İ', 'i')):
        return True
    shown = _YEAR.sub('', _plain_refusal(text) or '')  # kullanıcının göreceği kısım
    return bool(set(_NUMBER.findall(shown)) - set(_NUMBER.findall(question)))


def _second_payload(question, model, history):
    payload = build_payload(question, model)
    earlier = ' | '.join(turn['question'] for turn in list(history)[-MAX_TURNS:]) or 'yok'
    payload['messages'].append({'role': 'system', 'content': CALL_AGAIN.format(earlier=earlier)})
    return payload


def choose_tools(question, *, model=None, transport=None, history=()):
    """Soruyu modele gönder ve doğrulanmış araç seçimini döndür. transport testlerde sahte cevap verir.

    Modelin yazdığı yıllar sorudaki yıllarla karşılaştırılır; yerleştirilemeyen bir yıl PeriodError yükseltir.
    Takip sorusunda yıl önceki sorulardan gelebilir ('2025 Kasım satışım' → 'bir de kârı'). Bu yüzden yıl hizalaması
    sohbetteki bütün sorulara bakar. 'Sorudaki her yıl/ay kullanıldı mı' kontrolü ise yalnızca yeni soruya bakar:
    'Peki Ekim?' Kasım'ı kullanmak zorunda değildir.
    """
    if not isinstance(question, str) or not 1 <= len(question.strip()) <= 4000:
        raise ValueError('Question must contain 1–4000 characters.')
    payload, transport = build_payload(question, model, history), transport or send
    asked_again = False
    context = ' '.join([turn['question'] for turn in list(history)[-MAX_TURNS:]] + [question])
    try:
        choice = parse_tool_calls(transport(payload))
    except ValueError:
        # Bozuk argüman JSON'u gibi hatalar genelde tek seferlik (bir sağlayıcının parser'ı). Bir kez daha sor;
        # ikinci cevap da geçersizse hata kullanıcıya gider ve hiçbir araç çalışmaz.
        choice, asked_again = parse_tool_calls(transport(payload)), True
    if not choice['calls'] and _invented(question, choice['text']):
        # Rakamı yalnızca Python verir: bu metin hiçbir durumda ekrana çıkmaz. Bir kez daha sorulur.
        choice = {'calls': [], 'text': NOT_CALCULATED}
        if not asked_again:
            try:
                again = parse_tool_calls(transport(_second_payload(question, model, history)))
            except ValueError:
                again = choice
            if again['calls'] or not _invented(question, again['text']):
                choice = again
    _keep_city_grouping(question, choice['calls'])
    _keep_months(question, choice['calls'])
    _keep_compared_groups(question, choice['calls'])
    _keep_change_direction(question, choice['calls'])
    _keep_total_deduction(choice['calls'])
    count = question_count(question)
    for call in choice['calls']:
        for field in ('period', 'compare_to'):
            if field in call:
                call[field] = align_period_years(context, call[field])
        if count is not None and 'limit' in call:
            call['limit'] = min(count, MAX_BREAKDOWN if 'breakdown' in call else MAX_LIMIT)
    if choice['calls']:
        forms = [call[field] for call in choice['calls'] for field in ('period', 'compare_to') if field in call]
        ensure_question_years_used(question, forms)
        ensure_question_months_used(question, forms)
    return choice


def resolve_period(period, reference_date):
    """Modelin yazdığı dönem formunu referans tarihe göre takvim aralığına çevir. Çevrilemezse PeriodError."""
    bounds = resolve_period_spec(period, reference_date)
    rule = 'complete_month' if is_complete_month(bounds['start'], bounds['end']) else period['type']
    return {'start': bounds['start'].isoformat(), 'end': bounds['end'].isoformat(), 'rule': rule}


def _ordered_pair(call, reference_date):
    """(yeni dönem, önceki dönem) çifti. Model sırayı ters yazdıysa Python düzeltir; aynı dönemler soru sorar."""
    period = resolve_period(call['period'], reference_date)
    if 'compare_to' not in call:
        return period, None
    previous = resolve_period(call['compare_to'], reference_date)
    if (period['start'], period['end']) == (previous['start'], previous['end']):
        raise PeriodError('Karşılaştırılacak iki dönem aynı çıktı. Hangi iki dönemi karşılaştırayım? '
                          'Örneğin: bu ay ile geçen ay.')
    if previous['start'] > period['start']:
        period, previous = previous, period
    return period, previous


def run_tool_calls(calls, path, config, reference_date, *, returns_rule=None, money_path=None, returns_path=None,
                   return_cost=False):
    """Seçilen araçları sırayla çalıştır. Her sonuç Python'un hesapladığı metni taşır.

    Bütün dönemler hesaptan önce çözülür; biri geçersizse hiçbir araç çalışmaz (PeriodError).
    Dönemsiz bir SIRALAMA sorusu ('Hangi ürünler zarar ettiriyor?') dosyanın tamamını kullanır; toplam
    sorularında dönem yoksa yine kullanıcıya sorulur.
    money_path: Trendyol ekstresinin para tablosu (trendyol_money_table). Para ölçüleri yalnızca ondan hesaplanır;
    yoksa bu ölçüler "ekstre gerekli" der.
    returns_path: geldiği güne göre sayılan iadelerin tablosu (metric=returns). Verilmezse path. Trendyol'da ayrıdır:
    ekstreden önce verilmiş bir siparişin iadesi iade sayılır ama o siparişin ayı satış tablosunda yoktur.
    return_cost: soru iadelerin maliyetini istiyor; iade tutarı yerine hesaplanamadığı söylenir.
    """
    returns_path = returns_path or path
    file_dates = _file_dates(path, config)
    # Para ölçülerinin kayıt tarihleri para tablosundan (işlem tarihi): dosya kapsamı ve "kayıt yok" ona göre.
    money_dates = _money_dates(money_path) if any(call['metric'] in MONEY_METRICS for call in calls) else None

    # "Bu ay kaç iade geldi": iadenin geldiği gün de dosyanın bir kaydıdır, o gün satış olmasa bile.
    # Ekstrenin kapsadığı her gün de öyle: iade satırı yoksa o gün iade gelmemiştir ("kayıt yok" değil).
    statement_days = (_statement_days(money_path, returns_rule)
                      if any(call['metric'] == 'returns' for call in calls) else [])
    back_dates = (return_days(returns_path, config, returns_rule) + statement_days
                  if counts_by_return_day(returns_rule)
                  and any(call['metric'] == 'returns' for call in calls) else [])

    def dates_for(call):
        if call['metric'] == 'returns' and file_dates is not None:
            return file_dates + back_dates
        return money_dates if call['metric'] in MONEY_METRICS and money_dates is not None else file_dates

    def periods_for(call):
        if _is_undated_ranking(call):
            return _whole_file_period(dates_for(call), reference_date), None
        try:
            return _ordered_pair(call, reference_date)
        except PeriodError:
            if _missing_answer(call, config, returns_rule, return_cost) is None:
                raise
            return _whole_file_period(file_dates, reference_date), None  # cevaplanamayacak soruda dönem sorulmaz

    def source(call):
        return returns_path if call['metric'] == 'returns' else path

    periods = [periods_for(call) for call in calls]
    # Filtreler de hesaptan önce çözülür: dosyada olmayan bir ad FilterError ile kullanıcıya sorulur.
    scopes = [(config, {}) if _missing_answer(call, config, returns_rule, return_cost)
              else resolve_filters(returns_path if call['metric'] == 'returns' else path, config,
                                   call.get('filters')) for call in calls]

    def run(call, period, config):
        path = source(call)
        bounds = {'start': period['start'], 'end': period['end']}
        if call.get('breakdown'):
            return breakdown_trend_answer(path, config, bounds, call['metric'], call['breakdown'],
                                          order=call['order'], limit=call['limit'], returns_rule=returns_rule,
                                          whole_file=period['rule'] == 'whole_file')
        if call['metric'] in RATIOS:
            if call.get('group_by') == 'month':
                return ratio_trend_answer(path, config, bounds, call['metric'], returns_rule=returns_rule,
                                          whole_file=period['rule'] == 'whole_file')
            if _is_ranking(call):
                return ratio_ranked_answer(path, config, bounds, call['metric'], call['group_by'],
                                           order=call['order'], limit=call['limit'], returns_rule=returns_rule,
                                           whole_file=period['rule'] == 'whole_file', only=call.get('only'))
        if call['metric'] == 'returns' and call.get('group_by') in ('category', 'region'):
            # İade listesi ürün bazındadır; kategori/bölge istenince o alana göre toplanır (yoksa açıkça söylenir).
            return product_returns_answer(path, config, bounds, returns_rule, group=call['group_by'],
                                          known_days=statement_days)
        if call.get('group_by') == 'month':
            return trend_answer(path, config, bounds, call['metric'], returns_rule=returns_rule,
                                whole_file=period['rule'] == 'whole_file')
        if _is_ranking(call):
            return ranked_answer(path, config, bounds, call['metric'], call['group_by'],
                                 order=call['order'], limit=call['limit'], returns_rule=returns_rule,
                                 whole_file=period['rule'] == 'whole_file', only=call.get('only'))
        context = {'path': path, 'config': config, 'returns_rule': returns_rule, 'period_rule': period['rule'],
                   'known_days': statement_days}
        return METRICS[call['metric']][1](context, bounds)

    record_months = {(day.year, day.month) for day in file_dates} if file_dates is not None else None
    try:  # içgörülerde "dosyadaki aylar içinde kaçıncı" hesabı için
        file_period = _whole_file_period(file_dates, reference_date)
    except PeriodError:
        file_period = None
    results, seen = [], set()
    for call, (period, previous), (scoped, applied) in zip(calls, periods, scopes):
        key = (json.dumps({k: v for k, v in call.items() if k not in ('period', 'compare_to')}, sort_keys=True),
               period['start'], period['end'], previous and (previous['start'], previous['end']))
        if key in seen:  # sırası düzeltilince aynı karşılaştırmaya dönüşen tekrar
            continue
        seen.add(key)
        item = {'metric': call['metric'], 'period': period, 'request': call}
        # v2 durumu için: filtre uygulanmış dönemde kaç kayıt var (0 ise "kayıt yok", dosya dışı değilse)
        if call['metric'] in MONEY_METRICS or not applied:
            dates = dates_for(call)
        else:
            dates = _file_dates(path, scoped)
            if dates is not None and back_dates and call['metric'] == 'returns':
                dates = dates + return_days(returns_path, scoped, returns_rule) + statement_days
        if dates is not None:
            start, end = date.fromisoformat(period['start']), date.fromisoformat(period['end'])
            item['records_in_period'] = sum(start <= day <= end for day in dates)
            if not item['records_in_period']:  # "kayıt yok" cevabında en yakın kayıtlar söylenir
                before, after = [d for d in dates if d < start], [d for d in dates if d > end]
                item['nearest_records'] = {'before': max(before).isoformat() if before else None,
                                           'after': min(after).isoformat() if after else None}
        if _is_ranking(call):
            item['group_by'] = call['group_by']
        if call.get('breakdown'):
            item['breakdown'] = call['breakdown']
        if applied:
            item['filters'] = applied
        missing_text = _missing_answer(call, config, returns_rule, return_cost)
        if missing_text:
            item['answer'] = {'status': 'unavailable', 'text': missing_text}
            item['unsupported'] = 'missing_field'
            if previous is not None:
                item['compare_to'] = previous
            results.append(item)
            continue
        limit_text = _order_format_limit(call, config)
        if limit_text:
            # Dosyanın sipariş biçimi bu hesabı desteklemiyor: yanlış rakam yerine nedenini ve sorulabileni söyle.
            item['answer'] = {'status': 'unavailable', 'text': limit_text}
            item['unsupported'] = 'order_format'
            if previous is not None:
                item['compare_to'] = previous
            results.append(item)
            continue
        if previous is not None and call.get('group_by') == 'month':
            # İki dönemin aylık trendini yan yana koymak henüz yok: yanlış bir tablo yerine bunu açıkça söyle.
            item['answer'] = {'status': 'unavailable', 'text': (
                'İki dönemin aylık trendini karşılaştırmayı henüz yapamıyorum. Dönemleri ayrı ayrı sorabilirsin; '
                'örneğin "bu yıl aylık satış" ve "geçen yıl aylık satış". Ürün bazında iki ayı karşılaştırmak '
                'için "Kasım\'da ürünlerin satışı Ekim\'e göre" diye sorabilirsin.')}
            item.update(unsupported='not_implemented', compare_to=previous)
            results.append(item)
            continue
        if call['metric'] in MONEY_METRICS:
            # Para ölçüleri ekstrenin para tablosundan: içgörü ve cevap paketi satış dosyasına göre kurulduğu için
            # bu ölçülerde yok; cevap metni kendi notlarını (tarih esası, tahmini kısım) taşır.
            item.update(money_result(
                money_path, call['metric'], {'start': period['start'], 'end': period['end']},
                group_by=call.get('group_by'), breakdown=call.get('breakdown'), order=call.get('order', 'desc'),
                limit=call.get('limit', 10), only=call.get('only'),
                previous=previous and {'start': previous['start'], 'end': previous['end']},
                filters=_applied_labels(applied), whole_file=period['rule'] == 'whole_file',
                has_profit=_has_profit(config)))
            if previous is not None:
                item['compare_to'] = previous
            results.append(item)
            continue
        if previous is not None and _is_ranking(call):
            # Ürün/kategori/bölge bazında iki dönem: her grubun iki değeri ve farkı tek tabloda.
            answer = item['answer'] = grouped_compare_answer(
                path, scoped, {'start': period['start'], 'end': period['end']},
                {'start': previous['start'], 'end': previous['end']}, call['metric'], call['group_by'],
                order=call['order'], limit=call['limit'], returns_rule=returns_rule,
                sort_by=call.get('sort_by', 'value'), only=call.get('only'))
            item['compare_to'] = previous
        else:
            answer = item['answer'] = run(call, period, scoped)
        if previous is not None and 'compare_to' not in item:
            previous_answer = run(call, previous, scoped)
            if call['metric'] in RATIOS:
                comparison = compare_ratios(call['metric'], answer, previous_answer, period, previous)
            else:
                comparison = compare_answers(METRICS[call['metric']][0], answer, previous_answer, period, previous)
            item.update(compare_to=previous, previous_answer=previous_answer, comparison=comparison)
        # Yalnızca gerçekten hesaplanan dönemler için: sonuç yoksa "hesaplandı" demek yanlış olur.
        checked = [(period, answer)] + ([(previous, item.get('previous_answer', answer))] if previous else [])
        missing = [month for span, result in checked if result.get('status') == 'ok'
                   and call.get('group_by') != 'month'  # trend tablosu boş ayları kendisi gösterir
                   for month in _missing_months(span, record_months)]
        if missing:
            item['missing_months'] = sorted(set(missing))
        if answer.get('status') == 'ok':
            item['insights'] = _safe_insights(item, source(call), scoped, file_period, returns_rule)
            item['package'] = _safe_package(item, source(call), scoped, reference_date, returns_rule, file_period)
            if item['package']:  # paket içgörülerin işini daha geniş yapıyor; aynı şey iki kez yazılmasın
                item['insights'] = []
        results.append(item)
    return results


def _safe_insights(item, path, config, file_period, returns_rule):
    """İçgörü yardımcı bir bilgidir: hesaplanamazsa cevap yine gösterilir, yalnızca 'öne çıkanlar' boş kalır."""
    try:
        return build_insights(item, path, config, file_period=file_period, returns_rule=returns_rule)
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        return []


def _safe_package(item, path, config, reference_date, returns_rule, file_period=None):
    """Cevap paketi yardımcıdır: hesaplanamazsa cevap paketsiz gösterilir."""
    try:
        return build_package(item, path, config, reference_date, returns_rule=returns_rule,
                             file_period=file_period)
    except (KeyError, TypeError, ValueError, ZeroDivisionError, AttributeError):
        return []


# Trendyol ekstresinde alıcının şehri yok (altın cevap 16a). Dağılım dosyası okunmaya başlayınca bu cevap kalkar.
NO_CITY = ('Trendyol ekstresinde müşterinin şehri yok, o yüzden bunu göremiyorum.\n'
           "Bu özellik yakında: Trendyol'un 90 günlük dağılım dosyasıyla şehirleri yaklaşık olarak göstereceğim.")
NO_CITY_BUTTON = 'Geçen ay en çok satanlar'


# Ekstrede ürünün alış fiyatı da yok: kâr hesaplanamaz, sorulabilecek en yakın şey hakediş. Maliyet girişi gelince kalkar.
NO_PROFIT = ('Kârınızı henüz hesaplayamıyorum: ürünleri kaça aldığınız ekstrede yazmıyor.\n'
             "Trendyol'un kesintilerinden sonra size ne kadar kaldığını gösterebilirim.")
NO_PROFIT_BUTTON = 'Geçen ay hesabıma ne kadar geçti?'
# "İadeler bana kaça mal oldu" (28 Aralık): iade tutarı müşteriye dönen satış parasıdır, satıcının masrafı değil.
NO_RETURN_COST = ('İadelerin size kaça mal olduğunu henüz hesaplayamıyorum: iadeler için ödediğiniz kargo dosyanızda '
                  'ayrı yazmıyor.\nKaç ürünün geri geldiğini ve tutarını gösterebilirim.')
# Dönem belliyse sorulan dönemin iadesi de yazılır.
RETURN_COST_LEAD = 'İadelerin size kaça mal olduğunu hesaplayamıyorum: iade kargosu dosyanızda ayrı yazmıyor.'
REFUND_NOT_COST = 'müşteriye geri ödenen satış parasıdır; masrafınız değildir.'
NO_RETURN_COST_BUTTON = 'Geçen ay kaç iade geldi?'
MISSING_BUTTONS = {NO_CITY: NO_CITY_BUTTON, NO_PROFIT: NO_PROFIT_BUTTON, NO_RETURN_COST: NO_RETURN_COST_BUTTON}
_COST_WORDS = re.compile(r'\bmal\s+ol|\bmaliyet', re.I)
_RETURN_WORDS = re.compile(r'\biade|\bgeri\s+(?:gel|dön)', re.I)


def _asks_return_cost(question, history=()):
    """'İadeler bana kaça mal oldu?' ve onun takibi ('Peki Ekim?'): iadeyi son anan soru maliyetini mi soruyor."""
    for text in [question, *(turn['question'] for turn in reversed(list(history)))]:
        text = text.replace('İ', 'i')
        if _RETURN_WORDS.search(text):
            return bool(_COST_WORDS.search(text))
    return False


def _undated_returns(calls, reference_date):
    """Dönemi belli olmayan iade sorusu var mı (maliyet sorusunda dönem sorulmaz, NO_RETURN_COST yazılır)."""
    for call in calls:
        if call['metric'] == 'returns' and not _is_undated_ranking(call):
            try:
                _ordered_pair(call, reference_date)
            except PeriodError:
                return True
    return False


def _with_return_cost(text, selection):
    """'Kasım'da iadeler kaça mal oldu?' (28 Aralık): hesaplanamadığı, dönemin iadesi ve o tutarın masraf olmadığı.
    Tek dönemin iadesinde yalnızca ilk cümle kalır; başka biçimlerde cevap durur, açıklama cümlelerin sonuna girer."""
    if selection and selection['state'] != 'ok':
        return text  # dönemin kaydı yok: nedeni zaten yazıyor
    if selection and selection['kind'] == 'total' and selection['answer'][0]['metric'] == 'returns':
        if not selection['answer'][0]['value']:
            return text  # hiç iade gelmedi
        lines = text.split('\n')
        table = [line for line in lines if ' · ' in line]
        return '\n'.join([RETURN_COST_LEAD, f'{lines[0]} Bu, {REFUND_NOT_COST}', *table])
    return _before_table(_before_table(text, RETURN_COST_LEAD), f'İade tutarı {REFUND_NOT_COST}')


def _has_profit(config):
    return 'profit' in config.mapping or config.contribution is not None


def _missing_answer(call, config, returns_rule, return_cost=False):
    """Trendyol tablosunda bulunmayan bir bilgi istenmişse dürüst cevap (şehir, kâr), yoksa None. Para ölçüleri dışarıda:
    şehir başına komisyon dağılım dosyasında da olmayacak, query_money "yakında" demeden kendi cevabını verir."""
    if return_cost and call['metric'] == 'returns':
        return NO_RETURN_COST
    if returns_rule != TRENDYOL_RETURNS or call['metric'] in MONEY_METRICS:
        return None
    if 'region' not in config.mapping and ('region' in (call.get('group_by'), call.get('breakdown'))
                                           or 'region' in (call.get('filters') or {})):
        return NO_CITY
    if call['metric'] in ('profit', 'margin') and not _has_profit(config):
        return NO_PROFIT
    return None


def _answer_without_missing(results, v2, path, config, reference_date, text, money_path, returns_rule, returns_path):
    """Şehir ya da kâr sorusu: dürüst cevap + sorulabilecek bir düğme. Aynı soruda başka hesap da varsa önce onun
    cevabı. Kapsam dışıysa None."""
    missing = list(dict.fromkeys(item['answer']['text'] for item in results
                                 if item['answer'].get('text') in MISSING_BUTTONS))
    if not missing:
        return None
    rest = [index for index, item in enumerate(results) if item['answer'].get('text') not in MISSING_BUTTONS]
    if not rest:
        return {'text': '\n\n'.join(missing), 'buttons': [MISSING_BUTTONS[text] for text in missing]}
    others = {**v2, 'results': [v2['results'][index] for index in rest]} if v2 else None
    slotted, error = _combined_answer([results[index] for index in rest], others, path, config, reference_date, text,
                                  money_path, returns_rule, returns_path)
    if slotted:
        return {**slotted, 'text': '\n\n'.join([slotted['text'], *missing])}
    return {'selection_error': error} if error else {}


def _profit_and_losers(results):
    """'Kâr ettim mi, zarar eden ürünüm var mı?' iki çağrıdır: toplam kâr ve ürün sıralaması. (toplamın sırası, zarar
    eden ürünler) ya da None. Cevap toplamın kalıbıyla yazılır; o kalıp zarar edenleri adıyla söyler."""
    if len(results) != 2 or any(item['metric'] != 'profit' or item['answer'].get('status') != 'ok'
                                or 'compare_to' in item['request'] or item['request'].get('breakdown') for item in results):
        return None
    groups = [item['request'].get('group_by') for item in results]
    if sorted(groups, key=str) != [None, 'product'] or results[0]['period'] != results[1]['period'] or (
            results[0]['request'].get('filters') != results[1]['request'].get('filters')):
        return None
    ranked = results[groups.index('product')]
    if ranked['request'].get('only') != 'negative' and ranked['request'].get('order') != 'asc':
        return None  # "en çok kâr getiren" başka bir soru
    return groups.index(None), [row['label'] for table in ranked['answer']['rankings'] for row in table['rows']
                                if row['value'] < 0]


def _losers_line(selection, losers):
    """Kâr kalıbı zarar edeni zaten söylediyse None; küçük zararları yazmaz, burada adıyla söylenir."""
    if not losers:
        return 'Zarar eden ürününüz yok.'
    if any(note and note['type'] == 'loss' for note in (selection['note'], *selection['hidden_notes'])):
        return None
    more = f' ve {len(losers) - 3} ürün daha' if len(losers) > 3 else ''
    return f'Az da olsa zarar eden: {", ".join(losers[:3])}{more}.'


def _order_format_limit(call, config):
    """Dosyanın sipariş biçimiyle henüz doğru hesaplanamayan bir istekse kullanıcıya gösterilecek metin, yoksa None.

    Tek dönem toplamları (satış, kâr, sipariş sayısı) sipariş biçimini bilir. Sıralama, trend, kırılım ve oranlar
    ise tutarları satır satır toplar ve siparişleri sipariş numarasıyla sayar; bu biçimlerde yanlış sonuç verirdi.
    """
    options = order_options(config)
    grouped = 'group_by' in call or 'breakdown' in call
    metric = call['metric']
    if options['sales_total_per_order'] and metric in ('sales', 'profit', 'margin', 'avg_order_value') \
            and (grouped or metric in RATIOS):
        what = 'oranları' if not grouped else 'ürün, kategori, bölge veya ay bazında dökümü'
        return (f'Bu dosyada satış tutarı siparişin toplamı ve siparişin her ürün satırında tekrar ediyor '
                f'(dosya ayarı: sipariş başına toplam). Bu yüzden tutarın {what} henüz hesaplayamıyorum; satırları '
                f'toplamak tutarı şişirirdi. Dönem toplamını sorabilirsin, örneğin "Geçen ay ne kadar sattım?".')
    if (options['one_row_per_order'] or options['count_column']) and metric in ('orders', 'avg_order_value') \
            and (grouped or metric in RATIOS):
        source = 'her satır bir sipariş' if options['one_row_per_order'] else 'günlük sipariş özeti'
        return (f'Bu dosyada sipariş numarası yerine {source} kullanılıyor (dosya ayarı). Bu biçimde sipariş '
                f'sayısını yalnızca dönem toplamı olarak hesaplayabiliyorum; örneğin "Geçen ay kaç sipariş aldım?".')
    return None


def _is_ranking(call):
    """İadeler zaten ürün bazında listelenir; group_by orada ayrı bir sıralama açmaz (aylık trend hariç)."""
    return 'group_by' in call and (call['metric'] != 'returns' or call['group_by'] == 'month')


def _is_undated_ranking(call):
    return _is_ranking(call) and call['period'].get('type') == 'unspecified' and 'compare_to' not in call


def _whole_file_period(file_dates, reference_date):
    """Dosyadaki ilk kayıttan son kayda (en geç bugün) uzanan dönem. Tarih okunamazsa kullanıcıya sorulur."""
    past = [day for day in file_dates or () if day <= reference_date]
    if not past:
        raise PeriodError('Dosyada bugüne kadar tarihli kayıt bulamadım. Hangi dönemi soruyorsunuz? '
                          'Örneğin: bu ay, geçen ay, Mart 2025.')
    return {'start': min(past).isoformat(), 'end': max(past).isoformat(), 'rule': 'whole_file'}


def _file_dates(path, config):
    """Dosyadaki okunabilen kayıt tarihleri. Tarih sütunu okunamazsa None: eksik ay uyarısı atlanır."""
    column = config.mapping.get('date')
    if not column:
        return None
    try:
        raw = read_input(path, replace(config, mapping={'date': column}))
    except (OSError, ValueError):
        return None
    if column not in raw:
        return None
    dates = []
    for value in raw[column]:
        try:
            dates.append(parse_source_date(value, config.date_format).date())
        except (ValueError, TypeError):
            continue  # okunamayan tarihleri tool'un kendi kalite kontrolü bildirir
    return dates


def _applied_labels(applied):
    """query_filters'ın uygulanan filtreleri → {'product': ['Masa Lambası'], ...} (dosya başlığından bağımsız)."""
    labels = {}
    for entry in applied or []:
        labels.setdefault(entry['field'], [])
        labels[entry['field']] += [label for label in entry['labels'] if label not in labels[entry['field']]]
    return labels


def _money_dates(money_path):
    """Para tablosundaki işlem tarihleri. Tablo yoksa ya da okunamazsa None."""
    if money_path is None:
        return None
    try:
        return [day.date() for day in read_money_table(money_path)['date'].dropna()]
    except (OSError, ValueError, KeyError):
        return None


def _statement_days(money_path, returns_rule):
    """Trendyol ekstresinin ilk işleminden son işlemine kadar bütün günler; başka dosyalarda boş."""
    days = _money_dates(money_path) if returns_rule == TRENDYOL_RETURNS else None
    if not days:
        return []
    first = min(days)
    return [first + timedelta(days=n) for n in range((max(days) - first).days + 1)]


def _missing_months(period, record_months):
    """Dönemin içindeki kaydı olmayan aylar ('2026-08'). Yalnızca dönemin bir kısmı kayıtlıysa döner;
    hiç kaydı olmayan dönemi tool zaten 'kayıt yok' diye bildirir."""
    if not record_months:
        return []
    start, end = date.fromisoformat(period['start']), date.fromisoformat(period['end'])
    months, year, month = [], start.year, start.month
    while (year, month) <= (end.year, end.month):
        months.append((year, month))
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    missing = [m for m in months if m not in record_months]
    if not missing or len(missing) == len(months):
        return []
    return [f'{y}-{m:02d}' for y, m in missing]


def _missing_note(months):
    listed = joined(month_runs(months))
    return (f'⚠ Dikkat: {listed} için dosyada hiç kayıt yok. Bu sonuç yalnızca kaydı olan aylardan hesaplandı; '
            f'eksik ayların verisi varsa o dosyayı da yükle.')


def _result_text(item, v2=None):
    """Karşılaştırma varsa önce farkı, sonra iki dönemin ayrıntılarını göster. Eksik ay uyarısı ilk paragraftan sonra.

    v2: bu sonucun v2 kaydı (state, coverage). Varsa durum cümleleri ve kapsam notları ondan yazılır (answer_v2_text):
    dosya dışı dönem, kayıt yok, eksik ayla kıyas (fark verilmez). Yoksa eski davranış.
    """
    state = v2['state'] if v2 else None
    if state in ('outside_file', 'no_records', 'insufficient_data'):
        if state == 'outside_file':
            parts = [outside_text(v2)]
        elif state == 'no_records':
            parts = [no_records_text(v2, item)]
        else:  # fark verilmez; basit kıyasta dönemin kendi cevabı gösterilir, öne çıkanlar/paket eklenmez
            parts = [insufficient_text(v2, item)] + ([item['answer'].get('text', '')] if 'comparison' in item else [])
        parts = [part for part in parts if part]
        if item.get('filters') and parts:
            parts[0] = filter_note(item['filters']) + '\n' + parts[0]
        return '\n\n'.join(parts)
    parts = [item['comparison']['text']] if 'comparison' in item else []
    parts += [answer.get('text', '') for answer in (item['answer'], item.get('previous_answer') or {})]
    parts = list(dict.fromkeys(part for part in parts if part))  # aynı uyarı iki kez yazılmasın
    notes = (coverage_notes(v2, item) if state == 'ok' else
             [_missing_note(item['missing_months'])] if item.get('missing_months') and not v2 else [])
    if notes and parts:
        head, _, rest = parts[0].partition('\n\n')
        parts[0] = '\n\n'.join(piece for piece in (head, *notes, rest) if piece)
    if item.get('filters') and parts:
        parts[0] = filter_note(item['filters']) + '\n' + parts[0]
    # Öne çıkanlar doğrudan cevabın hemen altında: uzun karşılaştırmalarda en sonda kaybolmasın.
    highlights = insight_lines(item.get('insights'))
    if highlights and parts:
        parts.insert(1, highlights)
    package = package_text(item.get('package'))
    if package and parts:
        parts.insert(1, package)
    return '\n\n'.join(parts)


def plan_question(question, *, model=None, transport=None, history=()):
    """Yalnızca araç seçimi (model isteği). Dosyaya bakmaz; sonucu answer_with_tools'a choice olarak verilir. Yerine
    oturmayan dönem hata değil, kullanıcıya sorulacak bir sorudur: 'missing' alanı taşır."""
    if _is_pick_month(question):  # model kendi cümlesiyle soruyor ve "kâr dökümü" gibi olmayan şeyler öneriyordu
        return {'calls': [], 'text': WHICH_MONTH, 'missing': 'period'}
    month = _picked_month(question, history)
    if month:  # satış + hakediş: _month_detail
        return {'calls': [{'metric': 'sales', 'period': month}], 'text': ''}
    try:
        return choose_tools(question, model=model, transport=transport, history=history)
    except PeriodError as exc:
        return {'calls': [], 'text': str(exc), 'missing': 'period'}  # yalnızca tarih kuralı; dosyadan bilgi içermez


def answer_with_tools(question, path, config, reference_date, *, model=None, transport=None, returns_rule=None,
                      history=(), summarize=False, present=False, slots=True, money_path=None, choice=None, returns_path=None):
    """Seç → çalıştır → Python metinlerini birleştir. Araç yoksa modelin sorusunu/açıklamasını döndür.

    history: önceki cevabın 'conversation' alanı. Dönen sözlüğün 'conversation' alanı bir sonraki soruya verilir.
    summarize: True ise başarılı cevaba modelden kısa bir özet istenir (summary.py). Varsayılan kapalı; açıp açmamaya
    kullanıcının ayarına bakan kapı (cli) karar verir. Özet sohbet geçmişine girmez.
    present: True ise uygun cevaplar (tek dönem toplamı, tek gün) kısa sunumla gösterilir (presentation.py); şablonun
    tamamı 'details' alanına geçer ve sohbette "göster" ile açılır. summarize de açıksa ana cümleyi ve madde seçimini
    model yapar (B), değilse Python (A).
    slots: present açıkken önce yuvalı cevap denenir (answer_selection + answer_writer; model metin yazmaz, düğme ve
    grafik de döner). Kapsam dışındaki sorular yukarıdaki kısa sunuma düşer. False: eski kısa sunum; yalnızca eval'de
    eskiyle yeniyi karşılaştırmak için, B yolu kaldırılana kadar.
    choice: araç önceden seçildiyse (plan_question) onun sonucu; model yeniden çağrılmaz (API böyle kullanır).
    """
    if choice is None:
        choice = plan_question(question, model=model, transport=transport, history=history)
    if 'missing' in choice:
        text = choice['text']
        if text == WHICH_MONTH:
            asked = _with_v2({'status': 'needs_clarification', 'tool_calls': [], 'text': text,
                              'conversation': _turn(history, question, [], text)}, question, config, path, 'period')
            return {**asked, 'buttons': _month_buttons(path, config, reference_date)}
        return _with_v2({'status': 'needs_clarification', 'tool_calls': [], 'text': text,
                         'conversation': _turn(history, question, [], text)}, question, config, path, choice['missing'])
    if not choice['calls']:
        text = _plain_refusal(choice['text']) or 'Hangi dönemi ve hangi ölçüyü istediğinizi biraz daha açar mısınız?'
        return _with_v2({'status': 'needs_clarification', 'tool_calls': [], 'text': text,
                         'conversation': _turn(history, question, [], text)}, question, config, path, 'other')
    explained = _explain_change(question, choice['calls'], reference_date) if present and slots else None
    detail = _month_detail(question, choice['calls'], history, money_path is not None) if present and slots else None
    if explained or detail:
        choice = {**choice, 'calls': explained or detail}
    cost_asked = _asks_return_cost(question, history) and any(call['metric'] == 'returns' for call in choice['calls'])
    # Dönem yoksa ya da yuvalı cevap istenmediyse iade tutarı gösterilmeden yalnızca hesaplanamadığı söylenir.
    refuse_cost = cost_asked and (not (present and slots) or _undated_returns(choice['calls'], reference_date))
    cost_asked = cost_asked and not refuse_cost
    try:
        results = run_tool_calls(choice['calls'], path, config, reference_date, returns_rule=returns_rule,
                                 money_path=money_path, returns_path=returns_path,
                                 return_cost=refuse_cost)
    except (PeriodError, FilterError) as exc:
        # Dönem yok, geçersiz veya gelecekte: başka bir dönemin rakamını göstermek yerine kullanıcıya sor.
        # Filtre mesajı dosyadaki adları içerebilir; modele yalnızca 'açıklama istendi' gider.
        options = None if isinstance(exc, FilterError) else _period_options(choice['calls'], path, config,
                                                                           reference_date)
        end = _statement_end(path, config, money_path, returns_rule) if present and options else None
        warning = options_warning(options, end, reference_date) if end else None
        text = f'{exc}\n{warning}' if warning else str(exc)
        asked = _with_v2({'status': 'needs_clarification', 'tool_calls': choice['calls'], 'text': text,
                          'conversation': _turn(history, question, choice['calls'], RESULT_ASKED)}, question, config,
                         path, 'filter' if isinstance(exc, FilterError) else 'period')
        if options:
            asked['period_options'] = options
        return asked
    statuses = {item['answer'].get('status') for item in results}
    status = 'ok' if statuses <= {'ok'} else 'partial' if 'ok' in statuses else 'unavailable'
    # v2 zarfı metinden ÖNCE: cümleler sonucun durumuna göre yazılır (dosya dışı, kayıt yok, eksik ayla kıyas).
    # Yalnızca para ölçüleri sorulduysa dosya kapsamı para tablosunun tarihlerinden (işlem tarihi).
    money_only = bool(results) and money_path is not None and all(item['metric'] in MONEY_METRICS for item in results)
    file_dates = _money_dates(money_path) if money_only else _file_dates(path, config)
    metric_dates = {}
    if file_dates and counts_by_return_day(returns_rule) and any(item['metric'] == 'returns' for item in results):
        metric_dates['returns'] = (file_dates + return_days(returns_path or path, config, returns_rule)
                                   + _statement_days(money_path, returns_rule))
    if file_dates and not money_only and returns_rule == TRENDYOL_RETURNS:  # satışla birlikte sorulan hakediş
        money_dates = _money_dates(money_path) if any(item['metric'] in MONEY_METRICS for item in results) else None
        metric_dates.update({metric: money_dates for metric in MONEY_METRICS} if money_dates else {})
    v2, v2_error = build_v2(question, {'results': results}, config, file_dates, metric_dates=metric_dates)
    v2_results = v2['results'] if v2 else [None] * len(results)
    # Son günlerde sipariş yoksa (ya da ekstre o günden önce bittiyse) bütün metin yollarının cevabı aynıdır.
    statement_end = _statement_end(path, config, money_path, returns_rule) if present else None

    def empty_or_text(item, v2_item):
        empty = empty_answer([item], [v2_item], statement_end, reference_date) if statement_end else None
        return empty or _result_text(item, v2_item)

    texts = [text for text in map(empty_or_text, results, v2_results) if text]
    text = '\n\n'.join(dict.fromkeys(texts))  # iki şehir sorusunun aynı cevabı bir kez yazılır
    empty = empty_answer(results, v2_results, statement_end, reference_date) if statement_end else None
    text = empty or text
    result = {'status': status, 'tool_calls': choice['calls'], 'results': results, 'text': text,
              'conversation': _turn(history, question, choice['calls'], RESULT_SHOWN), 'v2': v2}
    if v2_error:
        result['v2_error'] = v2_error
    if present and slots:
        without = _answer_without_missing(results, v2, path, config, reference_date, text, money_path, returns_rule,
                                          returns_path)
        if without is not None:
            result.update(without)
            if cost_asked:
                result['text'] = _with_return_cost(result['text'], None)
            return result
        pair = _profit_and_losers(results) if v2 else None
        kept = [pair[0]] if pair else range(len(results))
        slotted, slot_error = _combined_answer([results[index] for index in kept],
                                           {**v2, 'results': [v2['results'][index] for index in kept]} if v2 else v2,
                                           path, config, reference_date, text, money_path, returns_rule, returns_path)
        why = WHY_LINE if explained and slotted and slotted['table'] else None  # değişen ürün yoksa söylenecek ürün de yok
        extra = None if not slotted else why if explained else (
            _losers_line(slotted['selection'], pair[1]) if pair else None)
        if extra and slotted['selection']['state'] == 'ok':
            slotted['text'] = _before_table(slotted['text'], extra)
        if slotted and cost_asked:
            slotted['text'] = _with_return_cost(slotted['text'], slotted['selection'] if len(results) == 1 else None)
        if slot_error:
            result['selection_error'] = slot_error
        if slotted:
            result.update(slotted)
            if empty:  # düğmeler kalır
                result.update(text=empty, details=empty,
                              followup_details={'text': empty, 'phrases': list(DETAIL_PHRASES), 'kind': None})
            return result
    if cost_asked:
        result['text'] = _with_return_cost(text, None)
        return result
    # Yuvasız cevapta (ör. tek soruda satış ve sipariş) eksik son günler uyarısı sona ayrı cümle olarak yazılır.
    warning = plain_warning(results, statement_end, reference_date) if statement_end else None
    if present and presentable(results, v2):
        result['text'], outcome = present_answer(question, results, v2, use_model=summarize,
                                                 send=transport or send, model=model)
        if outcome is not None:
            result['summary'] = outcome
        if warning:
            result['text'] += '\n\n' + warning
        result.update(details=text, next_analysis='answer_details',
                      followup_details={'text': text, 'phrases': list(DETAIL_PHRASES), 'kind': None})
        return result
    # Yalnızca tamamen hesaplanmış cevap özetlenir: 'partial' bir cevabın özeti eksik kısmı gizleyebilir.
    # v2'de 'answered' olmayan (ör. fark verilemeyen kıyas) cevap da özetlenmez.
    if summarize and status == 'ok' and (v2 is None or v2['status'] == 'answered'):
        # Araç seçimiyle aynı bağlantı: testte sahte transport (veya taklit edilen send) özete de geçer.
        summary = result['summary'] = summarize_answer(question, text, model=model, transport=transport or send)
        if summary['status'] == 'ok':
            result['text'] = with_summary(summary['text'], text)
    if warning:
        result['text'] += '\n\n' + warning
    return result


def _statement_notes(item, money_path, returns_rule):
    """Trendyol verisinde satış cevabının ayrıntısına: hangi güne göre sayıldı ve dönemde tanınmayan satır var mı."""
    if returns_rule != TRENDYOL_RETURNS:
        return []
    notes = ['İadeler size geldikleri güne göre sayıldı.' if item['metric'] == 'returns' else
             'Satışlar sipariş tarihine göre sayıldı.']
    unknown = unknown_rows(read_money_table(money_path), item['period']) if money_path is not None else None
    if unknown:
        notes.append(f"Bu dönemde ekstrenizde tanımadığımız {unknown['rows']} satır var; satışla ilgiliyse bu "
                     f"rakama girmedi.")
    return notes


def _statement_end(path, config, money_path, returns_rule):
    """Trendyol ekstresinin son günü ('2026-03-01'); başka dosyalarda None (eksik son günler uyarısı yazılmaz)."""
    if returns_rule != TRENDYOL_RETURNS:
        return None
    days = _money_dates(money_path) or _file_dates(path, config)
    return max(days).isoformat() if days else None


def _slot_answer(results, v2, path, config, reference_date, details, money_path=None, returns_rule=None,
                 returns_path=None):
    """_slot_fields ve cümlelerinde kısa ürün adları; tablo, grafik ve ayrıntı tam adı yazar."""
    fields, error = _slot_fields(results, v2, path, config, reference_date, details, money_path, returns_rule,
                                 returns_path)
    if fields is not None:
        fields['text'] = shorten(fields['text'], _product_names(path, config, money_path))
    return fields, error


def _combined_answer(results, v2, path, config, reference_date, details, money_path=None, returns_rule=None,
                     returns_path=None):
    """Tek sorudaki birden çok hesap: önce bilinen ikili kalıplar, yoksa ilk hesabın cevabı ve öbürlerinin ilk cümlesi.
    Hesaplardan birinin kalıbı yoksa (None, hata): çağıran eski metne döner, hiçbir hesap sessizce düşmez."""
    source = (path, config, reference_date, details, money_path, returns_rule, returns_path)
    fields, error = _slot_answer(results, v2, *source)
    if fields is not None or error or not v2 or len(results) < 2 or len(v2['results']) != len(results):
        return fields, error
    if any(item['state'] != 'ok' for item in v2['results']):
        return None, None  # kaydı olmayan dönemi _result_text ve empty_answer kendi nedeniyle söyler
    parts = []
    for item, v2_item in zip(results, v2['results']):
        part, error = _slot_answer([item], {**v2, 'results': [v2_item]}, path, config, reference_date,
                                   _result_text(item, v2_item), money_path, returns_rule, returns_path)
        if part is None:
            return None, error
        parts.append(part)
    main, text = parts[0], parts[0]['text']
    for part in parts[1:]:
        line = part['text'].split('\n')[0]
        if line not in text:
            text = _before_table(text, line)
    details = '\n\n'.join(part['details'] for part in parts if part['details'])
    return {**main, 'text': text, 'details': details,
            'followup_details': {**main['followup_details'], 'text': details}}, None


def _product_names(path, config, money_path):
    """Dosyalarda geçen bütün ürün adları (kısa ad mağazada tek olsun diye süzgeçsiz)."""
    frames = [load_frame(path, config)] + ([read_money_table(money_path)] if money_path is not None else [])
    return {str(name) for frame in frames if frame is not None and 'product' in frame
            for name in frame['product'].dropna().unique()}


def _slot_fields(results, v2, path, config, reference_date, details, money_path=None, returns_rule=None,
                 returns_path=None):
    """Yuvalı cevap (answer_selection + answer_writer): model metin yazmaz. (alanlar, hata) — kapsam dışıysa alanlar None
    ve çağıran kısa sunuma ya da şablona döner. Seçilmeyen notlar ayrıntının başına yazılır: kaybolmaz."""
    if len(results) == 2 and v2 and len(v2['results']) == 2:
        if returns_rule == TRENDYOL_RETURNS and is_sales_pair([item['metric'] for item in results]):
            return _sales_pair_answer(results, v2, path, config, reference_date, money_path, returns_rule, returns_path)
        return _pair_answer(results, v2, path, config, reference_date, details,
                            _statement_notes(results[0], money_path, returns_rule))
    if len(results) != 1 or not v2 or len(v2['results']) != 1:
        return None, None
    try:
        selection, frame, money = _select(results[0], v2['results'][0], path, config, money_path, returns_rule,
                                          returns_path)
    except ValueError as exc:  # sözleşmeye uymayan seçim bir hatadır: cevap düşmez, eval sayar
        return None, str(exc)
    if selection is None:
        return None, None
    unit = 'TL' if (config.currency or 'TRY') == 'TRY' else config.currency
    written = write_slots(selection, results[0], reference_date, unit)
    statement_end = _statement_end(path, config, money_path, returns_rule) if money is None else None
    if statement_end:
        written = add_warning(written, selection, results[0], statement_end, reference_date)
    hidden = written['hidden'] + (_statement_notes(results[0], money_path, returns_rule) if money is None else [])
    details = _details(selection, results[0], frame, unit, hidden, money, details)
    return {'text': written['text'], 'buttons': written['buttons'],
            'button_specs': written['button_specs'], 'details': details,
            'chart': selection.chart.model_dump(mode='json') if selection.chart else None,
            'table': selection.table.model_dump(mode='json') if selection.table else None,
            'selection': selection.model_dump(mode='json'), 'next_analysis': 'answer_details',
            'followup_details': {'text': details, 'phrases': list(DETAIL_PHRASES), 'kind': None}}, None


SALES_DAY_GAP = 0.01  # iki satış rakamı yüzde 1'den az ayrılıyorsa açıklama cevabı boşuna uzatır


def _with_sales_day(selection, item, path, config):
    """Hakediş fişindeki satış, satış cevabındakini tutmuyorsa işaretler (28 Aralık): biri ekstreye geçtiği
    güne, öteki sipariş gününe göre. Kıyasta iki dönemden biri yeter."""
    if selection is None or selection.table is None or selection.table.type != 'receipt':
        return selection
    sales = next((row for row in selection.table.rows if row.label == 'sales'), None)
    if sales is None:
        return selection
    scoped = resolve_filters(path, config, item['request']['filters'])[0] if item.get('filters') else config
    frame = load_frame(path, scoped)
    pairs = [(sales.amount, item['period'])]  # sorulan dönem: ekstre ayın ortasında başlayabilir
    if selection.comparison is not None:
        pairs.append((sales.before or 0, selection.comparison.before_period.model_dump()))
    differs = any(abs(order_day_sales(frame, span) - amount) >= max(SALES_DAY_GAP * abs(amount), CHANGE_MIN_AMOUNT)
                  for amount, span in pairs)
    return selection.model_copy(update={'sales_day_differs': differs})


def _select(item, v2_item, path, config, money_path, returns_rule, returns_path):
    """Bir sonucun seçimi ve hesaplandığı tablo: (seçim, satış satırları, para tablosu); ikisinden biri None."""
    if item['metric'] in MONEY_METRICS:  # para ölçüleri ekstrenin para tablosundan
        money = read_money_table(money_path) if money_path is not None else None
        return _with_sales_day(select_money(item, v2_item, money), item, path, config), None, money
    # Süzgeçli soruda seçici süzülmüş satırlarla çalışır (aynı eşleştirme: run_tool_calls'ta çözüldü).
    source = (returns_path or path) if item['metric'] == 'returns' else path
    scoped = resolve_filters(source, config, item['request']['filters'])[0] if item.get('filters') else config
    by_return_day = item['metric'] == 'returns' and counts_by_return_day(returns_rule)
    frame = frame_by_return_day(source, scoped, returns_rule) if by_return_day else load_frame(source, scoped)
    return select_slots(item, v2_item, frame, by_return_day=by_return_day), frame, None


PAIR_DETAILS = {'returns': 'Gelen iadeler', 'payout': 'Hakediş'}


def _sales_pair_answer(results, v2, path, config, reference_date, money_path, returns_rule, returns_path):
    """Trendyol'da satış + sipariş / iade / hakediş (22 Aralık), aynı dönem ve süzgeçle: tek kısa cevap. Birinin kaydı
    yoksa olanın cümlesi ve kaydı olmayanın nedeni. Değilse (None, None)."""
    if any(item['request'].get(key) for item in results for key in ('compare_to', 'group_by', 'breakdown')):
        return None, None
    (sales_item, sales_v2), (item, v2_item) = sorted(zip(results, v2['results']),
                                                    key=lambda pair: pair[0]['metric'] != 'sales')
    if any(sales_item['period'][key] != item['period'][key] for key in ('start', 'end')) or (
            sales_item['request'].get('filters') != item['request'].get('filters')):
        return None, None
    source = (path, config, money_path, returns_rule, returns_path)
    try:
        sales, frame, _ = _select(sales_item, sales_v2, *source)
        other, other_frame, money = _select(item, v2_item, *source)
    except ValueError as exc:
        return None, str(exc)
    # Ekstrenin içindeki dönemde hiç para hareketi yoksa seçim kurulmaz; süzgeçli soruda başka nedeni de olabilir.
    no_money = (other is None and item['metric'] == 'payout' and v2_item['state'] == 'ok'
                and not item['request'].get('filters') and unknown_rows(money, item['period']) is None)
    other_ok = other is not None and other.state == 'ok'
    if (sales is None or (other is None and not no_money and v2_item['state'] != 'outside_file')
            or (item['metric'] == 'orders' and not (sales.state == 'ok' and other_ok))):
        return None, None
    unit = 'TL' if (config.currency or 'TRY') == 'TRY' else config.currency
    statement_end = _statement_end(path, config, money_path, returns_rule)

    def alone(sel, of, v2_of):
        written = write_slots(sel, of, reference_date, unit)
        empty = empty_answer([of], [v2_of], statement_end, reference_date) if statement_end else None
        if empty:
            return {**written, 'text': empty}
        return add_warning(written, sel, of, statement_end, reference_date) if statement_end else written

    main, main_item, main_frame, main_money = sales, sales_item, frame, None
    if sales.state != 'ok' or not other_ok:
        written = alone(sales, sales_item, sales_v2)
        if other_ok:
            second = [second_figure_line(other, reference_date, unit), *caution_lines(other, unit)]
            main, main_item, main_frame, main_money = other, item, other_frame, money
        elif no_money:
            second = [f"{period_name(item['period'], reference_date)} için ekstrenizde para hareketi yok."]
        elif sales.state == 'ok':  # iade ya da hakediş dönemi ekstrenin dışında
            return None, None
        else:  # ikisi de ekstrenin dışında: satışın cümlesi yeter
            second = []
        if sales.state == 'ok':  # ilk satır satış, sonra para, sonra tablo
            written = write_slots(sales, sales_item, reference_date, unit)
            late = plain_warning([sales_item], statement_end, reference_date, 'satış rakamı artabilir')
            second += [late] if late else []
            lines = written['text'].split('\n')
            written['text'] = '\n'.join([lines[0], *second, *(line for line in lines[1:] if ' · ' in line)])
        else:
            written = {**written, 'text': '\n'.join([written['text'], *second])}
    elif item['metric'] == 'orders' and is_day_answer(sales):  # günün satış cevabı sipariş sayısını da yazar
        written = alone(sales, sales_item, sales_v2)
    else:
        ending = 'bu rakamlar artabilir' if item['metric'] == 'orders' else 'satış rakamı artabilir'
        late = plain_warning([sales_item], statement_end, reference_date, ending) if statement_end else None
        written = write_sales_pair(sales, other, reference_date, unit, late)
    notes = _statement_notes(main_item, money_path, returns_rule) if main_money is None else []
    details = _details(main, main_item, main_frame, unit, [*written['hidden'], *notes], main_money,
                       _result_text(main_item, sales_v2 if main is sales else v2_item))
    if main is sales and other_ok and item['metric'] in PAIR_DETAILS:
        hidden = write_slots(other, item, reference_date, unit)['hidden']
        hidden += _statement_notes(item, money_path, returns_rule) if money is None else []
        details += f"\n\n{PAIR_DETAILS[item['metric']]}\n" + _details(other, item, other_frame, unit, hidden, money,
                                                                     _result_text(item, v2_item))
    return {'text': written['text'], 'buttons': written['buttons'],
            'button_specs': written['button_specs'], 'details': details,
            'chart': main.chart.model_dump(mode='json') if main.chart else None,
            'table': main.table.model_dump(mode='json') if main.table else None,
            'selection': main.model_dump(mode='json'),
            'selections': [sel.model_dump(mode='json') for sel in (sales, other) if sel is not None], 'next_analysis': 'answer_details',
            'followup_details': {'text': details, 'phrases': list(DETAIL_PHRASES), 'kind': None}}, None


def _pair_answer(results, v2, path, config, reference_date, details, notes=()):
    """Tek soruda iki ölçü (satış + kâr, kâr + kâr marjı), aynı dönem ve süzgeçle: tek cevap. Değilse (None, None)."""
    order = pair_order([item['metric'] for item in results])
    plain = all(not item['request'].get(key) for item in results
                for key in ('compare_to', 'group_by', 'breakdown'))
    requests = [item['request'] for item in results]
    ranking = (order == ('sales', 'profit') and all(r.get('group_by') == 'product' for r in requests)
               and not any(r.get(key) for r in requests for key in ('compare_to', 'breakdown', 'only'))
               and len({(r.get('limit'), r.get('order', 'desc')) for r in requests}) == 1)  # iki sıralama (18 Aralık)
    plain = plain or ranking
    same = (results[0]['period']['start'], results[0]['period']['end'], results[0]['request'].get('filters')) == (
        results[1]['period']['start'], results[1]['period']['end'], results[1]['request'].get('filters'))
    if order is None or not plain or not same:
        return None, None
    ranked = sorted(zip(results, v2['results']), key=lambda pair: order.index(pair[0]['metric']))
    scoped = (resolve_filters(path, config, results[0]['request']['filters'])[0]
              if results[0].get('filters') else config)
    frame = load_frame(path, scoped)
    try:
        selections = [select_slots(item, v2_item, frame) for item, v2_item in ranked]
    except ValueError as exc:
        return None, str(exc)
    if any(sel is None or sel.state != 'ok' for sel in selections):
        return None, None
    unit = 'TL' if (config.currency or 'TRY') == 'TRY' else config.currency
    written = write_pair(*selections, reference_date, unit)
    if written is None:
        return None, None
    # tablosu cevapta olan: kâr + marjda marj; adet/sipariş + kârda kâr listesi (satırda adet var)
    main = (selections[1] if ranking or order in (('profit', 'margin'), ('units', 'profit'), ('orders', 'profit'))
            else selections[0])
    details = _details(main, ranked[selections.index(main)][0], frame, unit,
                       [*written['hidden'], *notes], None, details)
    return {'text': written['text'], 'buttons': written['buttons'],
            'button_specs': written['button_specs'], 'details': details,
            'chart': main.chart.model_dump(mode='json') if main.chart else None,
            'table': main.table.model_dump(mode='json') if main.table else None,
            'selection': main.model_dump(mode='json'),
            'selections': [sel.model_dump(mode='json') for sel in selections], 'next_analysis': 'answer_details',
            'followup_details': {'text': details, 'phrases': list(DETAIL_PHRASES), 'kind': None}}, None


OPTION_PERIODS = (('Bu ay', {'type': 'relative_month', 'months_ago': 0}),
                  ('Geçen ay', {'type': 'relative_month', 'months_ago': 1}),
                  ('Son 3 ay', {'type': 'last_n', 'n': 3, 'unit': 'month'}),
                  ('Bu yıl', {'type': 'year_to_date'}))


def _period_options(calls, path, config, reference_date):
    """Dönemsiz "Ne kadar sattım?" (18 Aralık): dört dönem ve rakamları, kullanıcı birini seçsin. Rakam yeni kalıbın
    toplamıyla aynı (satış, adet, sipariş iadeler düşülmeden; kâr iadeler düşülmüş). Dosyada kaydı olmayan dönem
    yazılmaz; tek sorulu, süzgeçsiz sayı ve tutar soruları dışında None."""
    from .answer_selection import _before_returns, _in, _number
    if len(calls) != 1:
        return None
    call = calls[0]
    if ((call.get('period') or {}).get('type') != 'unspecified' or call.get('metric') not in ('sales', 'units',
                                                                                               'orders', 'profit')
            or any(call.get(key) for key in ('group_by', 'compare_to', 'filters', 'breakdown'))):
        return None
    try:
        frame = load_frame(path, config)
    except (ValueError, KeyError, OSError):
        return None
    if frame is None or 'date' not in frame or (call['metric'] == 'profit' and 'profit' not in frame):
        return None
    options, first = [], str(frame['date'].min())[:10]
    for label, spec in OPTION_PERIODS:
        span = resolve_period_spec(spec, reference_date)
        start, end = max(span['start'].isoformat(), first), span['end'].isoformat()  # dosyanın başından önce yok
        rows = _in(frame, start, end)
        if rows.empty:
            continue
        option = {'label': label, 'period': spec, 'span': {'start': start, 'end': end},
                  'metric': call['metric'], 'value': _number(_before_returns(rows, call['metric']))}
        if call['metric'] == 'sales':  # satış tutarının yanında iadelerden sonra kalan da (22 Aralık)
            option['remaining'] = _number(rows.sales.sum())
        options.append(option)
    return options or None


_OFFER_WORDS = ('yardımcı olabil', 'sorabilirsiniz', 'hesaplayabilirim', 'bakabilirim', 'gösterebilirim',
                'şunları', 'desteklenen', 'yapabileceklerim')
_FIRST_SENTENCE = re.compile(r'^(.{20,}?[.!?])(?:\s|$)', re.S)


def _plain_refusal(text):
    """Araçsız cevap tek cümle (18 Aralık: model 'desteklenen ölçüleri sayma' kuralına her zaman uymuyor): metin
    bir liste ya da 'şunları sorabilirsiniz' gibi bir teklifle devam ediyorsa yalnızca ilk cümle kalır. Soru soran
    netleştirme metinleri (tek paragraf, liste yok) olduğu gibi kalır."""
    if not text:
        return text
    text = text.strip()
    lines = text.splitlines()
    listed = any(re.match(r'\s*(?:[-•*]|\d+[.)])\s', line) for line in lines[1:])
    first = _FIRST_SENTENCE.match(text)
    if first is None:
        return text
    rest = text[first.end():].lower()
    if listed or any(word in rest for word in _OFFER_WORDS):
        return first.group(1).strip()
    return text


def _details(selection, item, frame, unit, hidden, money, old):
    """Ayrıntı: üç parça (answer_detail_parts); yazılamazsa eski şablon, seçilmeyen notlar başında."""
    try:
        new = write_details(selection, item, frame, unit, hidden, money)
    except (KeyError, ValueError, TypeError, ZeroDivisionError):
        new = None
    if new:
        return new
    if hidden:
        return 'Diğer notlar:\n' + '\n'.join(f'- {line}' for line in hidden) + '\n\n' + old
    return old


def _with_v2(result, question, config, path, missing=None):
    """v2 zarfını (AnswerResponse) ek alan olarak koy. Kullanıcıya giden metin ve eski alanlar değişmez.
    Sözleşmeye uymayan bir zarf cevabı düşürmez: 'v2' None olur ve 'v2_error' nedeni taşır (eval sayar)."""
    clarification = ({'missing': missing, 'message': result['text']} if result['status'] == 'needs_clarification'
                     else None)
    file_dates = _file_dates(path, config) if result.get('results') else None
    result['v2'], error = build_v2(question, result, config, file_dates, clarification=clarification)
    if error:
        result['v2_error'] = error
    return result


TOOL_EXAMPLES = ('Geçen ay ne kadar sattım?', "Kasım'da en çok satan 3 ürün hangisi?", 'Peki Ekim?',
                 'Bir de kâra göre sırala', "Sadece Ankara'da?", 'Geçen ayla karşılaştır',
                 'Sadece zarar eden ürünlerimi listele', 'Son 3 ayda aylık satış trendim')


def tool_conversation(path, config, reference_date, *, model=None, transport=None, returns_rule=None,
                      summarize=False, present=False, slots=True, money_path=None):
    """conversation.run_conversation için answer(question, previous) fonksiyonu.

    Sohbet geçmişi burada tutulur ve her soruda güncellenir; 'hangi dönem?' gibi açıklama turları da geçmişe girer
    ki kullanıcının 'geçen ay' cevabı önceki soruyla birlikte anlaşılsın. Model hatası sohbeti bitirmez.
    """
    state = {'turns': []}

    def answer(question, previous):
        if accepts_details(question, previous):  # kısa sunumdan sonra "göster": şablonun tamamı, modele gitmeden
            return show_details(previous)
        try:
            result = answer_with_tools(question, path, config, reference_date, model=model, transport=transport,
                                       returns_rule=returns_rule, history=state['turns'], summarize=summarize,
                                       present=present, slots=slots, money_path=money_path)
        except ValueError as exc:
            return {'status': 'error', 'tool_calls': [], 'text': f'Bu soruyu işleyemedim: {exc}'}
        state['turns'] = result['conversation']
        return result

    return answer
