"""v2 durumuna göre kullanıcıya giden cümleler (2b). Rakam ve tarih v2 zarfından gelir; metinden tahmin yok.

  outside_file       → dönem dosyanın dışında: dosyanın kapsadığı aralık + sorulabilecek ay
  no_records         → dönemde kayıt yok (sıfır satış iddiası yok) + en yakın kayıt
  insufficient_data  → fark VERİLMEZ (eksik ayla kıyas sahte değişim gösterir); dönemin kendi rakamı gösterilir
  ok                 → kırpılmış dönem ve kayıtsız ay notları; dosya dışı aylar "kayıt yok" diye sayılmaz
"""
from calendar import monthrange
from datetime import date

from .query_trend import MONTH_NAMES, joined, month_runs


def day_words(value):
    day = date.fromisoformat(value) if isinstance(value, str) else value
    return f'{day.day} {MONTH_NAMES[day.month - 1]} {day.year}'


def period_words(start, end):
    """'Kasım 2026', 'Ocak – Aralık 2025', '8 Aralık 2026', '1 Haziran 2026 – 30 Kasım 2026'."""
    start = date.fromisoformat(start) if isinstance(start, str) else start
    end = date.fromisoformat(end) if isinstance(end, str) else end
    if start == end:
        return day_words(start)
    if start.day == 1 and end.day == monthrange(end.year, end.month)[1]:
        months, year, month = [], start.year, start.month
        while (year, month) <= (end.year, end.month):
            months.append(f'{year}-{month:02d}')
            year, month = (year + 1, 1) if month == 12 else (year, month + 1)
        return joined(month_runs(months))
    return f'{day_words(start)} – {day_words(end)}'


def _span(cov):
    return period_words(cov['requested']['start'], cov['requested']['end'])


def _months(months):
    return joined(month_runs(months))


def last_full_month(cov):
    """Dosyadaki son tam ay ('Kasım 2026'); dosya ayın son gününde bitmiyorsa bir önceki ay."""
    first, last = date.fromisoformat(cov['file']['start']), date.fromisoformat(cov['file']['end'])
    year, month = last.year, last.month
    if last.day != monthrange(year, month)[1]:
        year, month = (year - 1, 12) if month == 1 else (year, month - 1)
    if (year, month) < (first.year, first.month) or ((year, month) == (first.year, first.month) and first.day != 1):
        return None
    return f'{MONTH_NAMES[month - 1]} {year}'


def outside_text(result):
    cov, before = result['coverage'], result.get('compare_coverage')
    spans = _span(cov) + (f' ve {_span(before)}' if before and not before['overlaps_file'] else '')
    text = (f'{spans} dosyanın kapsamı dışında: dosyandaki kayıtlar {day_words(cov["file"]["start"])} ile '
            f'{day_words(cov["file"]["end"])} arasında. Bu döneme ait kayıtların varsa o dosyayı da yükleyebilirsin.')
    month = last_full_month(cov)
    return text + (f' Dosyadaki son tam ay {month}; o ayı sorabilirsin.' if month else '')


def no_records_text(result, item):
    cov = result['coverage']
    text = f'{_span(cov)} için dosyada kayıt yok.' if cov else 'Bu dönem için dosyada kayıt yok.'
    nearest = item.get('nearest_records') or {}
    scope = 'Bu seçimle' if item.get('filters') else 'Dosyada'
    if nearest.get('before'):
        text += f' {scope} son kayıt {day_words(nearest["before"])}.'
    elif nearest.get('after'):
        text += f' {scope} ilk kayıt {day_words(nearest["after"])}.'
    if cov and cov['months_without_records'] and not item.get('filters'):
        text += ' O ayda satış olmadığı mı yoksa verinin eksik olduğu mu dosyadan anlaşılmıyor.'
    return text


def _gap_reasons(cov):
    if cov is None:
        return []
    if not cov['overlaps_file']:
        return [f'{_span(cov)} dosyanın kapsamı dışında (dosyan {day_words(cov["file"]["start"])} – '
                f'{day_words(cov["file"]["end"])} arasını kapsıyor)']
    reasons = []
    if cov['months_outside_file']:
        reasons.append(f'{_months(cov["months_outside_file"])} dosyanın kapsamı dışında')
    if cov['months_without_records']:
        reasons.append(f'{_months(cov["months_without_records"])} için dosyada hiç kayıt yok')
    return reasons


def insufficient_text(result, item):
    """Fark verilmez. Basit kıyasta dönemin kendi cevabı ardından gelir; gruplu kıyasta sıralama ayrıca sorulur."""
    cov, before = result.get('coverage'), result.get('compare_coverage')
    reasons = list(dict.fromkeys(_gap_reasons(cov) + _gap_reasons(before)))
    now = _span(cov) if cov else 'Bu dönem'
    then = _span(before) if before else 'önceki dönem'
    if not reasons:  # kapsam tam ama önceki dönem hesaplanamadı: motorun kendi nedeni
        return f'⚠ {now} ile {then} karşılaştırılamıyor: ' + (item.get('comparison') or {}).get(
            'text', 'önceki dönem hesaplanamadı.')
    head = (f'⚠ {now} ile {then} karşılaştırılamıyor: {joined(reasons)}. Eksik bir dönemle kıyas sahte bir artış '
            f'ya da düşüş gösterir; bu yüzden fark verilmedi.')
    if 'comparison' in item:
        return head + f' Aşağıda yalnızca {now} sonucu var.'
    return head + f' {now} sıralamasını ayrıca sorabilirsin.'


def coverage_notes(result, item):
    """Başarılı sonucun altındaki notlar: kırpılmış dönem ve dosya içindeki kayıtsız aylar (ayrı ayrı)."""
    cov = result.get('coverage')
    if not cov:
        return []
    notes = []
    start, end = cov['requested']['start'], cov['requested']['end']
    if start < cov['file']['start']:
        notes.append(f'Not: Dosyan {day_words(cov["file"]["start"])} tarihinde başlıyor; bu sonuç '
                     f'{period_words(cov["file"]["start"], min(end, cov["file"]["end"]))} dönemini kapsıyor.')
    if end > cov['file']['end']:
        notes.append(f'Not: Dosyandaki son kayıt {day_words(cov["file"]["end"])}; sonrası hesaba girmedi.')
    if cov['months_without_records'] and item['request'].get('group_by') != 'month':  # trend tablosu boş ayı gösterir
        notes.append(f'⚠ Dikkat: {_months(cov["months_without_records"])} için dosyada hiç kayıt yok. Bu sonuç '
                     f'yalnızca kaydı olan aylardan hesaplandı; o ayda satış olmadığı mı yoksa verinin eksik olduğu '
                     f'mu dosyadan anlaşılmıyor.')
    return notes
