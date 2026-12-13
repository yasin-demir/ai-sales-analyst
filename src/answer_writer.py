"""Şablon: yuvalardan (contracts_v2.Selection) kullanıcının gördüğü metin ve düğme yazıları. Model yok.

Her tür × durum için tek kalıp (eval/ALTIN_CEVAPLAR.md "Kalıp" ve "Yazım"):
  1. satır  cevap yuvası (liste türlerinde başlık + numaralı ya da " · " ile ayrılmış satırlar)
  2. satır  kıyas yuvası
  3. satır  not yuvası
Hitap "siz", tam cümle; yüzde yazılırsa yönü ve tutarı da yazılır; tarih bir kez; ISO tarih yok.
Seçilmeyen notlar (hidden_notes) aynı kalıpla yazılır ve ayrıntıya gider.
"""
from datetime import date

from .answer_package import fmt, signed
from .answer_v2_text import day_words, period_words
from .query_trend import MONTH_NAMES

WEEKDAYS = ('Pazartesi', 'Salı', 'Çarşamba', 'Perşembe', 'Cuma', 'Cumartesi', 'Pazar')
VOWELS = 'aeıioöuü'
BACK = 'aıou'
HARD = 'fstkçşhp'
DIGIT_WORDS = ('sıfır', 'bir', 'iki', 'üç', 'dört', 'beş', 'altı', 'yedi', 'sekiz', 'dokuz')
TEN_WORDS = ('', 'on', 'yirmi', 'otuz', 'kırk', 'elli', 'altmış', 'yetmiş', 'seksen', 'doksan')
NOUN = {'sales': 'satışınız', 'profit': 'kârınız', 'units': 'sattığınız ürün adedi', 'orders': 'sipariş sayınız'}
GROUP_NOUN = {'product': 'ürününüz', 'category': 'kategoriniz', 'region': 'bölgeniz'}
RANK_VERB = {('sales', 'desc'): 'en çok satan', ('sales', 'asc'): 'en az satan',
             ('units', 'desc'): 'en çok adet satan', ('units', 'asc'): 'en az adet satan',
             ('profit', 'desc'): 'en çok kâr getiren', ('profit', 'asc'): 'en az kâr getiren'}
BUTTON_TEXT = {'show_orders': 'Siparişleri göster', 'show_loss_products': 'Zarar eden ürünleri göster',
               'show_changed_products': 'Hangi ürünler değişti', 'pick_month': 'Bir ayı ayrıntılı göster',
               'upload_file': 'Dosya yükle'}


# --- Türkçe ekler ------------------------------------------------------------------------------------------------

def _spoken_tail(word):
    """Ekin sesini belirleyen son kelime: '2026' → 'altı', '2020' → 'yirmi', '2000' → 'bin'."""
    word = word.replace('I', 'ı').replace('İ', 'i').lower()
    if not word[-1].isdigit():
        return word
    digits = ''.join(ch for ch in word if ch.isdigit())
    if digits[-1] != '0':
        return DIGIT_WORDS[int(digits[-1])]
    if len(digits) > 1 and digits[-2] != '0':
        return TEN_WORDS[int(digits[-2])]
    return 'yüz' if len(digits) == 3 or digits[-3:] != '000' else 'bin'


def suffix(word, case):
    """Özel ada kesme işaretiyle ek: loc (Kasım'da), dat (Ekim'e), acc (Kasım'ı), gen (Kasım'ın)."""
    tail = _spoken_tail(word)
    last = [ch for ch in tail if ch in VOWELS][-1]
    back, ends_vowel, hard = last in BACK, tail[-1] in VOWELS, tail[-1] in HARD
    if case == 'loc':
        ending = ('t' if hard else 'd') + ('a' if back else 'e')
    elif case == 'dat':
        ending = ('y' if ends_vowel else '') + ('a' if back else 'e')
    elif case == 'gen':
        ending = ('n' if ends_vowel else '') + {'a': 'ı', 'ı': 'ı', 'e': 'i', 'i': 'i', 'o': 'u', 'u': 'u',
                                                 'ö': 'ü', 'ü': 'ü'}[last] + 'n'
    else:
        ending = ('y' if ends_vowel else '') + {'a': 'ı', 'ı': 'ı', 'e': 'i', 'i': 'i', 'o': 'u', 'u': 'u',
                                                 'ö': 'ü', 'ü': 'ü'}[last]
    return f"{word}'{ending}"


