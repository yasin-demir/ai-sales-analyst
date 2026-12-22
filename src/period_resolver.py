"""Modelin yazdığı dönem formunu takvim aralığına çevirir.

Model yalnızca kullanıcının dönemi nasıl söylediğini bir forma yazar (ör. {"type": "month", "month": 3}).
Tarih hesabını burada Python yapar; geçersiz, gelecekteki veya belirtilmemiş dönemler hesaptan önce durdurulur.
"""
from copy import deepcopy
from datetime import date, timedelta
import re

from .date_text import day_words


PERIOD_TYPES = (
    'relative_month', 'relative_day', 'date', 'month', 'year', 'year_to_date',
    'range', 'last_n', 'same_days_last_month', 'unspecified',
)
UNITS = ('day', 'week', 'month')
UNSPECIFIED_QUESTION = 'Hangi dönemi soruyorsunuz? Örneğin: bu ay, geçen ay, Mart 2025, son 7 gün.'
# Yıl söylenmeyen bir tarihin en son geçmişteki hâlini ararken geriye bakılacak en fazla yıl (29 Şubat için yeterli).
_YEAR_SEARCH = 8


class PeriodError(ValueError):
    """Dönem tarihe çevrilemedi. Mesaj kullanıcıya gösterilebilir."""


def _month_start(day):
    return day.replace(day=1)


def _previous_month_end(day):
    return _month_start(day) - timedelta(days=1)


def _month_end(year, month):
    if month == 12:
        return date(year, 12, 31)
    return date(year, month + 1, 1) - timedelta(days=1)


def _make_date(year, month, day):
    try:
        return date(year, month, day)
    except (TypeError, ValueError, OverflowError):
        raise PeriodError(f'Geçersiz tarih: {day}.{month}.{year}') from None


def _integer(form, key, minimum=0, maximum=None):
    value = form.get(key)
    if type(value) is not int or value < minimum or (maximum is not None and value > maximum):
        raise PeriodError(f"Dönemi tam anlayamadım ('{key}' eksik veya hatalı). Dönemi biraz daha açık yazar mısınız? "
                          'Örneğin: 18 Kasım, Mart 2025, son 7 gün.')
    return value


def _optional_year(form):
    return None if form.get('year') is None else _integer(form, 'year', 1, 9999)


def _latest_past(year, build, reference_date):
    """Yıl verilmişse o yılı kullan. Verilmemişse tarihin en son geçmişteki hâlini bul."""
    if year is not None:
        return build(year)
    for candidate in range(reference_date.year, reference_date.year - _YEAR_SEARCH, -1):
        try:
            value = build(candidate)
        except PeriodError:
            continue
        if value <= reference_date:
            return value
    raise PeriodError('Bu tarih son yıllarda geçerli bir gün değil.')


def _day_of(form, reference_date):
    month, day = _integer(form, 'month', 1, 12), _integer(form, 'day', 1, 31)
    return _latest_past(_optional_year(form), lambda year: _make_date(year, month, day), reference_date)


def resolve_period_spec(spec, reference_date):
    """Dönem formunu {'start': date, 'end': date} sözlüğüne çevir. Çevrilemezse PeriodError yükselt."""
    if type(reference_date) is not date:
        raise ValueError('reference_date must be a datetime.date, without a time.')
    if not isinstance(spec, dict) or spec.get('type') not in PERIOD_TYPES:
        raise PeriodError('Dönem anlaşılamadı. ' + UNSPECIFIED_QUESTION)
    kind = spec['type']

    if kind == 'unspecified':
        raise PeriodError(UNSPECIFIED_QUESTION)

    if kind == 'relative_month':
        months_ago = _integer(spec, 'months_ago', 0, 1200)
        if months_ago == 0:
            start, end = _month_start(reference_date), reference_date
        else:
            end = reference_date
            for _ in range(months_ago):
                end = _previous_month_end(end)
            start = _month_start(end)

    elif kind == 'relative_day':
        start = end = reference_date - timedelta(days=_integer(spec, 'days_ago', 0, 36500))

    elif kind == 'date':
        start = end = _day_of(spec, reference_date)

    elif kind == 'month':
        month = _integer(spec, 'month', 1, 12)
        start = _latest_past(_optional_year(spec), lambda year: date(year, month, 1), reference_date)
        end = _month_end(start.year, month)

    elif kind == 'year':
        year = _integer(spec, 'year', 1, 9999)
        start, end = date(year, 1, 1), date(year, 12, 31)

    elif kind == 'year_to_date':
        start, end = date(reference_date.year, 1, 1), reference_date

    elif kind == 'range':
        first, last = spec.get('start'), spec.get('end')
        if not isinstance(first, dict) or not isinstance(last, dict):
            raise PeriodError('Tarih aralığı için başlangıç ve bitiş günü gerekli.')
        end = _day_of(last, reference_date)
        month, day = _integer(first, 'month', 1, 12), _integer(first, 'day', 1, 31)
        year = _optional_year(first)
        if year is None:
            # Başlangıç yılı söylenmediyse bitişle aynı yıl; bitişten sonraya düşerse bir önceki yıl.
            year = end.year if _make_date(end.year, month, day) <= end else end.year - 1
        start = _make_date(year, month, day)
        if start > end:
            raise PeriodError('Tarih aralığında başlangıç bitişten sonra olamaz.')

    elif kind == 'last_n':
        count, unit = _integer(spec, 'n', 1, 3650), spec.get('unit')
        if unit == 'day':
            start, end = reference_date - timedelta(days=count - 1), reference_date
        elif unit == 'week':
            start, end = reference_date - timedelta(days=7 * count - 1), reference_date
        elif unit == 'month':
            # Son n ay: içinde bulunulan yarım ay hariç, tamamlanmış son n takvim ayı.
            end = first = _previous_month_end(reference_date)
            for _ in range(count - 1):
                first = _previous_month_end(first)
            start = _month_start(first)
        else:
            raise PeriodError("'unit' day, week veya month olmalı.")

    else:  # same_days_last_month
        previous_end = _previous_month_end(reference_date)
        start = _month_start(previous_end)
        end = previous_end.replace(day=min(reference_date.day, previous_end.day))

    if start > reference_date:
        raise PeriodError(f'Bu tarih henüz gelmedi: {day_words(start)}')
    return {'start': start, 'end': min(end, reference_date)}


