"""Native tool calling katmanı. Model OpenRouter üzerinden çağrılır; mesajlar OpenAI formatındadır.

Model yalnızca aşağıdaki kayıtlı araçlardan birini (veya birkaçını) seçer ve kullanıcının
söylediği dönemi bir forma yazar. Formu tarihe çevirmeyi ve bütün hesapları Python yapar; model
sayı üretmez, kod çalıştırmaz, kayıt dışı fonksiyon çağıramaz.
"""
from dataclasses import replace
from datetime import date
import json

from .importing import parse_source_date, read_input
from .llm_openrouter import build_payload as _openrouter_payload, send
from .order_counts import order_count_answer
from .period_comparison import compare_answers
from .period_profit import period_profit_answer
from .period_quantity import period_quantity_answer
from .period_resolver import (PERIOD_TYPES, UNITS, PeriodError, align_period_years, ensure_question_months_used,
                              ensure_question_years_used, is_complete_month, resolve_period_spec)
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
    "'Ekim'i Eylül'e göre' → period: month month=10, compare_to: month month=9 (ay adı varsa month tipini kullan). "
    "'Bu ay, geçen ayın aynı günlerine göre' → period: relative_month months_ago=0, compare_to: same_days_last_month. "
    "Karşılaştırma yoksa bu alanı hiç yazma."
)
PERIOD_PARAMETER = {
    'type': 'object',
    'properties': {
        'period': {'type': 'object', 'description': PERIOD_DESCRIPTION,
                   'properties': _PERIOD_FIELDS, 'required': ['type']},
        'compare_to': {'type': 'object', 'description': COMPARE_DESCRIPTION,
                       'properties': _PERIOD_FIELDS, 'required': ['type']},
    },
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
- İki dönem karşılaştırılıyorsa tek araç çağır: yeni dönemi period'a, öncekini compare_to'ya yaz.
  Ölçü söylenmemişse ('geçen aya göre nasılım?') get_total_sales kullan.
- Ürün/kategori/bölge filtresi, tahmin, iptal veya iade oranı gibi araçların kapsamadığı isteklerde
  araç çağırma; bunun desteklenmediğini kısaca söyle.
"""


def tool_schemas():
    """/chat/completions 'tools' alanı için OpenAI formatında fonksiyon tanımları."""
    return [{'type': 'function', 'function': {'name': name, 'description': description,
                                              'parameters': PERIOD_PARAMETER}}
            for name, (description, _handler) in TOOLS.items()]


def build_payload(question, model=None):
    return _openrouter_payload(SYSTEM_PROMPT, question, tool_schemas(), model)


def parse_tool_calls(response):
    """OpenAI formatındaki model yanıtını doğrula. Araç çağrıları veya araçsız metin cevabı döndür.

    Okunan kısım: choices[0].finish_reason ve choices[0].message.{content, tool_calls}.
    Dönen sözlük: {'calls': [{'name', 'period'[, 'compare_to']}...], 'text': str}. Kayıt dışı araç, eksik ya da
    geçersiz argüman ValueError yükseltir; böylece hiçbir hesap yanlış girdiyle çalışmaz.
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
        if not isinstance(function, dict) or function.get('name') not in TOOLS:
            raise ValueError(f'Model requested an unknown tool: {function and function.get("name")!r}')
        arguments = _json_object(function.get('arguments'))
        if not isinstance(arguments, dict) or not {'period'} <= set(arguments) <= {'period', 'compare_to'}:
            raise ValueError(f'Model sent invalid arguments for {function["name"]}: {arguments!r}')
        call = {'name': function['name']}
        for field in ('period', 'compare_to'):
            if field not in arguments or (field == 'compare_to' and arguments[field] in (None, {}, '')):
                continue
            form = _json_object(arguments[field])
            if not isinstance(form, dict) or form.get('type') not in PERIOD_TYPES:
                raise ValueError(f'Model sent invalid arguments for {function["name"]}: {arguments!r}')
            call[field] = form
        if 'period' not in call:
            raise ValueError(f'Model sent invalid arguments for {function["name"]}: {arguments!r}')
        if call.get('compare_to', {}).get('type') == 'unspecified':
            del call['compare_to']  # "karşılaştırma yok" demenin başka yolu
        key = json.dumps(call, sort_keys=True, ensure_ascii=False)
        if key not in seen:
            seen.add(key)
            calls.append(call)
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
    """Soruyu modele gönder ve doğrulanmış araç seçimini döndür. transport testlerde sahte cevap verir.

    Modelin yazdığı yıllar sorudaki yıllarla karşılaştırılır; yerleştirilemeyen bir yıl PeriodError yükseltir.
    """
    if not isinstance(question, str) or not 1 <= len(question.strip()) <= 4000:
        raise ValueError('Question must contain 1–4000 characters.')
    payload, transport = build_payload(question, model), transport or send
    try:
        choice = parse_tool_calls(transport(payload))
    except ValueError:
        # Bozuk argüman JSON'u gibi hatalar genelde tek seferlik (bir sağlayıcının parser'ı). Bir kez daha sor;
        # ikinci cevap da geçersizse hata kullanıcıya gider ve hiçbir araç çalışmaz.
        choice = parse_tool_calls(transport(payload))
    for call in choice['calls']:
        for field in ('period', 'compare_to'):
            if field in call:
                call[field] = align_period_years(question, call[field])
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


def run_tool_calls(calls, path, config, reference_date, *, returns_rule=None):
    """Seçilen araçları sırayla çalıştır. Her sonuç Python'un hesapladığı metni taşır.

    Bütün dönemler hesaptan önce çözülür; biri geçersizse hiçbir araç çalışmaz (PeriodError).
    """
    periods = [_ordered_pair(call, reference_date) for call in calls]

    def run(name, period):
        context = {'path': path, 'config': config, 'returns_rule': returns_rule, 'period_rule': period['rule']}
        return TOOLS[name][1](context, {'start': period['start'], 'end': period['end']})

    record_months = _months_with_records(path, config)
    results, seen = [], set()
    for call, (period, previous) in zip(calls, periods):
        key = (call['name'], period['start'], period['end'], previous and (previous['start'], previous['end']))
        if key in seen:  # sırası düzeltilince aynı karşılaştırmaya dönüşen tekrar
            continue
        seen.add(key)
        answer = run(call['name'], period)
        item = {'tool': call['name'], 'period': period, 'answer': answer}
        if previous is not None:
            previous_answer = run(call['name'], previous)
            comparison = compare_answers(call['name'], answer, previous_answer, period, previous)
            item.update(compare_to=previous, previous_answer=previous_answer, comparison=comparison)
        # Yalnızca gerçekten hesaplanan dönemler için: sonuç yoksa "hesaplandı" demek yanlış olur.
        checked = [(period, answer)] + ([(previous, item['previous_answer'])] if previous else [])
        missing = [month for span, result in checked if result.get('status') == 'ok'
                   for month in _missing_months(span, record_months)]
        if missing:
            item['missing_months'] = sorted(set(missing))
        results.append(item)
    return results


MONTH_NAMES = ('Ocak', 'Şubat', 'Mart', 'Nisan', 'Mayıs', 'Haziran',
               'Temmuz', 'Ağustos', 'Eylül', 'Ekim', 'Kasım', 'Aralık')


def _months_with_records(path, config):
    """Dosyada en az bir kaydı olan (yıl, ay) çiftleri. Tarih sütunu okunamazsa None: uyarı atlanır."""
    column = config.mapping.get('date')
    if not column:
        return None
    try:
        raw = read_input(path, replace(config, mapping={'date': column}))
    except (OSError, ValueError):
        return None
    if column not in raw:
        return None
    months = set()
    for value in raw[column]:
        try:
            parsed = parse_source_date(value, config.date_format)
        except (ValueError, TypeError):
            continue  # okunamayan tarihleri tool'un kendi kalite kontrolü bildirir
        months.add((parsed.year, parsed.month))
    return months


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


def _month_runs(months):
    """['2026-01', '2026-02', '2026-03', '2026-06'] → ['Ocak – Mart 2026', 'Haziran 2026']."""
    runs = []
    for text in months:
        year, month = int(text[:4]), int(text[5:])
        index = year * 12 + month - 1
        if runs and runs[-1][1] == index - 1:
            runs[-1][1] = index
        else:
            runs.append([index, index])

    def name(index, with_year=True):
        return MONTH_NAMES[index % 12] + (f' {index // 12}' if with_year else '')

    return [name(first) if first == last else
            f'{name(first, first // 12 != last // 12)} – {name(last)}' for first, last in runs]


def _missing_note(months):
    names = _month_runs(months)
    listed = ', '.join(names[:-1]) + ' ve ' + names[-1] if len(names) > 1 else names[0]
    return (f'⚠ Dikkat: {listed} için dosyada hiç kayıt yok. Bu sonuç yalnızca kaydı olan aylardan hesaplandı; '
            f'eksik ayların verisi varsa o dosyayı da yükle.')


def _result_text(item):
    """Karşılaştırma varsa önce farkı, sonra iki dönemin ayrıntılarını göster. Eksik ay uyarısı ilk paragraftan sonra."""
    parts = [item['comparison']['text']] if 'comparison' in item else []
    parts += [answer.get('text', '') for answer in (item['answer'], item.get('previous_answer') or {})]
    parts = list(dict.fromkeys(part for part in parts if part))  # aynı uyarı iki kez yazılmasın
    if item.get('missing_months') and parts:
        head, _, rest = parts[0].partition('\n\n')
        parts[0] = '\n\n'.join(piece for piece in (head, _missing_note(item['missing_months']), rest) if piece)
    return '\n\n'.join(parts)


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
        'text': '\n\n'.join(text for text in map(_result_text, results) if text),
    }