# --- adlar -------------------------------------------------------------------------------------------------------

def month_name(month, today):
    year, number = map(int, month.split('-'))
    return MONTH_NAMES[number - 1] + ('' if year == today.year else f' {year}')


def months_text(months, today):
    names = [month_name(m, today) for m in months]
    return names[0] if len(names) == 1 else ', '.join(names[:-1]) + ' ve ' + names[-1]


def _month_list(start, end):
    s, e = date.fromisoformat(start), date.fromisoformat(end)
    months, year, month = [], s.year, s.month
    while (year, month) <= (e.year, e.month):
        months.append(f'{year}-{month:02d}')
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return months


def _is_full_months(start, end):
    s, e = date.fromisoformat(start), date.fromisoformat(end)
    next_day = date.fromordinal(e.toordinal() + 1)
    return s.day == 1 and next_day.day == 1


def period_name(span, today):
    """'Kasım', 'Eylül–Kasım', '7 Aralık', 'Kasım 2025', '1–8 Aralık'; başka aralıklar tam tarihle."""
    start, end = (span['start'], span['end']) if isinstance(span, dict) else (span.start, span.end)
    if start == end:
        day = date.fromisoformat(start)
        return f'{day.day} {MONTH_NAMES[day.month - 1]}' + ('' if day.year == today.year else f' {day.year}')
    if _is_full_months(start, end):
        months = _month_list(start, end)
        first, last = months[0], months[-1]
        if len(months) == 1:
            return month_name(first, today)
        if first[:4] == last[:4]:
            year = '' if int(first[:4]) == today.year else f' {first[:4]}'
            return f'{MONTH_NAMES[int(first[5:]) - 1]}–{MONTH_NAMES[int(last[5:]) - 1]}{year}'
        return f'{month_name(first, today)}–{month_name(last, today)}'
    if start[:7] == end[:7]:
        return f'{int(start[8:])}–{int(end[8:])} {month_name(start[:7], today)}'
    return period_words(start, end)


def _when(span, today):
    """Tek gün: 'Dün (7 Aralık Pazartesi)', 'Bugün (...)', '5 Aralık Cumartesi günü'. Diğerleri: 'Kasım'da'."""
    if span.start != span.end:
        return suffix(period_name(span, today), 'loc')
    day = date.fromisoformat(span.start)
    label = f'{day.day} {MONTH_NAMES[day.month - 1]}' + ('' if day.year == today.year else f' {day.year}')
    label += f' {WEEKDAYS[day.weekday()]}'
    offset = (today - day).days
    return {0: f'Bugün ({label})', 1: f'Dün ({label})'}.get(offset, f'{label} günü')


def _amount(metric, value, unit):
    return fmt(metric, value, unit)


def _did(metric, value, unit):
    """'80.070 TL sattınız', '4 sipariş aldınız', '12 adet sattınız', '2.860 TL kâr ettiniz'."""
    if metric == 'orders':
        return f'{_amount(metric, value, unit)} aldınız'
    if metric == 'units':
        return f'{_amount(metric, value, unit)} sattınız'
    if metric == 'profit':
        return f'{_amount(metric, abs(value), unit)} {"zarar" if value < 0 else "kâr"} ettiniz'
    return f'{_amount(metric, value, unit)} sattınız'


# --- satırlar ----------------------------------------------------------------------------------------------------

def _answer_lines(sel, request, today, unit):
    first = sel.answer[0]
    if sel.kind == 'ranking':
        noun = GROUP_NOUN.get(request.get('group_by'), 'ürününüz')
        verb = RANK_VERB.get((first.metric, request.get('order', 'desc')), 'öne çıkan')
        count = f' {len(sel.answer)}' if len(sel.answer) > 1 else ''
        head = f'{suffix(period_name(sel.period, today), "loc")} {verb}{count} {noun}:'
        return [head] + [f'{i}. {f.label} {_amount(f.metric, f.value, unit)}' for i, f in enumerate(sel.answer, 1)]
    if sel.kind == 'trend':
        partial = ''
        file_end, period_end = date.fromisoformat(sel.file.end), date.fromisoformat(sel.period.end)
        if file_end > period_end and (file_end.year, file_end.month) != (period_end.year, period_end.month):
            month = f'{file_end.year}-{file_end.month:02d}'
            partial = f' ({month_name(month, today)} henüz {file_end.day} günlük, listede yok)'
        series = ' · '.join(f'{month_name(f.label, today)} '
                            f'{"kayıt yok" if f.value is None else _amount(f.metric, f.value, unit)}'
                            for f in sel.answer)
        return [f'Tam aylara göre {NOUN[first.metric]}{partial}:', series]
    if sel.kind == 'count':
        line = f'{_when(sel.period, today)} {_did(first.metric, first.value, unit)}'
        if len(sel.answer) > 1:
            line += f', toplam {_amount(sel.answer[1].metric, sel.answer[1].value, unit)}'
        return [line + '.']
    return [f'{_when(sel.period, today)} {_did(first.metric, first.value, unit)}.']


