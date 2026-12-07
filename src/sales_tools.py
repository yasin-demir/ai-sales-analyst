"""Yerel Ollama için native tool calling katmanı.

Model yalnızca aşağıdaki kayıtlı araçlardan birini (veya birkaçını) seçer ve kullanıcının
söylediği dönemi bir forma yazar. Formu tarihe çevirmeyi ve bütün hesapları Python yapar; model
sayı üretmez, kod çalıştırmaz, kayıt dışı fonksiyon çağıramaz.
"""
import json

from .intent_ollama import _local_model, _send
from .order_counts import order_count_answer
from .period_profit import period_profit_answer
from .period_quantity import period_quantity_answer
from .period_resolver import (PERIOD_TYPES, UNITS, PeriodError, align_period_years, ensure_question_years_used,
                              is_complete_month, resolve_period_spec)
from .period_sales import period_sales_answer
from .returns import product_returns_answer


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
PERIOD_PARAMETER = {
    'type': 'object',
    'properties': {'period': {
        'type': 'object',
        'description': PERIOD_DESCRIPTION,
        'properties': {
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
        },
        'required': ['type'],
    }},
    'required': ['period'],
}

# Ad → (modelin gördüğü açıklama, Python hesabı). Açıklamalar modelin tek seçim kaynağıdır.
TOOLS = {
    'get_total_sales': (
        "Seçilen dönemdeki toplam satış TUTARINI (ciro, kaç liralık satış) hesaplar. "
        "'Ne kadar sattım', 'cirom ne kadar', 'kaç liralık satış' soruları içindir; ürün adedi için kullanma.",
        lambda ctx, period: period_sales_answer(ctx['path'], ctx['config'], period,
                                                returns_rule=ctx.get('returns_rule')),
    ),
    'get_units_sold': (
        "Seçilen dönemde satılan toplam ÜRÜN ADEDİNİ (kaç tane / kaç parça ürün) hesaplar. "
        "Para tutarı veya sipariş sayısı için kullanma.",
        lambda ctx, period: period_quantity_answer(ctx['path'], ctx['config'], period,
                                                   returns_rule=ctx.get('returns_rule'),
                                                   completed_month=ctx['period_rule'] == 'complete_month'),
    ),
    'get_net_profit': (
        "Seçilen dönemdeki toplam kâr veya zararı (para kazandım mı, bana ne kaldı, net kâr) hesaplar.",
        lambda ctx, period: period_profit_answer(ctx['path'], ctx['config'], period,
                                                 returns_rule=ctx.get('returns_rule')),
    ),
    'get_returns': (
        "Seçilen dönemde iade edilen ürünleri, iade adedini ve iade tutarını listeler. "
        "Sipariş iptalleri ve satışa göre iade oranı (yüzde) bu aracın kapsamında değildir.",
        lambda ctx, period: product_returns_answer(ctx['path'], ctx['config'], period, ctx.get('returns_rule')),
    ),
    'get_order_count': (
        "Seçilen dönemde alınan SİPARİŞ sayısını hesaplar. Ürün adedi veya satış tutarı için kullanma.",
        lambda ctx, period: order_count_answer(ctx['path'], ctx['config'], period,
                                               allow_average=ctx.get('returns_rule') is None),
    ),
}

SYSTEM_PROMPT = """Sen bir satış analiz asistanısın. Kullanıcının sorusunu cevaplamak için yalnızca verilen araçları çağır.
- Hesap yapma, sayı uydurma. Hesabı araçlar yapar.
- Yalnızca sorulan ölçüler için araç çağır. Soru birden fazla ölçü istiyorsa her ölçü için ayrı araç çağır.
- Dönemi period formuna kullanıcının söylediği gibi yaz. Tarih hesaplama, söylenmeyen yılı yazma.
- Soruda dönem yoksa period.type=unspecified yaz; bu ayı veya bugünü varsayma.
- Ürün/kategori/bölge filtresi, tahmin, iptal veya iade oranı gibi araçların kapsamadığı isteklerde
  araç çağırma; bunun desteklenmediğini kısaca söyle.
"""


def tool_schemas():
    """Ollama /api/chat 'tools' alanı için OpenAI uyumlu fonksiyon tanımları."""
    return [{'type': 'function', 'function': {'name': name, 'description': description,
                                              'parameters': PERIOD_PARAMETER}}
            for name, (description, _handler) in TOOLS.items()]


def build_payload(question, model=None):
    return {
        'model': _local_model(model), 'stream': False, 'think': False, 'tools': tool_schemas(),
        'options': {'temperature': 0, 'num_ctx': 4096, 'num_predict': 256},
        'messages': [{'role': 'system', 'content': SYSTEM_PROMPT},
                     {'role': 'user', 'content': question.strip()}],
    }