_YEAR_IN_TEXT = re.compile(r'(?<!\d)(19\d{2}|20\d{2})(?!\d)')
_TYPES_WITH_YEAR = ('date', 'month', 'year', 'range')
YEAR_QUESTION = 'Sorudaki yılı döneme yerleştiremedim. Dönemi yılıyla birlikte yazar mısınız? Örneğin: Mart 2025.'


def question_years(question):
    """Soru metnindeki dört haneli yıllar."""
    return {int(year) for year in _YEAR_IN_TEXT.findall(question)}


def _year_parts(spec):
    return [spec] + [spec[key] for key in ('start', 'end') if isinstance(spec.get(key), dict)]


def align_period_years(question, spec):
    """Modelin formundaki yılları sorudaki yıllarla karşılaştır. Formun kopyasını döndürür.

    - Soruda geçmeyen bir yıl formdaysa model uydurmuştur: o yıl silinir, Python en son geçmiş kuralını uygular.
    - Soruda tek bir yıl varken yıl alan bir formda hiç yıl yoksa o yıl forma yerleştirilir.
    """
    if not isinstance(spec, dict):
        return spec
    asked = question_years(question)
    spec = deepcopy(spec)
    if spec.get('type') in ('month', 'date') and spec.get('year') is None:
        # Model yılı bazen ay formunun içine değil start/end içine yazıyor: {'month': 3, 'start': {'year': 2025}}
        for key in ('start', 'end'):
            if isinstance(spec.get(key), dict) and spec[key].get('year') is not None:
                spec['year'] = spec[key]['year']
                break
    parts = _year_parts(spec)
    for part in parts:
        if part.get('year') is not None and part['year'] not in asked:
            del part['year']
    if any(part.get('year') is not None for part in parts):
        return spec
    if spec.get('type') == 'year' and not asked:  # yıl tipi seçilmiş ama soruda yıl yok
        raise PeriodError(YEAR_QUESTION)
    if len(asked) == 1 and spec.get('type') in _TYPES_WITH_YEAR:
        target = spec['end'] if spec['type'] == 'range' and isinstance(spec.get('end'), dict) else spec
        target['year'] = next(iter(asked))
    return spec


def ensure_question_years_used(question, specs):
    """Sorudaki her yıl en az bir dönem formunda kullanılmalı; aksi hâlde yanlış yılın rakamı gösterilebilir."""
    used = {part['year'] for spec in specs if isinstance(spec, dict)
            for part in _year_parts(spec) if part.get('year') is not None}
    if question_years(question) - used:
        raise PeriodError(YEAR_QUESTION)


_MONTH_STEMS = ('ocak', 'subat', 'mart', 'nisan', 'mayis', 'haziran',
                'temmuz', 'agustos', 'eylul', 'ekim', 'kasim', 'aralik')
_MONTH_IN_TEXT = re.compile(r'\b(' + '|'.join(_MONTH_STEMS) + r')')  # ay adı kelime başında
_ASCII = str.maketrans('çğıöşüâî', 'cgiosuai')
MONTH_QUESTION = 'Sorudaki ayı döneme yerleştiremedim. Ayı açıkça yazar mısınız? Örneğin: Ekim 2026 ile Eylül 2026.'


def question_months(question):
    """Soru metninde adı geçen aylar (1–12). 'Eylül'e', 'Ekim'de' gibi ekli hâller de sayılır."""
    text = question.replace('İ', 'i').replace('I', 'ı').lower().translate(_ASCII)
    return {_MONTH_STEMS.index(stem) + 1 for stem in _MONTH_IN_TEXT.findall(text)}


def _form_months(spec):
    """Formun açıkça içerdiği aylar. Göreli formlar (bu ay, geçen ay, son 3 ay) hiçbir ayı adıyla içermez."""
    if not isinstance(spec, dict):
        return set()
    if spec.get('type') == 'year':
        return set(range(1, 13))
    if spec.get('type') in ('month', 'date') and isinstance(spec.get('month'), int):
        return {spec['month']}
    if spec.get('type') == 'range' and all(isinstance(spec.get(k), dict) and isinstance(spec[k].get('month'), int)
                                           for k in ('start', 'end')):
        first, last = spec['start']['month'], spec['end']['month']
        span = (last - first) % 12
        return {(first - 1 + step) % 12 + 1 for step in range(span + 1)}
    return set()


def ensure_question_months_used(question, specs):
    """Sorudaki her ay adı en az bir formda yer almalı.

    Model 'Ekim'i Eylül'le karşılaştır' sorusunu 'bu ay / geçen ay' diye yazarsa başka ayların rakamı gösterilirdi.
    """
    used = set().union(*(_form_months(spec) for spec in specs)) if specs else set()
    if question_months(question) - used:
        raise PeriodError(MONTH_QUESTION)


def is_complete_month(start, end):
    """Aralık tek bir takvim ayının tamamı mı?"""
    return start.day == 1 and start.year == end.year and start.month == end.month \
        and end == _month_end(end.year, end.month)