def _comparison_line(sel, today, unit):
    comp = sel.comparison
    if comp is None:
        return None
    if comp.type == 'typical_range':
        span = f'{comp.low}–{comp.high}' if comp.low != comp.high else f'{comp.low}'
        if comp.metric == 'orders':
            return f'Normalde günde {span} sipariş alıyorsunuz.'
        if comp.metric == 'units':
            return f'Normalde günde {span} adet satıyorsunuz.'
        low, high = _amount(comp.metric, comp.low, unit), _amount(comp.metric, comp.high, unit)
        word = 'kâr ediyorsunuz' if comp.metric == 'profit' else 'satış yapıyorsunuz'
        return f'Normalde günde {low if comp.low == comp.high else f"{low} – {high}"} {word}.'
    if comp.type == 'extremes':
        known = [f for f in sel.answer if f.value is not None]
        before_last = known[-2].value - known[-3].value if len(known) > 2 else 0
        verb = {'up': 'yükseldi', 'down': 'düştü', 'flat': 'değişmedi'}[comp.last_direction]
        again = 'yeniden ' if (comp.last_direction == 'up' and before_last < 0) or (
            comp.last_direction == 'down' and before_last > 0) else ''
        last = suffix(month_name(known[-1].label, today), 'loc')
        return (f'En yüksek ay {month_name(comp.highest, today)}, en düşük ay {month_name(comp.lowest, today)}; '
                f'{last} {NOUN[known[-1].metric]} {again}{verb}.')
    difference = comp.after - comp.before
    base = suffix(period_name(comp.before_period, today), 'dat')
    if comp.asked_period is not None:  # gün sayısı farklı: sorulan dönemin aynı günleriyle
        base = (f'{suffix(period_name(comp.asked_period, today), "gen")} aynı günlerine '
                f'({period_name(comp.before_period, today)})')
    noun = NOUN[comp.metric]
    if difference == 0:
        return f'{base} göre {noun} değişmedi ({_amount(comp.metric, comp.before, unit)}).'
    percent = f' (%{round(abs(difference) * 100 / abs(comp.before))})' if comp.before else ''
    verb = 'arttı' if difference > 0 else 'düştü'
    if comp.metric in ('orders', 'units'):  # "sipariş sayınız 7 (%23) düştü (31 → 24)": birim adda
        show = lambda value: f'{value:,.0f}'.replace(',', '.')  # noqa: E731
    else:
        show = lambda value: _amount(comp.metric, value, unit)  # noqa: E731
    return (f'{base} göre {noun} {show(abs(difference))}{percent} {verb} '
            f'({show(comp.before)} → {show(comp.after)}).')


def runs_text(months, today):
    """Ardışık aylar aralıkla: ['2026-01', ..., '2026-05'] → 'Ocak–Mayıs'."""
    runs, current = [], [months[0]]
    for month in months[1:]:
        year, number = map(int, current[-1].split('-'))
        following = f'{year + 1}-01' if number == 12 else f'{year}-{number + 1:02d}'
        if month == following:
            current.append(month)
        else:
            runs.append(current)
            current = [month]
    runs.append(current)
    names = [month_name(run[0], today) if len(run) == 1 else
             f'{month_name(run[0], today)}–{month_name(run[-1], today)}' for run in runs]
    return names[0] if len(names) == 1 else ', '.join(names[:-1]) + ' ve ' + names[-1]


def _outside_line(note, sel, today):
    before = [m for m in note.outside_file if m < sel.file.start[:7]]
    edge = (f'Dosyanız {suffix(day_words(sel.file.start), "loc")} başlıyor' if before else
            f'Dosyanız {suffix(day_words(sel.file.end), "loc")} bitiyor')
    if note.months:
        return (f'{edge} ve {months_text(note.months, today)} için kayıt yok; bu sonuç yalnızca kaydı olan '
                'aylardan hesaplandı.')
    return f'{edge}; {runs_text(note.outside_file, today)} bu sonuca dahil değil.'