def parse_tool_calls(response):
    """Model yanıtını doğrula. Araç çağrıları veya araçsız metin cevabı döndür.

    Dönen sözlük: {'calls': [{'name', 'period'}...], 'text': str}. Kayıt dışı araç, eksik ya da
    geçersiz argüman ValueError yükseltir; böylece hiçbir hesap yanlış girdiyle çalışmaz.
    """
    if not isinstance(response, dict) or response.get('done') is not True or response.get('done_reason') not in (None, 'stop'):
        raise ValueError('Local model response is incomplete; no tool was executed.')
    message = response.get('message')
    if not isinstance(message, dict):
        raise ValueError('Local model response has no message.')
    calls, seen = [], set()
    for raw in message.get('tool_calls') or []:
        function = raw.get('function') if isinstance(raw, dict) else None
        if not isinstance(function, dict) or function.get('name') not in TOOLS:
            raise ValueError(f'Model requested an unknown tool: {function and function.get("name")!r}')
        arguments = _json_object(function.get('arguments'))
        period = _json_object(arguments.get('period')) if isinstance(arguments, dict) else None
        if set(arguments or ()) != {'period'} or not isinstance(period, dict) or period.get('type') not in PERIOD_TYPES:
            raise ValueError(f'Model sent invalid arguments for {function["name"]}: {arguments!r}')
        key = (function['name'], json.dumps(period, sort_keys=True, ensure_ascii=False))
        if key not in seen:
            seen.add(key)
            calls.append({'name': function['name'], 'period': period})
    text = message.get('content') if isinstance(message.get('content'), str) else ''
    return {'calls': calls, 'text': text.strip()}


def _json_object(value):
    """Bazı modeller iç içe nesneleri JSON metni olarak yollar; metni sözlüğe çevir."""
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return None
    return value


def choose_tools(question, *, model=None, transport=None):
    """Soruyu yerel modele gönder ve doğrulanmış araç seçimini döndür.

    Modelin yazdığı yıllar sorudaki yıllarla karşılaştırılır; yerleştirilemeyen bir yıl PeriodError yükseltir.
    """
    if not isinstance(question, str) or not 1 <= len(question.strip()) <= 4000:
        raise ValueError('Question must contain 1–4000 characters.')
    choice = parse_tool_calls((transport or _send)(build_payload(question, model)))
    for call in choice['calls']:
        call['period'] = align_period_years(question, call['period'])
    if choice['calls']:
        ensure_question_years_used(question, [call['period'] for call in choice['calls']])
    return choice


def resolve_period(period, reference_date):
    """Modelin yazdığı dönem formunu referans tarihe göre takvim aralığına çevir. Çevrilemezse PeriodError."""
    bounds = resolve_period_spec(period, reference_date)
    rule = 'complete_month' if is_complete_month(bounds['start'], bounds['end']) else period['type']
    return {'start': bounds['start'].isoformat(), 'end': bounds['end'].isoformat(), 'rule': rule}


def run_tool_calls(calls, path, config, reference_date, *, returns_rule=None):
    """Seçilen araçları sırayla çalıştır. Her sonuç Python'un hesapladığı metni taşır.

    Bütün dönemler hesaptan önce çözülür; biri geçersizse hiçbir araç çalışmaz (PeriodError).
    """
    periods = [resolve_period(call['period'], reference_date) for call in calls]
    results = []
    for call, period in zip(calls, periods):
        context = {'path': path, 'config': config, 'returns_rule': returns_rule, 'period_rule': period['rule']}
        answer = TOOLS[call['name']][1](context, {'start': period['start'], 'end': period['end']})
        results.append({'tool': call['name'], 'period': period, 'answer': answer})
    return results


def answer_with_tools(question, path, config, reference_date, *, model=None, transport=None, returns_rule=None):
    """Seç → çalıştır → Python metinlerini birleştir. Araç yoksa modelin sorusunu/açıklamasını döndür."""
    try:
        choice = choose_tools(question, model=model, transport=transport)
    except PeriodError as exc:
        return {'status': 'needs_clarification', 'tool_calls': [], 'text': str(exc)}
    if not choice['calls']:
        return {'status': 'needs_clarification', 'tool_calls': [],
                'text': choice['text'] or 'Hangi dönemi ve hangi ölçüyü istediğini biraz daha açar mısın?'}
    try:
        results = run_tool_calls(choice['calls'], path, config, reference_date, returns_rule=returns_rule)
    except PeriodError as exc:
        # Dönem yok, geçersiz veya gelecekte: başka bir dönemin rakamını göstermek yerine kullanıcıya sor.
        return {'status': 'needs_clarification', 'tool_calls': choice['calls'], 'text': str(exc)}
    statuses = {item['answer'].get('status') for item in results}
    return {
        'status': 'ok' if statuses <= {'ok'} else 'partial' if 'ok' in statuses else 'unavailable',
        'tool_calls': choice['calls'], 'results': results,
        'text': '\n\n'.join(item['answer'].get('text', '') for item in results if item['answer'].get('text')),
    }