def note_line(note, sel, today, unit):
    if note.type == 'missing_months' and note.outside_file:
        return _outside_line(note, sel, today)
    if note.type == 'missing_months':
        months = months_text(note.months, today)
        if sel.kind == 'trend':
            when = 'o ay' if len(note.months) == 1 else 'o aylarda'
            return f'{months} için dosyada kayıt yok; {when} satış yaptıysanız {months} verisini yükleyin.'
        return f'{months} için dosyada kayıt yok; bu sonuç yalnızca kaydı olan aylardan hesaplandı.'
    if note.type == 'loss':
        where = suffix(period_name(sel.period, today), 'loc')
        ranks = [i for i, f in enumerate(sel.answer, 1) if f.label == note.label]
        lead = f'{note.label} {ranks[0]}. sırada ama' if ranks and sel.kind == 'ranking' else note.label
        return f'{lead} {where} size {_amount("sales", abs(note.value), unit)} zarar ettirdi.'
    comp = sel.comparison
    word = 'Artışın' if comp is not None and comp.type == 'change' and comp.after >= comp.before else 'Düşüşün'
    return f'{word} en büyük kaynağı {note.label} ({signed("sales", note.value, unit)}).'


def _gap_lines(sel, item, today, unit):
    """Eksik veriyle kıyas: neden yapılamadığı, dönemin kendi rakamı, ne yapılırsa yapılabileceği."""
    months = sel.note.months if sel.note is not None and sel.note.type == 'missing_months' else []
    listed = months_text(months, today) if months else 'Bazı aylar'
    spans = [item['compare_to'], item['period']]
    gapped = [s for s in spans if set(_month_list(s['start'], s['end'])) & set(months)]
    which = ('iki dönem de' if len(gapped) == 2 else period_name(gapped[0], today) if gapped else 'bir dönem')
    first = sel.answer[0]
    return [f'Bu karşılaştırmayı yapamıyorum: {listed} için dosyada kayıt yok, {which} eksik kalır.',
            f'{_when(sel.period, today)} {_did(first.metric, first.value, unit)}.',
            f'{listed} verisini yüklerseniz karşılaştırmayı yapabilirim.']


def _empty_lines(sel, today):
    name = period_name(sel.period, today)
    if sel.state == 'outside_file':
        if sel.period.end < sel.file.start:
            edge = f'dosyanız {suffix(day_words(sel.file.start), "loc")} başlıyor'
        else:
            edge = f'dosyanız {suffix(day_words(sel.file.end), "loc")} bitiyor'
        return [f'{name} için kaydınız yok: {edge}.', f'{name} verisi başka bir dosyadaysa onu yükleyin.']
    return [f'{name} için dosyada kayıt yok.',
            f'Dosyanız {period_words(sel.file.start, sel.file.end)} arasını kapsıyor; o dönemde satış yaptıysanız '
            'verisini yükleyin.']


def button_text(button, sel, today):
    if button.action == 'show_products':
        return 'Tüm ürünleri göster' if sel.kind == 'ranking' else 'Ürünlere göre göster'
    if button.action == 'show_period':
        return f'{suffix(period_name(button.period, today), "acc")} göster'
    if button.action == 'compare':
        return (f'{period_name(button.compare_to, today)} ile '
                f'{suffix(period_name(button.period, today), "acc")} karşılaştır')
    return BUTTON_TEXT[button.action]


def write(sel, item, today, unit='TL'):
    """{'text', 'buttons', 'hidden'}: kullanıcının gördüğü metin, düğme yazıları, ayrıntıya giden not satırları."""
    if sel.state in ('outside_file', 'no_records'):
        lines = _empty_lines(sel, today)
    elif sel.state == 'insufficient_data':
        lines = _gap_lines(sel, item, today, unit)
    else:
        lines = _answer_lines(sel, item['request'], today, unit)
        lines += [line for line in (_comparison_line(sel, today, unit),
                                    sel.note and note_line(sel.note, sel, today, unit)) if line]
    return {'text': '\n'.join(lines), 'buttons': [button_text(b, sel, today) for b in sel.buttons],
            'hidden': [note_line(note, sel, today, unit) for note in sel.hidden_notes]}
