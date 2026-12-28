"""Şablon: yuvalardan (contracts_v2.Selection) kullanıcının gördüğü metin ve düğme yazıları. Model yok.

Her tür × durum için tek kalıp (eval/ALTIN_CEVAPLAR.md "Kalıp" ve "Yazım"):
  1. satır  cevap yuvası (liste türlerinde başlık + numaralı ya da " · " ile ayrılmış satırlar)
  2. satır  kıyas yuvası
  3. satır  not yuvası
Hitap "siz", tam cümle; yüzde yazılırsa yönü ve tutarı da yazılır; tarih bir kez; ISO tarih yok.
Seçilmeyen notlar (hidden_notes) aynı kalıpla yazılır ve ayrıntıya gider.

Bir gün cevabı yeni kalıpla (17 Aralık 2026, eval/CEVAP_KALIBI.md): ilk satır rakam ve adet,
ikinci satır hüküm (olağan aralığa göre iyi / normal / zayıf gün), üçüncü satır iade ya da günü taşıyan ürün; altında
o günün ürün tablosu. Diğer türler sırayla bu kalıba geçecek.
"""
from datetime import date, timedelta

from .answer_package import fmt, signed
from .answer_selection import MIN_RATE_UNITS
from .contracts_v2 import significant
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
             ('profit', 'desc'): 'en çok kâr getiren', ('profit', 'asc'): 'en az kâr getiren',
             ('orders', 'desc'): 'en çok sipariş gelen', ('orders', 'asc'): 'en az sipariş gelen'}
BUTTON_TEXT = {'show_orders': 'Siparişleri göster', 'show_loss_products': 'Zarar eden ürünleri göster',
               'show_changed_products': 'Hangi ürünler değişti', 'pick_month': 'Bir ayı ayrıntılı göster',
               'upload_file': 'Dosya yükle', 'monthly_rate': 'Ay ay iade oranı'}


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
    """Özel ada kesme işaretiyle ek: loc (Kasım'da), abl (Ekim'den), dat (Ekim'e), acc (Kasım'ı), gen (Kasım'ın),
    ins (Ekim'le)."""
    tail = _spoken_tail(word)
    last = [ch for ch in tail if ch in VOWELS][-1]
    back, ends_vowel, hard = last in BACK, tail[-1] in VOWELS, tail[-1] in HARD
    if case in ('loc', 'abl'):
        ending = ('t' if hard else 'd') + ('a' if back else 'e') + ('n' if case == 'abl' else '')
    elif case == 'ins':
        ending = ('y' if ends_vowel else '') + 'l' + ('a' if back else 'e')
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
    """Tek gün: 'Dün, 7 Aralık Pazartesi,', 'Bugün, ...,', '5 Aralık Cumartesi günü'. Diğerleri: 'Kasım'da'."""
    if span.start != span.end:
        return suffix(period_name(span, today), 'loc')
    day = date.fromisoformat(span.start)
    label = f'{day.day} {MONTH_NAMES[day.month - 1]}' + ('' if day.year == today.year else f' {day.year}')
    label += f' {WEEKDAYS[day.weekday()]}'
    offset = (today - day).days
    return {0: f'Bugün, {label},', 1: f'Dün, {label},'}.get(offset, f'{label} günü')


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


# --- bir gün (17 Aralık kalıbı) ---------------------------------------------------------------------------------

DAY_METRICS = ('sales', 'orders', 'units')
GOOD_DAY_SHARE = 0.4  # günün satışının bu kadarı tek üründense "günü yukarı çeken" yazılır


def _count(value):
    return f'{int(value):,}'.replace(',', '.')


def possessive(number):
    """Sayıya 3. tekil iyelik eki: 1'i, 2'si, 3'ü, 6'sı, 9'u, 10'u."""
    tail = _spoken_tail(str(number))
    last = [ch for ch in tail if ch in VOWELS][-1]
    vowel = {'a': 'ı', 'ı': 'ı', 'e': 'i', 'i': 'i', 'o': 'u', 'u': 'u', 'ö': 'ü', 'ü': 'ü'}[last]
    return f"{number}'{'s' if tail[-1] in VOWELS else ''}{vowel}"


def is_new_total(sel):
    """17 Aralık kalıbıyla yazılan sayı ve tutar cevabı (satış, sipariş, adet)."""
    return sel.state == 'ok' and sel.kind in ('count', 'total') and sel.answer[0].metric in DAY_METRICS


def is_day_answer(sel):
    return is_new_total(sel) and sel.period.start == sel.period.end


def _day_head(span, today):
    """'Dün, 7 Aralık Pazartesi,' · 'Bugün, 8 Aralık Salı,' · '18 Kasım Çarşamba'."""
    day = date.fromisoformat(span.start)
    label = f'{day.day} {MONTH_NAMES[day.month - 1]}' + ('' if day.year == today.year else f' {day.year}')
    label += f' {WEEKDAYS[day.weekday()]}'
    return {0: f'Bugün, {label},', 1: f'Dün, {label},'}.get((today - day).days, label)


def _figure(sel, metric):
    return next((f.value for f in sel.answer if f.metric == metric), None)


WEAK_DAY, NORMAL_DAY = 'Zayıf bir gün', 'Normal bir gün'  # late_orders eksik günde başına 'Şimdilik' koyar


def _verdict(sel, today, unit):
    """'Normal bir gün; genelde günde 3–4 sipariş alıyorsunuz.' Hüküm olağan aralıktan; bugün henüz bitmedi."""
    comp = sel.comparison
    if comp is None or comp.type != 'typical_range':
        return None
    value = _figure(sel, comp.metric)
    if (today - date.fromisoformat(sel.period.start)).days == 0:
        lead = 'Gün henüz bitmedi'
    else:
        lead = 'İyi bir gün' if value > comp.high else WEAK_DAY if value < comp.low else NORMAL_DAY
    if comp.metric in ('orders', 'units'):
        span = _count(comp.low) if comp.low == comp.high else f'{_count(comp.low)}–{_count(comp.high)}'
        habit = f'{span} sipariş alıyorsunuz' if comp.metric == 'orders' else f'{span} ürün satıyorsunuz'
    else:
        high = _amount(comp.metric, comp.high, unit)
        span = high if comp.low == comp.high else f'{_count(comp.low)}–{high}'
        habit = f'{span} kâr ediyorsunuz' if comp.metric == 'profit' else f'{span} satıyorsunuz'
    return f'{lead}; genelde günde {habit}.'


def _left(sales, back, unit, verb='kaldı'):
    """'; iadelerden sonra 80.070 TL kaldı' — iade yoksa boş. Satış tutarı yazan cümlenin sonuna eklenir."""
    return f'; iadelerden sonra {_amount("sales", sales - back.sales, unit)} {verb}' if back is not None else ''


# "Elinizde kaldı" denmez (27 Aralık): bu tutardan komisyon ve kargo daha düşülmedi, satıcının eline geçen değil.
SALES_AFTER_RETURNS = 'iadeler düşülünce satışınız'


def _returns_line(sel, unit):
    """'Bir Kahve Fincanı iade edildi; iadeler düşülünce satışınız 1.410 TL.' — cevap satış tutarını yazıyorsa kalan da yazılır."""
    sales, back = _figure(sel, 'sales'), sel.returned
    if back is None:
        return None
    who = (('Bir ' if back.units == 1 else f'{_count(back.units)} ') + back.label if back.label
           else f'{_count(back.units)} ürün')
    if sales is not None:
        return f'{who} iade edildi; {SALES_AFTER_RETURNS} {_amount("sales", sales - back.sales, unit)}.'
    return f'{who} iade edildi.'


def _day_third(sel, unit):
    """İade varsa iade cümlesi; yoksa iyi bir günde günü taşıyan tek ürün."""
    sales = _figure(sel, 'sales')
    if sel.returned is not None:
        return _returns_line(sel, unit)
    comp, table = sel.comparison, sel.table
    if (table is None or sales is None or sales <= 0 or comp is None or comp.type != 'typical_range'
            or _figure(sel, comp.metric) <= comp.high):
        return None
    top = table.rows[0]
    if top.products > 1 or top.sales < GOOD_DAY_SHARE * sales:
        return None
    many = 'tek bir' if top.units == 1 else _count(top.units)
    return f'Günü yukarı çeken {many} {top.label}: {_amount("sales", top.sales, unit)}.'


def table_lines(table, unit, returned=None):
    """Tablonun metin hâli (terminal ve eval raporu için): 'Vazo · 3 adet · 780 TL', iade varsa adette. Sonu fiş
    gibi biter (17 Aralık): Satış, iade varsa İade ve Kalan; metindeki "iadeler düşülünce satışınız …" ile aynı rakamda."""
    def line(row):
        name = f'{row.label} {row.products} ürün' if row.products > 1 else row.label
        units = f'{_count(row.units)} adet' + (f", {possessive(row.returned_units)} iade" if row.returned_units else '')
        return f'{name} · {units} · {_amount("sales", row.sales, unit)}'
    lines = [line(row) for row in table.rows]
    units, sales = sum(row.units for row in table.rows), sum(row.sales for row in table.rows)
    if len(table.rows) > 1 or returned is not None:
        lines.append(f'Satış · {_count(units)} adet · {_amount("sales", sales, unit)}')
    if returned is not None:
        lines.append(f'İade · {_count(returned.units)} adet · {signed("sales", -returned.sales, unit).replace("-", "−")}')
        lines.append(f'Kalan · {_count(units - returned.units)} adet · '
                     f'{_amount("sales", sales - returned.sales, unit)}')
    return lines


def _day_lines(sel, today, unit):
    first = _first_line(_day_head(sel.period, today), sel, unit, day=True) + '.'
    lines = [first] + [line for line in (_verdict(sel, today, unit), _day_third(sel, unit),
                                         sel.note and note_line(sel.note, sel, today, unit)) if line]
    return lines + (table_lines(sel.table, unit, sel.returned) if sel.table else [])


# --- süzgeç (17 Aralık kalıbı) ----------------------------------------------------------------------------------

SCOPE_ORDER = ('region', 'category', 'product')
# Son süzgecin eki fiile göre: satış "Ankara'da … sattınız", "Masa Lambası ürününden … sattınız"; sipariş
# "Ankara'dan … aldınız", "Masa Lambası ürünü için … aldınız"; kıyas ve kâr hep bulunma eki. Ürün adına ek yok.
SCOPE_CASES = {'sell': {'region': 'loc', 'category': 'loc', 'product': 'abl'},
               'orders': {'region': 'abl', 'category': 'loc', 'product': 'for'},
               'loc': {'region': 'loc', 'category': 'loc', 'product': 'loc'}}
SCOPE_NOUNS = {'category': ({'loc': 'kategorisinde', 'abl': 'kategorisinden', 'for': 'kategorisi için'},
                            {'loc': 'kategorilerinde', 'abl': 'kategorilerinden', 'for': 'kategorileri için'}),
               'product': ({'loc': 'ürününde', 'abl': 'ürününden', 'for': 'ürünü için'},
                           {'loc': 'ürünlerinde', 'abl': 'ürünlerinden', 'for': 'ürünleri için'})}


def _joined(labels):
    return labels[0] if len(labels) == 1 else ', '.join(labels[:-1]) + ' ve ' + labels[-1]


def scope_words(sel, verb='loc'):
    """"Ankara'da", "İstanbul ve Ankara'dan", "Mutfak kategorisinde", "Avize ve Vazo ürünlerinden"; süzgeç yoksa ''.
    Birden çok alan: bölge, kategori, ürün sırasıyla; yalnızca sonuncusu fiile göre ek alır."""
    filters = sorted(sel.scope, key=lambda item: SCOPE_ORDER.index(item.field))
    words = []
    for i, item in enumerate(filters):
        case = SCOPE_CASES[verb][item.field] if i == len(filters) - 1 else 'loc'
        names = _joined(item.labels)
        if item.field == 'region':
            words.append(suffix(names, 'abl' if case == 'abl' else 'loc'))
        else:
            words.append(f'{names} {SCOPE_NOUNS[item.field][len(item.labels) > 1][case]}')
    return ' '.join(words)


def _scoped(head, sel, verb='loc'):
    scope = scope_words(sel, verb)
    return f'{head} {scope}' if scope else head


def _thing(sel):
    """Satılan şeyin adı: ürüne süzülmüş cevapta 'adet' ("Masa Lambası ürününden 8 adet"), yoksa 'ürün'."""
    return 'adet' if any(item.field == 'product' for item in sel.scope) else 'ürün'


def _first_line(head, sel, unit, *, day=False):
    """'… 4 sipariş aldınız: 9 ürün, 1.530 TL.' · '… 188 ürün sattınız: 84.570 TL.' Nokta çağırana kalır.
    Süzgeç dönemden sonra: "Kasım'da Ankara'da 30 ürün sattınız: 12.600 TL"."""
    main = sel.answer[0]
    head, thing = _scoped(head, sel, 'orders' if main.metric == 'orders' else 'sell'), _thing(sel)
    sales, orders = _figure(sel, 'sales'), _figure(sel, 'orders')
    units = sum(row.units for row in sel.table.rows) if sel.table else None
    money = _amount('sales', sales, unit) if sales is not None else None
    if main.metric == 'orders':
        rest = ', '.join(part for part in (units is not None and f'{_count(units)} {thing}', money) if part)
        return f'{head} {_count(orders)} sipariş aldınız' + (f': {rest}' if rest else '')
    if main.metric == 'units':
        return f'{head} {_count(main.value)} {thing} sattınız' + (f': {money}' if money else '')
    if units is not None:
        where = f'{_count(orders)} siparişte ' if day and orders is not None else ''
        return f'{head} {where}{_count(units)} {thing} sattınız: {money}'
    return f'{head} {money} sattınız'


STANDING = {'best': 'dosyanızdaki en iyi ay', 'worst': 'dosyanızdaki en zayıf ay'}
CHANGE_UNIT = {'orders': 'sipariş', 'units': 'ürün'}


def _change_amount(metric, value, unit, thing='ürün'):
    if metric == 'units':
        return f'{_count(value)} {thing}'
    return f'{_count(value)} {CHANGE_UNIT[metric]}' if metric in CHANGE_UNIT else _amount(metric, value, unit)


MOVED = {'avg_order_value': 'ortalama sipariş tutarı', 'sales': 'satışı', 'units': 'satış adedi', 'orders': 'sipariş sayısı', 'profit': 'kârı',
         'margin': 'kâr marjı', 'return_rate': 'iade oranı'}


def _mover(metric, up, noun):
    """Neyin arttığını söyleyen ad öbeği: 'satışı en çok artan ürün', 'sipariş sayısı en çok azalan şehir'."""
    fall = 'azalan' if metric == 'orders' else 'düşen'
    return f'{MOVED.get(metric, "satışı")} en çok {"artan" if up else fall} {noun}'


def _cap(text):
    """İlk harf büyük, Türkçe: 'iade' → 'İade', 'ırmak' → 'Irmak'."""
    first = {'i': 'İ', 'ı': 'I'}.get(text[:1], text[:1].upper())
    return first + text[1:]


def _two_periods(sel, today, amount):
    """Değişen ürünün iki dönemdeki rakamı: "Ekim'de 3.900 TL, Kasım'da 19.500 TL". Tek rakam artış mı toplam mı belli
    olmuyordu (27 Aralık)."""
    comp, note = sel.comparison, sel.note
    if note.before is None or note.after is None:
        return amount(abs(note.value))
    return ', '.join(f'{suffix(period_name(span, today), "loc")} {amount(value)}'
                     for span, value in ((comp.before_period, note.before), (comp.after_period, note.after)))


def _period_change_line(sel, today, unit):
    """'Ekim'den 18.680 TL fazla; satışı en çok artan ürün Nevresim Takımı: Ekim'de 3.900 TL, Kasım'da 19.500 TL.' · 'Ekim'le hemen hemen aynı.'"""
    comp = sel.comparison
    if comp is None or comp.type != 'change':
        return None
    before = period_name(comp.before_period, today)
    if not significant(comp.metric, comp.before, comp.after):
        return f'{suffix(before, "ins")} hemen hemen aynı.'
    up = comp.after > comp.before
    line = f'{suffix(before, "abl")} {_change_amount(comp.metric, abs(comp.after - comp.before), unit, _thing(sel))} '
    line += 'fazla' if up else 'az'
    if sel.note is not None and sel.note.type == 'change_cause':
        line += (f'; {_mover(comp.metric, up, "ürün")} {sel.note.label}: '
                 + _two_periods(sel, today, lambda value: _amount(comp.metric, value, unit)))
    return line + '.'


def _period_lines(sel, today, unit):
    first = _first_line(_when(sel.period, today), sel, unit)
    first += f'; {STANDING[sel.standing]}.' if sel.standing else '.'
    note = sel.note if sel.note is not None and sel.note.type != 'change_cause' else None
    lines = [first] + [line for line in (_period_change_line(sel, today, unit), _returns_line(sel, unit),
                                         note and note_line(note, sel, today, unit)) if line]
    return lines + (table_lines(sel.table, unit, sel.returned) if sel.table else [])


# --- kıyas (17 Aralık kalıbı) -----------------------------------------------------------------------------------

def is_new_comparison(sel):
    return sel.state == 'ok' and sel.kind == 'comparison' and sel.answer[0].metric in DAY_METRICS


def _relative(span, today):
    """'bu ay' (ayın başından), 'geçen ay' (bir önceki tam ay); başka dönemlerde None."""
    start = date.fromisoformat(span.start)
    if start.day != 1:
        return None
    if (start.year, start.month) == (today.year, today.month) and span.end[:7] == span.start[:7]:
        return 'bu ay'
    last = today.replace(day=1) - timedelta(days=1)
    if (start.year, start.month) == (last.year, last.month) and span.end == last.isoformat():
        return 'geçen ay'
    return None


def _named(span, today, case):
    """Dönem adı ekiyle: 'Kasım'da', 'Ekim'den', 'Ekim'le'; göreli dönemde 'bu ay', 'geçen aydan', 'geçen ayla'."""
    word = _relative(span, today)
    if word is None:
        return suffix(period_name(span, today), case)
    return word + {'loc': '', 'abl': 'dan', 'ins': 'la', 'dat': 'a', 'gen': 'ın'}[case]


def _did_count(metric, value, unit, more, thing='ürün'):
    """'5.790 TL az sattınız', '7 sipariş az aldınız', '12 ürün fazla sattınız'."""
    word = 'fazla' if more else 'az'
    if metric == 'orders':
        return f'{_count(value)} sipariş {word} aldınız'
    return f'{_change_amount(metric, value, unit, thing)} {word} sattınız'


def _side_line(head, comp, total, side, unit, thing='ürün', back=None):
    """'1–8 Aralık'ta 48 ürün sattınız: 16.930 TL; iadelerden sonra 16.690 TL kaldı.' · geçmiş dönem: '…
    satmıştınız', '… almıştınız'. Sipariş sorusunda kalan ayrı satırda (satırda en fazla 3 rakam)."""
    past = side == 'before'
    value = comp.before if past else comp.after
    sell, take = ('satmıştınız', 'almıştınız') if past else ('sattınız', 'aldınız')
    if total is None:
        if comp.metric == 'orders':
            return f'{head} {_count(value)} sipariş {take}.'
        left = _left(value, back, unit, 'kalmıştı' if past else 'kaldı') if comp.metric == 'sales' else ''
        return f'{head} {_change_amount(comp.metric, value, unit, thing)} {sell}{left}.'
    units, amount = getattr(total, f'{side}_units'), getattr(total, f'{side}_sales')
    sales = _amount('sales', amount, unit)
    if comp.metric == 'orders':
        return f'{head} {_count(value)} sipariş {take}: {_count(units)} {thing}, {sales}.'
    return f'{head} {_count(units)} {thing} {sell}: {sales}{_left(amount, back, unit, "kalmıştı" if past else "kaldı")}.'


def _comparison_lines(sel, today, unit):
    comp, table = sel.comparison, sel.table
    asked = comp.asked_period or comp.before_period
    # "bu ay / geçen ay" yalnızca iki taraf da göreliyse; yoksa ay adları ("Kasım'da Ekim'den")
    relative = _relative(comp.after_period, today) and _relative(asked, today)
    named = lambda span, case: _named(span, today, case) if relative else suffix(period_name(span, today), case)  # noqa: E731
    after_loc = named(comp.after_period, 'loc')
    lead = _scoped(after_loc[:1].upper() + after_loc[1:], sel)  # "Bu ay İzmir'de geçen aydan …"
    thing = _thing(sel)
    days = _days(comp.after_period)
    within = ('' if comp.asked_period is None else 'ilk günde ' if days == 1 else f'ilk {days} günde ')
    if not significant(comp.metric, comp.before, comp.after):
        verb = 'sipariş aldınız' if comp.metric == 'orders' else 'sattınız'
        first = f'{lead} {named(asked, "ins")} {within}hemen hemen aynı {verb}.'
    else:
        more = comp.after > comp.before
        place = 'öndesiniz' if more else 'geridesiniz'
        first = (f'{lead} {named(asked, "abl")} {place}: '
                 f'{within}{_did_count(comp.metric, abs(comp.after - comp.before), unit, more, thing)}.')
    total = table.total if table is not None else None
    lines = [first,
             _side_line(suffix(period_name(comp.after_period, today), 'loc'), comp, total, 'after', unit, thing,
                        sel.returned),
             _side_line(suffix(period_name(comp.before_period, today), 'loc'), comp, total, 'before', unit, thing,
                        sel.before_returned)]
    if comp.metric == 'orders' and total is not None and (sel.returned or sel.before_returned):
        left = lambda sales, back: _amount('sales', sales - (back.sales if back else 0), unit)  # noqa: E731
        lines.append(f'İadelerden sonra {suffix(period_name(comp.after_period, today), "loc")} '
                     f'{left(total.after_sales, sel.returned)}, {suffix(period_name(comp.before_period, today), "loc")} '
                     f'{left(total.before_sales, sel.before_returned)} kaldı.')
    if sel.note is not None and sel.note.type == 'change_cause':
        row = next((r for r in table.rows if r.label == sel.note.label), None) if table else None
        more = sel.note.value > 0
        line = f'{_cap(_mover(comp.metric, more, "ürün"))} {sel.note.label}: '
        if row is not None:
            line += f'{_count(row.before_units)} yerine {_count(row.after_units)} tane sattınız, '
        lines.append(line + f'{_amount(comp.metric, abs(sel.note.value), unit)} {"fazla" if more else "az"}.')
    elif sel.note is not None:
        lines.append(note_line(sel.note, sel, today, unit))
    return lines + (change_table_lines(table, unit) if table else [])


def is_changes(sel):
    return sel.state == 'ok' and sel.kind == 'comparison' and sel.direction is not None


# Grup adı ekleriyle: 2. çoğul iyelik + ilgi ('ürününüzün'), ilgi ('ürünün'), bulunma ('üründe').
GROUP_FORMS = {'product': ('ürün', 'ürününüzün', 'ürünün', 'üründe'),
               'category': ('kategori', 'kategorinizin', 'kategorinin', 'kategoride'),
               'region': ('şehir', 'şehrinizin', 'şehrin', 'şehirde')}


def _top_line(sel, row, up, unit, today):
    """En çok artan / düşen grup: 'Satışı en çok düşen ürün Avize: 7 yerine 3 tane sattınız, 8.800 TL az.' ·
    sipariş: 'Sipariş sayısı en çok azalan şehir Bursa: geçen ayın aynı günlerinde 8 sipariş, bu ay 2 sipariş.'"""
    comp, metric = sel.comparison, sel.answer[0].metric
    head = _cap(_mover(metric, up, GROUP_FORMS[sel.group][0]))
    if metric == 'orders':
        asked = comp.asked_period or comp.before_period
        relative = _relative(comp.after_period, today) and _relative(asked, today)
        named = lambda span, case: _named(span, today, case) if relative else suffix(period_name(span, today), case)  # noqa: E731
        before = (f'{named(asked, "gen")} aynı günlerinde' if comp.asked_period is not None
                  else named(comp.before_period, 'loc'))
        return (f'{head} {row.label}: {before} {_count(row.before_orders)} '
                f'sipariş, {named(comp.after_period, "loc")} {_count(row.after_orders)} sipariş.')
    line = (f'{head} {row.label}: {_count(row.before_units)} yerine '
            f'{_count(row.after_units)} tane sattınız')
    if metric == 'sales':
        line += f', {_amount("sales", abs(row.after_sales - row.before_sales), unit)} {"fazla" if up else "az"}'
    return line + '.'


def _extreme(table, metric, up):
    rows = [r for r in table.rows if (getattr(r, f'after_{metric}') - getattr(r, f'before_{metric}')) * (1 if up else -1) > 0]
    pick = max if up else min
    return pick(rows, key=lambda r: getattr(r, f'after_{metric}') - getattr(r, f'before_{metric}')) if rows else None


def _sold_and_left(head, sales, back, unit):
    """['Kasım'da 84.570 TL sattınız; iadelerden sonra 80.070 TL kaldı.'] — iade yoksa boş liste."""
    return [f'{head} {_amount("sales", sales, unit)} sattınız{_left(sales, back, unit)}.'] if back is not None else []


def _changes_lines(sel, today, unit):
    """Gruplu kıyas. Tek yön: 'Kasım'da 4 ürününüzün satışı Ekim'e göre düştü.' · en çok düşen · toplamın yönü.
    İki yön: 'Kasım'da Ekim'den 18.680 TL fazla sattınız: 6 ürünün satışı arttı, 4 ürünün satışı düştü.' · en çok
    artan · en çok düşen. Sipariş: toplam iki dönem · 'Sipariş sayısı 3 şehirde azaldı, 2 şehirde arttı.' · en çok
    azalan · en çok artan. Altında önce → sonra tablosu."""
    comp, table, metric = sel.comparison, sel.table, sel.answer[0].metric
    word, mine, of, at = GROUP_FORMS[sel.group]
    asked = comp.asked_period or comp.before_period
    relative = _relative(comp.after_period, today) and _relative(asked, today)
    named = lambda span, case: _named(span, today, case) if relative else suffix(period_name(span, today), case)  # noqa: E731
    after_loc = named(comp.after_period, 'loc')
    lead = after_loc[:1].upper() + after_loc[1:]
    days = _days(comp.after_period)
    within = '' if comp.asked_period is None else 'ilk günde ' if days == 1 else f'ilk {days} günde '
    rows = change_table_lines(table, unit, metric) if table else []
    if metric == 'sales':
        head = _scoped(suffix(period_name(comp.after_period, today), 'loc'), sel)
        rows = _sold_and_left(head, comp.after, sel.returned, unit) + rows
    if sel.others is not None:  # iki yön birden
        up = sel.direction == 'rise'
        first_up, first_count, second_count = up, sel.movers, sel.others
        if metric == 'orders':
            before = (f'{named(asked, "gen")} aynı günlerinde' if comp.asked_period is not None
                      else named(asked, 'loc'))
            lines = [f'{lead} {within}{_count(comp.after)} sipariş aldınız; {before} {_count(comp.before)} sipariş '
                     'almıştınız.']
            moves = [f'{_count(n)} {at} {"arttı" if u else "azaldı"}'
                     for n, u in ((first_count, first_up), (second_count, not first_up)) if n]
            lines.append(f'Sipariş sayısı {", ".join(moves)}.' if moves else f'Sipariş sayısı hiçbir {at} değişmedi.')
        else:
            thing = 'satış adedi' if metric == 'units' else 'satışı'
            if not significant(metric, comp.before, comp.after):
                head = f'{lead} {named(asked, "ins")} {within}hemen hemen aynı sattınız'
            else:
                head = (f'{lead} {named(asked, "abl")} {within}'
                        f'{_did_count(metric, abs(comp.after - comp.before), unit, comp.after > comp.before)}')
            moves = [f'{_count(n)} {of} {thing} {"arttı" if u else "düştü"}'
                     for n, u in ((first_count, first_up), (second_count, not first_up)) if n]
            lines = [head + (f': {", ".join(moves)}.' if moves else '.')]
        for u in (first_up, not first_up):
            row = _extreme(table, metric, u) if table else None
            if row is not None:
                lines.append(_top_line(sel, row, u, unit, today))
        return lines + rows
    drop = sel.direction == 'drop'
    thing = {'units': 'satış adedi', 'orders': 'sipariş sayısı'}.get(metric, 'satışı')
    word_dir = 'düştü' if drop else 'arttı'
    if sel.movers == 0:
        lines = [f'{lead} {within}{thing} {named(asked, "dat")} göre {"düşen" if drop else "artan"} {word}ünüz yok.'
                 if sel.group == 'product' else
                 f'{lead} {within}{thing} {named(asked, "dat")} göre {"düşen" if drop else "artan"} {word} yok.']
    else:
        stopped = _stopped(sel, after_loc if not within and not relative else 'bu dönemde') if drop else ''
        # Ay adı ikinci yarıda geçiyorsa başta bir daha yazılmaz: "18 ürününüzün satışı Ekim'e göre düştü; 17'si Kasım'da …"
        start = '' if stopped and not within and not relative else f'{lead} {within}'
        lines = [f'{start}{_count(sel.movers)} {mine} {thing} {named(asked, "dat")} göre {word_dir}{stopped}.']
        lines.append(_top_line(sel, table.rows[0], not drop, unit, today))
    total = {'units': 'toplam satış adediniz', 'orders': 'toplam sipariş sayınız'}.get(metric, 'toplam satışınız')
    if not significant(metric, comp.before, comp.after):
        lines.append(f'{total[:1].upper() + total[1:]} {named(asked, "ins")} hemen hemen aynı.')
    else:
        more = comp.after > comp.before
        amount = _change_amount(metric, abs(comp.after - comp.before), unit)
        if more == drop:  # liste bir yöne, toplam öbür yöne
            line = f'Yine de {total} {named(asked, "abl")} {amount} {"fazla" if more else "az"}'
            if sel.note is not None and sel.note.type == 'change_cause':
                size = _two_periods(sel, today, lambda value: (
                    f'{_count(value)} tane' if metric == 'units' else f'{_count(value)} sipariş' if metric == 'orders'
                    else _amount('sales', value, unit)))
                line += f'; {_mover(metric, more, word)} {sel.note.label}: {size}'
            lines.append(line + '.')
        else:
            lines.append(f'{total[:1].upper() + total[1:]} da {named(asked, "abl")} {amount} '
                         f'{"fazla" if more else "az"}.')
    return lines + rows


def _stopped(sel, when):
    """Düşen ürünlerin kaçı bu dönemde hiç satılmadı: "; 17'si Kasım'da hiç satılmadı". Şehir süzgecinde yazılmaz:
    ürün başka şehirde satılmış olabilir."""
    if sel.group != 'product' or any(item.field == 'region' for item in sel.scope or []):
        return ''
    count = sum(row.after_units == 0 for row in [*sel.table.rows, *sel.table.others])
    if not count:
        return ''
    if count == sel.movers:
        return f'; {when} {"hiç" if count == 1 else "hiçbiri"} satılmadı'
    return f'; {possessive(count)} {when} hiç satılmadı'


def change_table_lines(table, unit, metric='sales'):
    """'Çaydanlık · 12 adet, 7.200 TL → 5 adet, 3.000 TL · −4.200 TL' · sipariş: 'Bursa · 8 → 2 sipariş · −6'."""
    def side(units, sales):
        return f'{_count(units)} adet, {_amount("sales", sales, unit)}'
    if table.rows[0].before_orders is not None:
        return [f'{row.label} · {_count(row.before_orders)} → {_count(row.after_orders)} sipariş · '
                f'{row.after_orders - row.before_orders:+d}'.replace('-', '−') for row in table.rows]
    def diff(row):  # fark sorulan ölçüde: adet sorusunda adet
        if metric == 'units':
            return f'{row.after_units - row.before_units:+d} adet'.replace('-', '−')
        return signed('sales', row.after_sales - row.before_sales, unit).replace('-', '−')
    return [f'{row.label} · {side(row.before_units, row.before_sales)} → {side(row.after_units, row.after_sales)}'
            f' · {diff(row)}' for row in table.rows]


def _days(span):
    return (date.fromisoformat(span.end) - date.fromisoformat(span.start)).days + 1


def _whole_month(span):
    start = date.fromisoformat(span.start)
    return start.day == 1 and (date.fromisoformat(span.end) + timedelta(days=1)) == (start.replace(day=28)
                                                                                   + timedelta(days=4)).replace(day=1)


def _unequal_days(comp):
    """İki dönemin gün sayısı farklı ve ikisi de tam takvim ayı değil (31 günlük Ekim ile 30 günlük Eylül adil)."""
    return _days(comp.after_period) != _days(comp.before_period) and not (
        _whole_month(comp.after_period) and _whole_month(comp.before_period))


# --- sıralama (17 Aralık kalıbı) --------------------------------------------------------------------------------

GROUP_WORD = {'product': 'ürün', 'category': 'kategori', 'region': 'şehir'}
LEAD_VERB = {('sales', 'desc'): 'en çok para getiren', ('sales', 'asc'): 'en az para getiren',
             ('units', 'desc'): 'en çok satan', ('units', 'asc'): 'en az satan',
             ('orders', 'desc'): 'en çok sipariş gelen', ('orders', 'asc'): 'en az sipariş gelen'}


def is_profit_ranking(sel):
    return sel.state == 'ok' and sel.kind == 'ranking' and sel.table is not None and sel.table.type == 'profits'


def _profit_ranking_lines(sel, request, today, unit):
    """'Kasım'da 2 ürün zarar ettirdi: toplam 1.020 TL.' · 'En çok zarar ettiren Çaydanlık: 19 tanede 720 TL.'
    Sıralama ("en çok kâr getiren 3 ürün"): 'Kasım'da en çok kâr getiren ürün Masa Lambası oldu: 2.520 TL.'"""
    rows = [row for row in sel.table.rows if row.products == 1]
    top, when = rows[0], _scoped(_when(sel.period, today), sel)
    loss = top.profit < 0
    group = GROUP_WORD.get(request.get('group_by'), 'ürün')
    piece = 'tanede' if group == 'ürün' else 'üründe'  # "Çaydanlık: 19 tanede" · "Ankara: 40 üründe"
    only = request.get('only')
    if only and (only == 'negative') != loss:  # istenen tarafta grup yok: "zarar eden kategori yok"
        if only == 'negative':
            lines = [f'{when} zarar eden {group} yok; hepsi kâr getirdi.',
                     f'En az kâr getiren {top.label}: {_count(top.units)} {piece} '
                     f'{_amount("profit", top.profit, unit)}.']
        else:
            lines = [f'{when} kâr getiren {group} yok; hepsi zarar ettirdi.',
                     f'En az zarar ettiren {top.label}: {_count(top.units)} {piece} '
                     f'{_amount("profit", abs(top.profit), unit)}.']
    elif only:
        total = sum(f.value for f in sel.answer)
        verb = 'zarar ettirdi' if loss else 'kâr getirdi'
        lines = [f'{when} {_count(len(sel.answer))} {group} {verb}: toplam {_amount("profit", abs(total), unit)}.']
        if len(sel.answer) > 1:
            lines.append(f'En çok {"zarar ettiren" if loss else "kâr getiren"} {top.label}: '
                         f'{_count(top.units)} {piece} {_amount("profit", abs(top.profit), unit)}.')
    else:
        verb = RANK_VERB.get(('profit', request.get('order', 'desc')), 'en çok kâr getiren')
        lines = [f'{when} {verb} {group} {top.label} oldu: {_count(top.units)} {piece} '
                 f'{_amount("profit", abs(top.profit), unit)} {"zarar" if loss else "kâr"}.']
    if sel.note is not None and sel.note.type != 'loss':
        lines.append(note_line(sel.note, sel, today, unit))
    return lines + profit_table_lines(sel.table, unit)


def is_new_ranking(sel):
    return sel.state == 'ok' and sel.kind == 'ranking' and sel.table is not None and sel.table.type == 'ranking'


def rank_table_lines(table, unit):
    """'1. Nevresim Takımı · 15 adet · 19.500 TL'; iade varsa adette."""
    def units(row):
        return f'{_count(row.units)} adet' + (f", {possessive(row.returned_units)} iade" if row.returned_units else '')
    return [f'{i}. {row.label} · ' + (f'{_count(row.orders)} sipariş · ' if row.orders is not None else '')
            + f'{units(row)} · {_amount("sales", row.sales, unit)}{_row_left(row, unit)}'
            for i, row in enumerate(table.rows, 1)]


def _row_left(row, unit):
    """Tablo satırının sonu: ' · kalan 12.600 TL'; iade yoksa boş."""
    return f' · kalan {_amount("sales", row.sales - row.returned_sales, unit)}' if row.returned_units else ''


def _ranking_lines(sel, request, today, unit):
    """'Kasım'da en çok para getiren ürün Nevresim Takımı oldu: 15 tane, 19.500 TL.' · öbür ölçüde ilk olan."""
    metric, order = sel.answer[0].metric, request.get('order', 'desc')
    group = GROUP_WORD.get(request.get('group_by'), 'ürün')
    top = sel.table.rows[0]
    piece = 'tane' if group == 'ürün' else 'ürün'  # "Nevresim Takımı: 15 tane" · "Bursa: 46 ürün"
    head = _scoped(_when(sel.period, today), sel)  # "Kasım'da İstanbul'da en çok …" (süzgeçli, 18 Aralık)
    orders = f'{_count(top.orders)} sipariş, ' if metric == 'orders' and top.orders is not None else ''
    lines = [f'{head} {LEAD_VERB[(metric, order)]} {group} {top.label} oldu: '
             f'{orders}{_count(top.units)} {piece}, {_amount("sales", top.sales, unit)}.']
    if top.returned_units:
        lines.append(f'{"Bunların" if piece == "tane" else "Bu ürünlerin"} {possessive(top.returned_units)} iade edildi; '
                     f'iadeler düşülünce satışı {_amount("sales", top.sales - top.returned_sales, unit)}.')
    leader = sel.other_leader
    if leader is not None:
        shown = {row.label for row in sel.table.rows}
        if leader.metric == 'units':
            line = f'Adette ise {leader.label} önde: {_count(leader.value)} {piece}'
            where = 'tutarda'
        else:
            line = f'Tutarda ise {leader.label} önde: {_amount("sales", leader.value, unit)}'
            where = 'adette'
        if leader.label not in shown:
            line += f'; {where} ilk {suffix(str(len(sel.table.rows)), "loc")} değil'
        lines.append(line + '.')
    if sel.note is not None:
        lines.append(note_line(sel.note, sel, today, unit))
    return lines + rank_table_lines(sel.table, unit)


# --- trend (17 Aralık kalıbı) ----------------------------------------------------------------------------------

TREND_NOUN = {'sales': 'Satışınız', 'orders': 'Sipariş sayınız', 'units': 'Sattığınız ürün adedi'}


def is_new_trend(sel):
    return sel.state == 'ok' and sel.kind == 'trend' and sel.table is not None and sel.table.type == 'months'


def month_table_lines(table, unit):
    """'Haziran · 177 adet · 70.790 TL'; kaydı olmayan ay 'Ağustos · kayıt yok'."""
    def line(row):
        month = MONTH_NAMES[int(row.label[5:]) - 1]
        if row.sales is None:
            return f'{month} · kayıt yok'
        orders = f'{_count(row.orders)} sipariş · ' if row.orders is not None else ''
        back = f", {possessive(row.returned_units)} iade" if row.returned_units else ''
        return (f'{month} · {orders}{_count(row.units)} adet{back} · {_amount("sales", row.sales, unit)}'
                f'{_row_left(row, unit)}')
    return [line(row) for row in table.rows]


def _way(metric, before, after):
    """1 arttı, -1 azaldı, 0 hemen hemen aynı."""
    return 0 if not significant(metric, before, after) else 1 if after > before else -1


def _returns_turn_it(sel, before, last, today, unit):
    """İadeler son ayın yönünü değiştiriyorsa iki farkı birlikte söyleyen satır; değiştirmiyorsa None:
    'Kasım'da Ekim'den 3.000 TL fazla sattınız, ama iadeler düşülünce 2.000 TL geridesiniz.'"""
    metric, rows = last.metric, {row.label: row for row in sel.table.rows}
    if metric not in ('sales', 'units'):
        return None  # sipariş sayısının iade karşılığı yok
    left = [getattr(rows[f.label], metric) - getattr(rows[f.label], f'returned_{metric}') for f in (before, last)]
    sold, kept = _way(metric, before.value, last.value), _way(metric, *left)
    if sold == kept:
        return None
    when, than = suffix(month_name(last.label, today), 'loc'), month_name(before.label, today)
    first = (f'{suffix(than, "abl")} {_did_count(metric, abs(last.value - before.value), unit, sold > 0)}' if sold
             else f'{suffix(than, "ins")} hemen hemen aynı sattınız')
    second = (f'{_change_amount(metric, abs(left[1] - left[0]), unit)} {"öndesiniz" if kept > 0 else "geridesiniz"}'
              if kept else 'iki ay hemen hemen aynı')
    return f'{when} {first}, ama iadeler düşülünce {second}.'


def _trend_lines(sel, today, unit):
    """Yön ve en iyi/en zayıf ay; son ayın hareketi; eksik ay ve bitmemiş ay."""
    known = [f for f in sel.answer if f.value is not None]
    metric, first, last = known[0].metric, known[0], known[-1]
    name = lambda f, case: suffix(month_name(f.label, today), case)  # noqa: E731
    way = ('yatay gidiyor' if not significant(metric, first.value, last.value)
           else 'genel olarak yukarı gidiyor' if last.value > first.value else 'genel olarak aşağı gidiyor')
    comp = sel.comparison
    # "dosyanızdaki" yalnızca seri dosyanın bütün tam aylarını kapsıyorsa; en az 3 kayıtlı ay yoksa sıra yazılmaz
    whole = sel.period.start[:7] == sel.file.start[:7] and sel.file.end[:7] in (sel.period.end[:7],
                                                                                 sel.unfinished_month)
    where, month = ('dosyanızdaki', 'ay') if whole else ('bu dönemin', 'ayı')
    rank = None
    if len(known) >= 3:
        if comp.highest == last.label:
            rank = f'{month_name(last.label, today)} {where} en iyi {month} oldu'
        elif comp.lowest == last.label:
            rank = f'{month_name(last.label, today)} {where} en zayıf {month} oldu'
        else:
            rank = f'en iyi ay {month_name(comp.highest, today)} oldu'
    noun = TREND_NOUN[metric]
    if sel.scope:  # "Çaydanlık ürününde satışınız …" (18 Aralık)
        noun = f'{_cap(scope_words(sel))} {noun[0].lower()}{noun[1:]}'
    lines = [f'{noun} {way}' + (f'; {rank}.' if rank else '.')]
    if len(known) > 1:
        before = known[-2]
        diff = abs(last.value - before.value)
        earlier = known[-3] if len(known) > 2 else None
        turned = _returns_turn_it(sel, before, last, today, unit)
        if turned is not None:
            lines.append(turned)
        elif not significant(metric, before.value, last.value):
            lines.append(f'{name(last, "loc")} {name(before, "ins")} hemen hemen aynı '
                         f'{"sipariş aldınız" if metric == "orders" else "sattınız"}.')
        elif last.value > before.value and earlier is not None and before.value < earlier.value:
            lines.append(f'{name(before, "loc")} bir düşüş vardı, {name(last, "loc")} '
                         f'{_change_amount(metric, diff, unit)} artışla toparlandınız.')
        else:
            lines.append(f'{name(last, "loc")} {name(before, "abl")} '
                         f'{_did_count(metric, diff, unit, last.value > before.value)}.')
    row = next(r for r in sel.table.rows if r.label == last.label)
    if metric == 'sales' and row.returned_units:
        lines.append(f'{name(last, "loc")} {_amount("sales", row.sales, unit)} sattınız; iadelerden sonra '
                     f'{_amount("sales", row.sales - row.returned_sales, unit)} kaldı.')
    tail = []
    missing = sel.note.months if sel.note is not None and sel.note.type == 'missing_months' else []
    if missing:
        tail.append(f'{months_text(missing, today)} için dosyada kayıt yok')
    if sel.unfinished_month is not None:
        tail.append(f'{month_name(sel.unfinished_month, today)} henüz bitmediği için listede yok')
    elif missing:
        tail.append('o ay satış yaptıysanız verisini yükleyin' if len(missing) == 1
                    else 'o aylarda satış yaptıysanız verisini yükleyin')
    if tail:
        lines.append('; '.join(tail) + '.')
    return lines + month_table_lines(sel.table, unit)


# --- aylık kırılım (17 Aralık kalıbı) ---------------------------------------------------------------------------

# Grup adı: yalın, 2. çoğul iyelik
GROUP_PLURAL = {'product': 'ürünler', 'category': 'kategoriler', 'region': 'şehirler'}
BREAKDOWN_NOUN = {'product': ('ürün', 'ürününüz'), 'category': ('kategori', 'kategoriniz'), 'region': ('şehir', 'şehriniz')}


def is_breakdown(sel):
    return sel.state == 'ok' and sel.kind == 'breakdown'


def _breakdown_value(metric, value, unit):
    if metric == 'margin':
        return _percent(value).replace('-', '−')
    if metric == 'units':
        return f'{_count(value)} adet'
    if metric == 'orders':
        return f'{_count(value)} sipariş'
    return _amount(metric, value, unit)


def breakdown_table_lines(table, today, unit):
    """'Avize · Haziran 11.000 · Temmuz 17.600 · Ağustos kayıt yok · … · Kasım 6.600 TL'."""
    tail = {'units': ' adet', 'orders': ' sipariş', 'margin': ''}.get(table.metric, f' {unit}')
    def cell(month, value):
        if value is None:
            return f'{month_name(month, today)} kayıt yok'
        shown = _breakdown_value('margin', value, unit) if table.metric == 'margin' else _count(value)
        return f'{month_name(month, today)} {shown}'
    return [f'{row.label} · ' + ' · '.join(cell(m, v) for m, v in zip(table.months, row.values)) + tail
            for row in table.rows]


def _breakdown_lines(sel, today, unit):
    """Son tam ayın ilki · ilk ve son kayıtlı ay arasında en çok artan · en çok düşen · eksik ve bitmemiş ay."""
    table, metric = sel.table, sel.table.metric
    word, mine = BREAKDOWN_NOUN[table.group]
    known = [m for i, m in enumerate(table.months) if any(row.values[i] is not None for row in table.rows)]
    first, last = known[0], known[-1]
    name = lambda month, case: suffix(month_name(month, today), case)  # noqa: E731
    lead, leader = name(last, 'loc'), sel.answer[0]
    if metric == 'orders':
        top = f'en çok sipariş gelen {word}'
    elif metric == 'profit':
        top = f'en çok kâr eden {mine}'
    elif metric == 'margin':
        top = f'kâr marjı en yüksek {mine}'
    else:
        top = f'en çok satan {mine}'
    amount = _breakdown_value(metric, leader.value, unit)
    if len(sel.answer) > 1:  # satışta adet de: '15 adet, 19.500 TL'
        amount = f'{_count(sel.answer[1].value)} adet, {amount}{_left(leader.value, sel.returned, unit)}'
    if table.picked:
        head = f'Bu {GROUP_PLURAL[table.group]} içinde {lead} {top.replace(mine, word)} {leader.label}: {amount}.'
    else:
        head = f'{_scoped(lead[:1].upper() + lead[1:], sel)} {top} {leader.label}: {amount}.'
    if metric in ('sales', 'units', 'orders') and not leader.value:  # seçilen ürünlerin hiçbiri o ay satılmamış
        plural = GROUP_PLURAL[table.group]
        head = f'Bu {plural}{"ın" if plural.endswith("lar") else "in"} {lead} hiç satışı yok.'
    lines = [head]
    verb = {'sales': ' sattınız', 'units': ' sattınız', 'profit': ' kâr ettiniz'}.get(metric, '')
    span = f'{name(first, "abl")} {name(last, "dat")} '
    for move, up in ((table.rise, True), (table.fall, False)):
        if move is None:
            continue
        lines.append(f'{span if up or table.rise is None else ""}{_mover(metric, up, word)} {move.label}: '
                     f'{name(first, "loc")} {_breakdown_value(metric, move.before, unit)}, '
                     f'{name(last, "loc")} {_breakdown_value(metric, move.after, unit)}{verb}.')
        lines[-1] = _cap(lines[-1])
    tail = []
    note = sel.note if sel.note is not None and sel.note.type == 'missing_months' else None
    before = [m for m in note.outside_file if m < sel.file.start[:7]] if note else []
    if before and note.months:
        tail.append(f'Dosyanız {suffix(day_words(sel.file.start), "loc")} başlıyor ve '
                    f'{months_text(note.months, today)} için kayıt yok')
    elif before:
        tail.append(f'Dosyanız {suffix(day_words(sel.file.start), "loc")} başlıyor')
    elif note and note.months:
        tail.append(f'{months_text(note.months, today)} için dosyada kayıt yok')
    elif len(known) < len(table.months):  # süzgeçte kaydı olmayan ay
        gaps = [m for m in table.months if m not in known]
        tail.append(f'{months_text(gaps, today)} için {scope_words(sel)} kayıt yok')
    if sel.unfinished_month is not None:
        days = date.fromisoformat(sel.file.end).day
        tail.append(f'{month_name(sel.unfinished_month, today)} henüz {days} günlük, listede yok')
    if tail:
        lines.append('; '.join(tail) + '.')
    return lines + breakdown_table_lines(table, today, unit)


# --- kâr (17 Aralık kalıbı) ------------------------------------------------------------------------------------

# Kâr bugün dosyanın kâr sütunundan geliyor: neyin düşüldüğünü bilmiyoruz. 12 Aralık kararı: bu not cevapta değil,
# ayrıntıda (ve dosya yüklenirken bir kez). Maliyet girişi (Faz 4) gelince cevaba taslak #11b'deki satır girer:
# "Ürün maliyeti, iadeler ve Trendyol kesintileri düşüldü; kira, maaş gibi giderleriniz dahil değil."
PROFIT_SOURCE = 'Bu rakam dosyanızdaki kâr sütunundan; kira, maaş gibi giderler buna dahil olmayabilir.'


def is_new_profit(sel):
    return sel.state == 'ok' and sel.kind == 'total' and sel.table is not None and sel.table.type == 'profits'


def _profit_amount(value, unit):
    return f'{_amount("profit", abs(value), unit)} {"zarar" if value < 0 else "kâr"}'


def profit_table_lines(table, unit, with_sales=False):
    """'Çaydanlık · 18 adet · −720 TL'; sonunda kâr toplamı (metindeki rakam). with_sales: satır satışı da söyler
    ('Çaydanlık · 18 adet · 10.080 TL satış · −720 TL kâr')."""
    def money(value):
        return signed('profit', value, unit).replace('-', '−').lstrip('+')
    def sold(row):
        return f'{_amount("sales", row.sales, unit)} satış · ' if with_sales and row.sales is not None else ''
    tail = ' kâr' if with_sales else ''
    lines = [f'{f"{row.label} {row.products} ürün" if row.products > 1 else row.label} · {_count(row.units)} adet · '
             f'{sold(row)}{money(row.profit)}{tail}' for row in table.rows]
    if with_sales:
        return lines
    if len(table.rows) > 1:
        lines.append(f'Toplam · {_count(sum(r.units for r in table.rows))} adet · '
                     f'{money(sum(r.profit for r in table.rows))}')
    return lines


def _loss_line(sel, unit):
    """'İki ürün zarar ettiriyor: Çaydanlık her satışta 40 TL, Duvar Saati 25 TL.' Hepsi yazılır; dörtten çoksa en
    büyüğü."""
    losses = [n for n in [sel.note, *sel.hidden_notes] if n is not None and n.type == 'loss']
    if not losses:
        return None
    units = {row.label: row.units for row in sel.table.rows if row.products == 1}
    def each(note, first):
        kept = units.get(note.label)
        if kept and kept > 0:
            return f'{note.label} {"her satışta " if first else ""}{_amount("profit", round(abs(note.value) / kept), unit)}'
        return f'{note.label} toplam {_amount("profit", abs(note.value), unit)}'
    count = {1: 'Bir', 2: 'İki', 3: 'Üç'}.get(len(losses))
    if count is None:
        return f'{len(losses)} ürün zarar ettiriyor; en çok {each(losses[0], True)}.'
    return f'{count} ürün zarar ettiriyor: ' + ', '.join(each(n, i == 0) for i, n in enumerate(losses)) + '.'


def _profit_lines(sel, today, unit):
    value = sel.answer[0].value
    day = sel.period.start == sel.period.end
    head = _day_head(sel.period, today) if day else _when(sel.period, today)
    first = f'{_scoped(head, sel)} {_profit_amount(value, unit)} ettiniz'
    comp = sel.comparison
    if comp is not None and comp.type == 'change':
        first += (f'; {suffix(period_name(comp.before_period, today), "loc")} '
                  f'{_profit_amount(comp.before, unit)} etmiştiniz')
    lines = [first + '.']
    verdict = _verdict(sel, today, unit) if day else None
    lines += [line for line in (verdict, _loss_line(sel, unit)) if line]
    missing = sel.note if sel.note is not None and sel.note.type == 'missing_months' else None
    if missing is not None:
        lines.append(note_line(missing, sel, today, unit))
    return lines + profit_table_lines(sel.table, unit)


# --- para: hakediş ve kesintiler (17 Aralık kalıbı) -------------------------------------------------------------

MONEY_METRICS = ('payout', 'commission', 'shipping', 'discounts', 'tax', 'store_fees', 'deductions')
RECEIPT_LABELS = {'sales': 'Satış', 'returns': 'İadeler', 'commission': 'Komisyon', 'shipping': 'Kargo'}
OTHER_FEE_WORDS = {'tax': 'stopaj', 'discounts': 'kupon', 'service': 'hizmet bedeli', 'advertising': 'reklam',
                   'penalty': 'ceza', 'international': 'uluslararası hizmet', 'return_shipping': 'iade kargosu',
                   'other': 'diğer kalemler'}
NOT_PROFIT_LINE = 'Bu para kâr değil; ürünleri alırken ödediğiniz para henüz düşülmedi.'
COST_SENTENCE = {'shipping': 'kargo gideriniz', 'discounts': 'kupon ve indirimleriniz', 'tax': 'kesilen stopaj',
                 'store_fees': 'mağaza geneli kesintileriniz'}
TAX_LINE = 'Stopaj yıl sonunda vergiden düşülür; kârınızdan gider olarak düşülmez.'
BASIS_LINE = ('Para rakamları Trendyol ekstresinden, işlem tarihine göre; satış soruları sipariş tarihine göre sayıldığı '
              'için aynı ayın satış rakamı bundan farklı görünebilir.')
RATE_SAME_POINTS = 0.5  # puan; oran bundan az oynadıysa farkın satıştan gelip gelmediğine bakılır


MONEY_NOUN = {'payout': 'hesabınıza geçen', 'commission': 'kesilen komisyon', 'shipping': 'kargo gideriniz',
              'discounts': 'kupon ve indirimleriniz', 'tax': 'kesilen stopaj',
              'store_fees': 'mağaza geneli kesintileriniz', 'deductions': 'toplam kesintiniz'}
MONEY_RANK = {'commission': 'en çok komisyon kesilen', 'shipping': 'en çok kargo gideri olan',
              'discounts': 'en çok indirim yapılan'}


ESTIMATED_ITEM = {'commission': 'komisyonu', 'shipping': 'kargoyu', 'discounts': 'indirimi',
                  'payout': 'komisyonu ve kargoyu'}


def caution_lines(sel, unit):
    """Rakam kesin değilse söyleyen satırlar (22 Aralık): tahmini ürün payı, ekstrede tanınmayan satırlar."""
    lines = []
    if sel.estimated and not is_payout_ranking(sel):  # orada kısa cümlesi var, nedeni ayrıntıda
        why = (f'ekstre {ESTIMATED_ITEM.get(sel.answer[0].metric, "bu kesintiyi")} ürün ürün yazmıyor, satışlarınıza '
               f'göre paylaştırdık.')
        head = ('Bu tahmini bir hesap' if sel.estimated == 'answer' else
                'Ürünlere dağılımı tahmini' if sel.unknown_rows is not None else  # toplam da kesin olmayabilir
                'Toplam kesin, ürünlere dağılımı tahmini')
        lines.append(f'{head}: {why}')
    if sel.unknown_rows is not None:
        lines.append(f'Bu dönemde ekstrenizde tanımadığımız {_count(sel.unknown_rows.rows)} satır var, toplam '
                     f'{_lira(sel.unknown_rows.amount, unit)}; bu rakam kesin olmayabilir.')
    return lines


def is_money_series(sel):
    return sel.state == 'ok' and sel.kind in ('trend', 'ranking') and sel.answer[0].metric in MONEY_METRICS


PAYOUT_ESTIMATE = ('Ürün rakamları yaklaşık: ekstre komisyonu ve kargoyu ürün ürün yazmıyor, satışlarınıza göre '
                   'paylaştırdık.')
PAYOUT_MEANING = ("Bu, Trendyol'un kesintilerinden sonra size kalan para; ürünleri kaça aldığınız henüz "
                  'düşülmedi.')
PAYOUT_NEGATIVE = ('Eksi yazan üründe iade edilen para ve kesintiler bu dönemdeki satışından fazla. Satış önceki aylarda '
                   'olabilir; bu, üründen zarar ettiğiniz anlamına gelmez.')


def is_payout_ranking(sel):
    return sel.table is not None and sel.table.type == 'payout_products'


PAYOUT_TEXT_ROWS = 5  # metinde en çok bırakan ve en çok eksiye düşen kaçar ürün; ortası tek "Diğer" satırı


def _payout_row_lines(rows, unit, noun='ürün'):
    """'Lina Bot · 2.400,00 TL'; liste uzunsa iki ucu ve arada 'Diğer 8 ürün · 1.200,00 TL'. Tamamı tabloda."""
    line = lambda row: f'{row.label} · {_lira(row.value, unit)}'  # noqa: E731
    if len(rows) <= 2 * PAYOUT_TEXT_ROWS:
        return [line(row) for row in rows]
    first, middle, last = rows[:PAYOUT_TEXT_ROWS], rows[PAYOUT_TEXT_ROWS:-PAYOUT_TEXT_ROWS], rows[-PAYOUT_TEXT_ROWS:]
    return [*map(line, first), f'Diğer {len(middle)} {noun} · {_lira(sum(row.value for row in middle), unit)}',
            *map(line, last)]


def _payout_ranking_lines(sel, request, today, unit):
    """'Kasım'da Trendyol'dan 60.729,80 TL alacaksınız.' · '3 ürün eksiye düştü; en çok Mira: −1.250,40 TL.' (eksi
    yoksa en çok bırakan ürün) · 'Bu satışlardan 4'ü sonradan iade edildi; …' · kâr değil, neden · ürün satırları
    (sorulan kadar; hepsi yazıldıysa ürüne bağlanamayan kesintilerle toplamı tutar)."""
    when, rows, total = _when(sel.period, today), sel.table.rows, sel.table.total
    lines = [f"{when} Trendyol'dan {_lira(total, unit)} alacaksınız." if total >= 0 else
             f"{when} Trendyol'dan alacağınız yok: kesintiler ve iadeler satıştan {_lira(-total, unit)} fazla."]
    below, lowest = [row for row in rows if row.amount < 0], rows[-1]
    noun, yours = BREAKDOWN_NOUN[request.get('group_by', 'product')]
    if len(below) == 1:
        lines.append(f'1 {noun} eksiye düştü: {lowest.label}, {_lira(lowest.amount, unit)}.')
    elif below:
        lines.append(f'{len(below)} {noun} eksiye düştü; en çok {lowest.label}: {_lira(lowest.amount, unit)}.')
    else:
        end, row = ('az', lowest) if request.get('order') == 'asc' else ('çok', rows[0])
        lines.append(f'En {end} para bırakan {yours} {row.label}: {_lira(row.amount, unit)}.')
    later = sum(row.returned_later or 0 for row in rows)
    if later:
        lines.append(f'Bu satışlardan {possessive(later)} sonradan iade edildi; {_lira(sel.table.later_amount, unit)} '
                     'sonraki hesaplardan düşüldü.')
    lines.append((PAYOUT_MEANING if total >= 0 else 'Ürünleri kaça aldığınız henüz düşülmedi.')
                 + (f' {_cap(noun)} rakamları yaklaşıktır.' if sel.estimated else ''))
    gap = sel.table.unassigned
    whole = len(sel.answer) == len(rows) and abs(gap) >= 0.5
    return lines + _payout_row_lines(sel.answer, unit, noun) + (
        [f'{"Kategoriye" if noun == "kategori" else "Ürüne"} bağlanamayan {"kesintiler" if gap < 0 else "tutar"} · {_lira(gap, unit)}'] if whole else [])


def _money_series_lines(sel, request, today, unit):
    """Ay ay: 'Haziran–Kasım'da kesilen komisyon en çok Kasım'da: 12.345,60 TL; en az Temmuz'da: 8.000 TL.' · son
    ayın önceki aya göre farkı · ay satırları. Sıralama: 'Kasım'da en çok komisyon kesilen ürününüz Nevresim
    Takımı: 2.345,60 TL.' · ürün satırları."""
    metric = sel.answer[0].metric
    if is_payout_ranking(sel):
        return _payout_ranking_lines(sel, request, today, unit)
    if sel.kind == 'ranking':
        top = sel.answer[0]
        verb = MONEY_RANK[metric].replace('en çok', 'en az') if request.get('order') == 'asc' else MONEY_RANK[metric]
        noun, yours = BREAKDOWN_NOUN[request.get('group_by', 'product')]
        return ([f'{_when(sel.period, today)} {verb} {yours} {top.label}: {_lira(top.value, unit)}.']
                + (money_table_lines(sel.table, unit, noun=noun) if sel.table else []))
    known = [f for f in sel.answer if f.value is not None]
    high, low = max(known, key=lambda f: f.value), min(known, key=lambda f: f.value)
    name = lambda f, case: suffix(month_name(f.label, today), case)  # noqa: E731
    lines = [f'{_when(sel.period, today)} {MONEY_NOUN[metric]} en çok {name(high, "loc")}: {_lira(high.value, unit)}; '
             f'en az {name(low, "loc")}: {_lira(low.value, unit)}.']
    last, before = known[-1], known[-2]
    if not significant('sales', before.value, last.value):
        lines.append(f'{name(last, "loc")} {name(before, "ins")} hemen hemen aynı.')
    else:
        lines.append(f'{name(last, "loc")} {name(before, "abl")} {_lira(abs(last.value - before.value), unit)} '
                     f'{"fazla" if last.value > before.value else "az"}.')
    if sel.note is not None:
        lines.append(note_line(sel.note, sel, today, unit))
    return lines + [f'{MONTH_NAMES[int(f.label[5:]) - 1]} · ' + ('kayıt yok' if f.value is None else _lira(f.value, unit))
                    for f in sel.answer]


def is_money(sel):
    return sel.state == 'ok' and sel.kind == 'total' and sel.answer[0].metric in MONEY_METRICS


def _lira(value, unit):
    """Kuruşlu tutar: 60.729,80 TL."""
    text = f'{abs(value):,.2f}'.replace(',', 'X').replace('.', ',').replace('X', '.')
    return f'{"−" if value < 0 else ""}{text} {unit}'


def receipt_name(row, table):
    if row.label == 'other':
        words = [OTHER_FEE_WORDS.get(item, item) for item in table.other_items]
        return 'Diğer kesintiler' + (f': {", ".join(words)}' if words else '')
    return RECEIPT_LABELS.get(row.label, row.label)


def deduction_name(item):
    word = OTHER_FEE_WORDS.get(item, item)
    return RECEIPT_LABELS.get(item) or word[0].upper() + word[1:]


def money_table_lines(table, unit, total=None, before=None, noun='ürün'):
    """Fiş: 'Komisyon · −12.010,50 TL'; kıyasta (before: önceki dönemin adı ve hakedişi) yanında önceki dönem:
    'Komisyon · −12.010,50 TL · Ekim −9.154,50 TL'."""
    if table.type == 'receipt':
        old = lambda value: f' · {before[0]} {_lira(value, unit)}' if before else ''  # noqa: E731
        lines = [f'{receipt_name(row, table)} · {_lira(row.amount, unit)}{old(row.before or 0)}' for row in table.rows]
        return lines + ([f'Hesabınıza geçen · {_lira(total, unit)}{old(before[1]) if before else ""}']
                        if total is not None else [])
    if table.type == 'deductions':
        return [f'{deduction_name(row.label)} · {_lira(row.amount, unit)}' for row in table.rows]
    return [f'{f"{row.label} {row.products} {noun}" if row.products > 1 else row.label} · {_lira(row.amount, unit)}'
            for row in table.rows]


PAYOUT_MOVE = {'sales': 'satışta', 'returns': 'iadelerde', 'commission': 'komisyonda', 'shipping': 'kargoda',
               'other': 'diğer kesintilerde'}


def _payout_comparison_lines(sel, today, unit):
    """'Kasım'da Trendyol'dan 60.729,80 TL alacaksınız; Ekim'de 45.934,60 TL idi.' · kâr değil · farkı en çok yapan
    kalem · fiş, her kalemin yanında önceki dönem."""
    comp, value = sel.comparison, sel.answer[0].value
    old_name = period_name(comp.before_period, today)
    before = suffix(old_name, 'loc')
    if comp.asked_period is not None:  # gün sayısı farklı: sorulan dönemin aynı günleri
        before = f'{suffix(period_name(comp.asked_period, today), "gen")} aynı günlerinde'
    when = _scoped(_when(sel.period, today), sel)
    if sel.scope and value <= 0:  # süzgeçli hakediş eksi ya da boş olabilir: "−500 TL alacaksınız" denmez
        state = f'{_lira(value, unit)} oldu' if value else 'hiç yok'
        first = f"{when} Trendyol'dan alacağınız {state}"
    else:
        first = f"{when} Trendyol'dan {_lira(value, unit)} alacaksınız"
    lines = [f"{first}; {before} {f'{_lira(comp.before, unit)} idi' if comp.before else 'hiç yoktu'}.", NOT_PROFIT_LINE]
    if sel.table is None:
        return lines[:1]
    top = max(sel.table.rows, key=lambda row: abs(row.amount - (row.before or 0)))
    gap = top.amount - (top.before or 0)
    if abs(gap) >= 0.5 and comp.before and value:  # bir taraf boşsa fark zaten bütün satırlar
        where = PAYOUT_MOVE.get(top.label, receipt_name(top, sel.table).lower())
        lines.append(f'En büyük fark {where}: {suffix(old_name, "loc")} {_lira(abs(top.before or 0), unit)}, '
                     f'{suffix(period_name(comp.after_period, today), "loc")} {_lira(abs(top.amount), unit)}.')
    if comp.asked_period is None and _unequal_days(comp):
        lines.append(f'Gün sayısı farklı: {period_name(comp.after_period, today)} {_days(comp.after_period)} gün, '
                     f'{old_name} {_days(comp.before_period)} gün; tutarları bunu bilerek kıyaslayın.')
    label = 'Önceki' if comp.asked_period is not None else old_name
    return lines + money_table_lines(sel.table, unit, value, before=(label, comp.before))


def _sales_day_line(sel, today):
    """Fişteki satış neden satış cevabındakinden farklı (28 Aralık, kullanıcıyla)."""
    here = (f"Buradaki satış, ekstreye {suffix(period_name(sel.period, today), 'loc')} geçen siparişlerdir"
            if sel.comparison is None else 'Buradaki satışlar, ekstreye o dönemde geçen siparişlerdir')
    return f'{here}; satış cevabındaki rakam sipariş gününe göre sayılır.'


def _sales_cause(comp, rate):
    """Oran az oynadıysa ve komisyon farkının yarısından çoğu satıştan geliyorsa bunu söyleyen ek; yoksa boş."""
    change = comp.after - comp.before
    if (abs(rate.after - rate.before) >= RATE_SAME_POINTS or not rate.after
            or not significant('sales', comp.before, comp.after)):
        return ''
    from_rate = comp.after * (rate.after - rate.before) / rate.after  # bugünkü satışta oran farkının tutarı
    share = 1 - from_rate / change
    if share <= 0.5:
        return ''
    name, more = ('artış', 'çok') if change > 0 else ('azalış', 'az')
    # Oran ters yönde oynadıysa farkın tamamı satıştan gelir, "çoğu" denmez.
    return f'; {name if share > 1 else name + "ın çoğu"} daha {more} satmanızdan geliyor'


def _biggest_deductions(table, unit):
    """'En büyüğü komisyon: 12.010,50 TL; sonra kargo: 5.480,00 TL. İadeler bu toplama dahil değil.'"""
    apart = 'İadeler bu toplama dahil değil.'
    if table is None or len(table.rows) < 3:  # iki kalemde satırlar zaten hepsini söylüyor
        return apart
    first, second = (f'{OTHER_FEE_WORDS.get(row.label, deduction_name(row.label).lower())}: {_lira(row.amount, unit)}'
                     for row in table.rows[:2])
    return f'En büyüğü {first}; sonra {second}. {apart}'


def _money_lines(sel, today, unit):
    metric, value = sel.answer[0].metric, sel.answer[0].value
    when = _when(sel.period, today)
    comp = sel.comparison
    if metric == 'payout' and comp is not None and sel.table is not None:
        return _payout_comparison_lines(sel, today, unit)
    if metric == 'payout':
        when = _scoped(when, sel)  # "Kasım'da Çizme kategorisinde" (28 Aralık)
        if sel.table is None:  # süzgeçteki ürünlerin o dönemde ekstre satırı yok
            return [f'{when} Trendyol hesabınızda hiç hareket yok.']
        first = (f"{when} Trendyol'dan {_lira(value, unit)} alacaksınız." if value >= 0 or not sel.scope else
                 f"{when} Trendyol'dan alacağınız yok: kesintiler ve iadeler satıştan {_lira(-value, unit)} fazla.")
        lines = [first, NOT_PROFIT_LINE]
        return lines + (money_table_lines(sel.table, unit, value) if sel.table else [])
    before = suffix(period_name(comp.before_period, today), 'loc') if comp is not None else None
    if comp is not None and comp.asked_period is not None:  # gün sayısı farklı: sorulan dönemin aynı günleri
        before = f'{suffix(period_name(comp.asked_period, today), "gen")} aynı günlerinde'
    when = _scoped(when, sel)  # "Kasım'da Masa Lambası ürününde" (süzgeçli, 19 Aralık)
    if not value and (comp is None or not comp.before):  # ekstre var ama bu kesinti yok
        return [f'{when} {MONEY_NOUN[metric]} yok' + (f'; {before} de yoktu.' if comp is not None else '.')]
    if comp is not None and (not value or not comp.before):
        old = f'{before} {_lira(comp.before, unit)} idi' if comp.before else f'{before} hiç yoktu'
        first = f'{when} {MONEY_NOUN[metric]} {_lira(value, unit) if value else "yok"}; {old}.'
    elif metric == 'commission':
        first = f'{when} Trendyol {_lira(value, unit)} komisyon kesti'
        first += f'; {before} {_lira(comp.before, unit)} kesmişti.' if comp is not None else '.'
    elif metric == 'deductions':
        first = f'{when} Trendyol toplam {_lira(value, unit)} kesti'
        first += f'; {before} {_lira(comp.before, unit)} kesmişti.' if comp is not None else '.'
    else:
        first = f'{when} {COST_SENTENCE[metric]} {_lira(value, unit)} oldu'
        first += f'; {before} {_lira(comp.before, unit)} idi.' if comp is not None else '.'
    lines = [first]
    rate = sel.commission_rate
    if rate is not None and comp is not None:
        now, old = _percent(rate.after), _percent(rate.before)
        if now == old:
            if significant('sales', comp.before, comp.after):
                more = comp.after > comp.before
                lines.append(f'{"Artış" if more else "Azalış"} oran değişikliğinden değil: oran iki dönemde de '
                             f'{now}, sadece daha {"çok" if more else "az"} sattınız.')
            else:
                lines.append(f'Oran iki dönemde de {now}.')
        else:
            lines.append(f'Komisyon oranı {before} {old} idi, şimdi {now}{_sales_cause(comp, rate)}.')
    if comp is not None and comp.asked_period is None and _unequal_days(comp):
        now_days, old_days = _days(comp.after_period), _days(comp.before_period)
        lines.append(f'Gün sayısı farklı: {period_name(comp.after_period, today)} {now_days} gün, '
                     f'{period_name(comp.before_period, today)} {old_days} gün; tutarları bunu bilerek kıyaslayın.')
    if metric == 'tax':
        lines.append(TAX_LINE)
    if metric == 'deductions':
        lines.append(_biggest_deductions(sel.table, unit))
    if sel.table is None:
        return lines
    rows = money_table_lines(sel.table, unit)
    if len(sel.table.rows) > 1 and abs(sum(r.amount for r in sel.table.rows) - value) < 0.5:
        rows.append(f'Toplam · {_lira(value, unit)}')  # ürünlere dağılan tutar metindekiyle aynıysa
    return lines + rows


# --- kâr marjı ve ortalama sipariş tutarı (17 Aralık kalıbı) -------------------------------------------------------

MARGIN_SAME = 1.0  # puan; bundan küçük marj farkı "hemen hemen aynı"
MARGIN_BASIS = ('Kâr iadeler düşülerek hesaplanıyor; kâr marjı da iadelerden sonra kalan satışa göre, bu yüzden '
                'satış rakamı "ne kadar sattım" cevabındakinden düşük.')


def is_ratio_answer(sel):
    return sel.state == 'ok' and sel.basis is not None


def _points(value):
    return f'{abs(value):.1f}'.replace('.', ',').removesuffix(',0')


def _lira_round(value, unit):
    return _amount('sales', round(value), unit)


def _margin_side(head, basis, unit, past=False):
    """'Kasım'da 80.070 TL satıştan 11.855 TL kâr ettiniz.' · geçmiş dönem: '… etmiştiniz.'"""
    return (f'{head} {_amount("sales", basis.sales, unit)} satıştan {_profit_amount(basis.profit, unit)} '
            f'{"etmiştiniz" if past else "ettiniz"}.')


def _aov_side(head, basis, unit, past=False, back=None):
    """'Kasım'da 105 siparişte 84.570 TL sattınız; iadelerden sonra 80.070 TL kaldı.' · geçmiş dönem: '… satmıştınız'."""
    return (f'{head} {_count(basis.orders)} siparişte {_amount("sales", basis.sales, unit)} '
            f'{"satmıştınız" if past else "sattınız"}{_left(basis.sales, back, unit, "kalmıştı" if past else "kaldı")}.')


def margin_table_lines(table, unit):
    """'Çaydanlık · 10.800 TL · −720 TL · −%6,7'; sonunda toplam (metindeki rakamlar)."""
    def line(label, sales, profit):
        pct = _percent(profit * 100 / sales) if sales else '—'
        money = signed('profit', profit, unit).replace('-', '−').lstrip('+')
        return f'{label} · {_amount("sales", sales, unit)} · {money} · {pct.replace("-", "−")}'
    lines = [line(f'{row.label} {row.products} ürün' if row.products > 1 else row.label, row.sales, row.profit)
             for row in table.rows]
    if len(table.rows) > 1:
        lines.append(line('Toplam', sum(r.sales for r in table.rows), sum(r.profit for r in table.rows)))
    return lines


def _ratio_change_line(sel, today, unit):
    """Önceki eşit dönemle: 'Ekim'den 1,3 puan yüksek; Ekim'de marjınız %13,5 idi.' ·
    'Ekim'le hemen hemen aynı; Ekim'de sipariş başına 834 TL idi.'"""
    comp, metric = sel.comparison, sel.answer[0].metric
    if comp is None:
        return None
    name = period_name(comp.before_period, today)
    if metric == 'margin':
        diff = round(comp.after, 1) - round(comp.before, 1)
        tail = f'{suffix(name, "loc")} marjınız {_percent(comp.before)} idi'
        if abs(diff) < MARGIN_SAME:
            return f'{suffix(name, "ins")} hemen hemen aynı; {tail}.'
        return f'{suffix(name, "abl")} {_points(diff)} puan {"yüksek" if diff > 0 else "düşük"}; {tail}.'
    tail = f'{suffix(name, "loc")} sipariş başına {_lira_round(comp.before, unit)} idi'
    if not significant(metric, comp.before, comp.after):
        return f'{suffix(name, "ins")} hemen hemen aynı; {tail}.'
    diff = round(comp.after) - round(comp.before)
    return f'{suffix(name, "abl")} {_lira_round(abs(diff), unit)} {"fazla" if diff > 0 else "az"}; {tail}.'


def _ratio_lines(sel, today, unit):
    """Tek dönem: oran ve dayandığı rakamlar · önceki dönem · zarar edenler ya da iadelerden sonrası · tablo."""
    metric, value, basis = sel.answer[0].metric, sel.answer[0].value, sel.basis
    head = _scoped(_when(sel.period, today), sel)
    if metric == 'margin':
        first = (f'{head} kâr marjınız {_percent(value)}: {_amount("sales", basis.sales, unit)} satıştan '
                 f'{_profit_amount(basis.profit, unit)} ettiniz.')
        third = _loss_line(sel, unit) if sel.table is not None else None
    else:
        first = (f'{head} sipariş başına ortalama {_lira_round(value, unit)} sattınız: {_count(basis.orders)} '
                 f'siparişte {_amount("sales", basis.sales, unit)}.')
        third = (f'İadeler düşülünce sipariş başına {_lira_round((basis.sales - sel.returned.sales) / basis.orders, unit)} '
                 'kalıyor.' if sel.returned is not None else None)
    missing = sel.note if sel.note is not None and sel.note.type == 'missing_months' else None
    lines = [first] + [line for line in (_ratio_change_line(sel, today, unit), third,
                                         missing and note_line(missing, sel, today, unit)) if line]
    return lines + (margin_table_lines(sel.table, unit) if sel.table is not None else [])


def _ratio_comparison_lines(sel, today, unit):
    """İki dönem: 'Kasım'da kâr marjınız %14,8; Ekim'e göre 1,3 puan yüksek (%13,5).' · 'Bu ay ilk 8 günde sipariş
    başına ortalama 705 TL sattınız; geçen ayın aynı günleriyle hemen hemen aynı (733 TL).' · iki dönemin rakamları."""
    comp, metric = sel.comparison, sel.answer[0].metric
    asked = comp.asked_period or comp.before_period
    relative = _relative(comp.after_period, today) and _relative(asked, today)
    named = lambda span, case: _named(span, today, case) if relative else suffix(period_name(span, today), case)  # noqa: E731
    after_loc = named(comp.after_period, 'loc')
    lead = _scoped(after_loc[:1].upper() + after_loc[1:], sel)
    days = _days(comp.after_period)
    within = '' if comp.asked_period is None else 'ilk günde ' if days == 1 else f'ilk {days} günde '
    # Kıyaslanan taraf: 'Ekim'e göre' / 'Ekim'le'; gün sayısı farklıysa 'geçen ayın aynı günlerine göre' / '…günleriyle'
    then = (named(asked, 'loc') if comp.asked_period is None else f'{named(asked, "gen")} aynı günlerinde')
    if metric == 'margin':
        diff = round(comp.after, 1) - round(comp.before, 1)
        move = ('hemen hemen aynı' if abs(diff) < MARGIN_SAME else
                f'şimdi {_points(diff)} puan {"yüksek" if diff > 0 else "düşük"}')
        first = f'{lead} {within}kâr marjınız {_percent(comp.after)}; {then} {_percent(comp.before)} idi, {move}.'
        side = _margin_side
    else:
        diff = round(comp.after) - round(comp.before)
        move = ('hemen hemen aynı' if not significant(metric, comp.before, comp.after) else
                f'şimdi {_lira_round(abs(diff), unit)} {"fazla" if diff > 0 else "az"}')
        first = (f'{lead} {within}sipariş başına ortalama {_lira_round(comp.after, unit)} sattınız; {then} '
                 f'{_lira_round(comp.before, unit)} idi, {move}.')
        side = _aov_side
    back = lambda returned: {} if metric == 'margin' else {'back': returned}  # noqa: E731
    lines = [first, side(suffix(period_name(comp.after_period, today), 'loc'), sel.basis, unit, **back(sel.returned)),
             side(suffix(period_name(comp.before_period, today), 'loc'), sel.before_basis, unit, past=True,
                  **back(sel.before_returned))]
    if sel.note is not None and sel.note.type == 'missing_months':
        lines.append(note_line(sel.note, sel, today, unit))
    return lines


# --- iade oranı (17 Aralık kalıbı) ------------------------------------------------------------------------------

RATE_SAME = 0.5  # puan; bundan küçük oran farkı "aynı kaldı"
EVERY_CLOSE = 0.1  # "her 3 üründen biri" gerçek orandan en fazla bu kadar sapabilir


def _one_in_every(sold, back):
    """188'de 11 → 17. 5'te 3 gibi yuvarlayınca yanlış olan (2'de 1) ya da tek iadede cümleyi tekrarlayan söz: None."""
    every = round(sold / back)
    return every if back > 1 and every > 1 and abs(sold / back - every) <= EVERY_CLOSE * every else None


def is_returns_count(sel):
    return sel.state == 'ok' and sel.kind == 'total' and sel.answer and sel.answer[0].metric == 'returns'


def _returns_count_lines(sel, today, unit):
    """'Kasım'da 11 ürün iade edildi: 4.500 TL.' · önceki dönem · iade tutarı en büyük ürün (18 Aralık)."""
    when, back = _scoped(_when(sel.period, today), sel), sel.answer[0].value
    if not back:
        return [f'{when} hiç iade gelmedi.']
    lines = [f'{when} {_count(back)} ürün iade edildi: {_amount("sales", sel.returned.sales, unit)}.']
    comp = sel.comparison
    if comp is not None:
        before = suffix(period_name(comp.before_period, today), 'loc')
        diff = comp.after - comp.before
        move = 'aynı' if diff == 0 else f'{_count(abs(diff))} {"fazla" if diff > 0 else "az"}'
        now = suffix(period_name(comp.after_period, today), 'loc')
        lines.append(f'{_cap(before)} {_count(comp.before)} iade vardı; {now} {move}.')
    return lines + _top_return_lines(sel.table, unit)


def is_returns_change(sel):
    return sel.state == 'ok' and sel.kind == 'comparison' and sel.answer[0].metric == 'returns'


def _returns_change_lines(sel, today, unit, only=None):
    """'Kasım'da iadeleriniz azaldı: Ekim'de 9 ürün geri geldi, Kasım'da 7.' · iki dönemin iade tutarı · iade tutarı
    en büyük ürün · tablo (28 Aralık). Adet azalırken tutar artabilir, bu yüzden tutar ayrıca yazılır."""
    comp = sel.comparison
    now, before = (suffix(period_name(span, today), 'loc') for span in (comp.after_period, comp.before_period))
    lead = _scoped(_cap(now), sel)
    if not comp.before and not comp.after:
        return [f'{lead} hiç iade gelmedi; {before} {"da" if before.endswith("a") else "de"} iade yoktu.']
    move = 'aynı kaldı' if comp.after == comp.before else 'arttı' if comp.after > comp.before else 'azaldı'
    came = f'{before} {_count(comp.before)} ürün geri geldi' if comp.before else f'{before} hiç iade yoktu'
    then = f'{now} {_count(comp.after)} ürün geri geldi' if not comp.before else (
        f'{now} {_count(comp.after)}' if comp.after else f'{now} hiç iade gelmedi')
    lines = [f'{lead} iadeleriniz {move}: {came}, {then}.']
    if sel.returned is not None and sel.before_returned is not None:
        lines.append(f'İade edilen ürünlerin tutarı {before} {_amount("sales", sel.before_returned.sales, unit)}, '
                     f'{now} {_amount("sales", sel.returned.sales, unit)}.')
    if sel.table is not None and sel.table.type == 'return_changes':
        if only and not (sel.table.rose if only == 'positive' else sel.table.fell):
            lines.append(f'İadesi {"artan" if only == "positive" else "azalan"} {GROUP_WORD[sel.table.group]} yok.')
        return lines + _return_mover_lines(sel, before, now)
    one = sel.table is not None and len(sel.table.rows) == 1  # tek ürün: 'en çok' denecek bir şey yok
    return lines + (return_table_lines(sel.table, unit) if one else _top_return_lines(sel.table, unit))


def _return_mover_lines(sel, before, now):
    """'İadesi en çok artan ürün Selva: Ekim'de hiç yoktu, Kasım'da 2.' · en çok azalan · 'Selva · 0 → 2 iade · +2'."""
    word, rows, lines = GROUP_WORD[sel.table.group], sel.table.rows, []
    for up in (True, False):
        side = [row for row in rows if (row.after > row.before) == up]
        if not side:
            continue
        gap = max(abs(row.after - row.before) for row in side)
        level = [row for row in side if abs(row.after - row.before) == gap]
        count = sel.table.rose if up else sel.table.fell
        if len(level) > 1:  # birkaçı aynı kadar değişti: biri öne çıkarılmaz
            lines.append(f'İadesi {"artan" if up else "azalan"} {_count(count)} {word} var.')
            continue
        row = level[0]
        old = f'{before} hiç yoktu' if not row.before else f'{before} {_count(row.before)} iade'
        new = f'{now} {_count(row.after)}' if row.after else f'{now} hiç gelmedi'
        lines.append(f'İadesi en çok {"artan" if up else "azalan"} {word} {row.label}: {old}, {new}.')
    return lines + [f'{row.label} · {_count(row.before)} → {_count(row.after)} iade · '
                    f'{row.after - row.before:+d}'.replace('-', '−') for row in rows]


def is_returns_trend(sel):
    return sel.state == 'ok' and sel.kind == 'trend' and sel.answer[0].metric == 'returns'


def _unfinished_line(sel, today):
    """'Aralık henüz 14 günlük, listede yok.'; iadede '…, listede yok; şimdiye kadar 3 iade geldi.'"""
    if sel.unfinished_month is None:
        return []
    so_far = '' if sel.unfinished_returns is None else (
        f'; şimdiye kadar {_count(sel.unfinished_returns)} iade geldi' if sel.unfinished_returns
        else '; şimdiye kadar iade gelmedi')
    return [f'{month_name(sel.unfinished_month, today)} henüz {date.fromisoformat(sel.file.end).day} günlük, '
            f'listede yok{so_far}.']


def _returns_trend_lines(sel, today, unit):
    """'Ocak–Kasım'da toplam 186 ürün iade edildi: 201.578 TL.' · en çok ve en az iade gelen ay · eksik ve bitmemiş ay ·
    'Kasım · 7 iade · 10.126 TL'."""
    rows = [row for row in sel.table.rows if row.returned_units is not None]
    when = _scoped(_when(sel.period, today), sel)
    total = sum(row.returned_units for row in rows)
    tail = ([note_line(sel.note, sel, today, unit)] if sel.note is not None else []) + _unfinished_line(sel, today)
    if not total:
        return [f'{when} hiç iade gelmedi.', *tail]
    lines = [f'{when} toplam {_count(total)} ürün iade edildi: '
             f'{_amount("sales", round(sum(row.returned_sales for row in rows)), unit)}.']
    high, low = max(rows, key=lambda r: r.returned_units), min(rows, key=lambda r: r.returned_units)
    if high.returned_units != low.returned_units:
        name = lambda row: suffix(month_name(row.label, today), 'loc')  # noqa: E731
        least = f'{_count(low.returned_units)} ürün' if low.returned_units else 'hiç gelmedi'
        lines.append(f'En çok iade {name(high)} geldi: {_count(high.returned_units)} ürün; en az {name(low)}: {least}.')
    return lines + tail + [
        f'{MONTH_NAMES[int(row.label[5:]) - 1]} · ' + ('kayıt yok' if row.returned_units is None else
        f'{_count(row.returned_units)} iade · {_amount("sales", row.returned_sales, unit)}') for row in sel.table.rows]


def _top_return_lines(table, unit):
    if table is None:
        return []
    top = table.rows[0]
    first = [f'En çok iade tutarı {top.label}: {_of_sold(top)}, {_amount("sales", top.returned_sales, unit)}.'
             ] if top.products == 1 else []
    return first + return_table_lines(table, unit)


def _of_sold(row, came=''):
    """'22 taneden 3'ü'; satılan adet yazılmıyorsa (iadeler geldikleri güne göre) '3 iade'."""
    if row.sold_units is None:
        return f'{_count(row.returned_units)} iade'
    return f'{_count(row.sold_units)} taneden {possessive(row.returned_units)}{came}'


def is_new_rate(sel):
    return sel.state == 'ok' and sel.kind == 'ratio' and sel.answer[0].metric == 'return_rate'


def _percent(value):
    return fmt('return_rate', value, 'TL').removesuffix(',0')  # %10,0 → %10


def return_table_lines(table, unit):
    """'Döküm Tava · 13 satılan · 2 iade · 1.900 TL'."""
    return [f'{f"{row.label} {row.products} ürün" if row.products > 1 else row.label} · '
            f'{f"{_count(row.sold_units)} satılan · " if row.sold_units is not None else ""}'
            f'{_count(row.returned_units)} iade · '
            f'{_amount("sales", row.returned_sales, unit)}' for row in table.rows]


def is_returns_ranking(sel):
    return sel.state == 'ok' and sel.kind == 'ranking' and sel.answer[0].metric == 'returns'


def _returns_ranking_lines(sel, request, today, unit):
    """'Kasım'da en çok iade gelen ürün Vazo: 22 taneden 3'ü geri geldi, 780 TL.' · toplam iade · tablo (iade
    adedine göre)."""
    rows = {row.label: row for row in sel.table.rows if row.products == 1}
    top = rows[sel.answer[0].label]
    group = GROUP_WORD.get(request.get('group_by'), 'ürün')
    if sel.enough_sold is not None:  # iade oranı soruldu ama karşılaştırılacak kadar satış yok
        yours = GROUP_NOUN.get(request.get('group_by'), GROUP_NOUN['product'])
        why = (f'yalnızca bir {yours} en az {MIN_RATE_UNITS} adet satıldı' if sel.enough_sold
               else f'hiçbir {yours} {MIN_RATE_UNITS} adet satılmadı')
        lines = [f'{_scoped(_when(sel.period, today), sel)} iade oranlarını karşılaştıracak kadar satış yok: {why}.',
                 f'En çok geri gelen {group} {top.label}: {_of_sold(top, " geri geldi")}.']
    else:
        lines = [f'{_scoped(_when(sel.period, today), sel)} en çok iade gelen {group} {top.label}: '
                 f'{_of_sold(top, " geri geldi")}, {_amount("sales", top.returned_sales, unit)}.']
    level = [row.label for row in rows.values() if row.returned_units == top.returned_units and row is not top]
    if level:
        lines.append(f'{_joined(level)} da {_count(top.returned_units)} iadeyle aynı sırada.')
    if sel.returned is not None and sel.enough_sold is None:
        lines.append(f'Toplam {_count(sel.returned.units)} ürün iade edildi: '
                     f'{_amount("sales", sel.returned.sales, unit)}.')
    if sel.note is not None:
        lines.append(note_line(sel.note, sel, today, unit))
    return lines + return_table_lines(sel.table, unit)


def is_return_rate_change(sel):
    return sel.state == 'ok' and sel.kind == 'comparison' and sel.answer[0].metric == 'return_rate'


def _return_rate_change_lines(sel, today, unit):
    """'Kasım'da iade oranınız %5,9; Ekim'de %4,3 idi, 1,5 puan arttı.' · şimdiki dönemde satılan ve geri gelen ·
    iade tutarı en büyük ürün · tablo."""
    comp = sel.comparison
    asked = comp.asked_period or comp.before_period
    relative = _relative(comp.after_period, today) and _relative(asked, today)
    named = lambda span, case: _named(span, today, case) if relative else suffix(period_name(span, today), case)  # noqa: E731
    lead = _scoped(_cap(named(comp.after_period, 'loc')), sel)
    then = named(asked, 'loc') if comp.asked_period is None else f'{named(asked, "gen")} aynı günlerinde'
    diff = round(comp.after, 1) - round(comp.before, 1)
    move = 'aynı kaldı' if abs(diff) < RATE_SAME else f'{_points(diff)} puan {"arttı" if diff > 0 else "azaldı"}'
    first = f'{lead} iade oranınız {_percent(comp.after)}; {then} {_percent(comp.before)} idi, {move}.'
    return [first] + _rate_lines(sel, today, unit, rate_line=False)


def _rate_lines(sel, today, unit, rate_line=True):
    """'Kasım'da sattığınız 188 üründen 11'i geri geldi: yaklaşık her 17 üründen biri.' · oran ve önceki ay ·
    iade tutarı en büyük ürün. rate_line=False: oran satırı yok (kıyas cevabı oranı ilk satırda söyledi)."""
    rate, sold = sel.answer[0].value, _figure(sel, 'units')
    back = sel.returned.units if sel.returned is not None else 0
    when = _scoped(_when(sel.period, today), sel)
    if back == 0:
        return [f'{when} sattığınız {_count(sold)} üründen hiçbiri geri gelmedi.']
    every = _one_in_every(sold, back)
    tail = f': yaklaşık her {_count(every)} üründen biri' if every else ''
    lines = [f'{when} sattığınız {_count(sold)} üründen {possessive(back)} geri geldi{tail}.']
    comp = sel.comparison
    if not rate_line:
        pass
    elif comp is not None and comp.type == 'change':
        before = suffix(period_name(comp.before_period, today), 'loc')
        if abs(comp.after - comp.before) < RATE_SAME:
            move = 'aynı kaldı'
        else:
            move = 'arttı' if comp.after > comp.before else 'azaldı'
        lines.append(f'Oran {_percent(rate)}; {before} {_percent(comp.before)} idi, {move}.')
    else:
        lines.append(f'Oran {_percent(rate)}.')
    table = sel.table
    if table is not None and table.rows[0].products == 1:
        top = table.rows[0]
        lines.append(f'En çok iade tutarı {top.label}: {_count(top.sold_units)} taneden '
                     f'{possessive(top.returned_units)}, {_amount("sales", top.returned_sales, unit)}.')
    if sel.note is not None:
        lines.append(note_line(sel.note, sel, today, unit))
    return lines + (return_table_lines(table, unit) if table else [])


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
            partial = f'{month_name(month, today)} henüz {file_end.day} günlük, listede yok. '
        series = ' · '.join(f'{month_name(f.label, today)} '
                            f'{"kayıt yok" if f.value is None else _amount(f.metric, f.value, unit)}'
                            for f in sel.answer)
        return [f'{partial}Tam aylara göre {NOUN[first.metric]}:', series]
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
        base = f'{suffix(period_name(comp.asked_period, today), "gen")} aynı günlerine'
    noun = NOUN[comp.metric]
    if comp.metric in ('orders', 'units'):  # "sipariş sayınız 7 düştü: 31 yerine 24": birim adda
        show = lambda value: f'{value:,.0f}'.replace(',', '.')  # noqa: E731
    else:
        show = lambda value: _amount(comp.metric, value, unit)  # noqa: E731
    if difference == 0:
        return f'{base} göre {noun} değişmedi: {show(comp.before)}.'
    verb = 'arttı' if difference > 0 else 'düştü'
    return f'{base} göre {noun} {show(abs(difference))} {verb}: {show(comp.before)} yerine {show(comp.after)}.'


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
    listed = months_text(months, today) if months else None
    spans = [item['compare_to'], item['period']]
    gapped = [s for s in spans if set(_month_list(s['start'], s['end'])) & set(months)]
    which = ('iki dönem de' if len(gapped) == 2 else period_name(gapped[0], today) if gapped else 'bir dönem')
    first = sel.answer[0]
    own = (f'{_when(sel.period, today)} {_did(first.metric, first.value, unit)}'
           f'{_left(first.value, sel.returned, unit) if first.metric == "sales" else ""}.')
    before = item['compare_to']
    if not months and (item.get('previous_answer') or {}).get('status') in ('ok', 'partial'):
        # Kayıt var ama fark yine de hesaplanamadı (ör. para birimleri farklı): nedenini hesap söyler.
        return [f'Bu karşılaştırmayı yapamıyorum. {item["comparison"]["text"]}', own]
    if not months:  # kıyaslanan gün(ler) boş, ayın kendisi dolu: söylenecek bir ay adı yok
        when = 'O gün' if before['start'] == before['end'] else 'O günlerde'
        return [f'Bu karşılaştırmayı yapamıyorum: {period_name(before, today)} için dosyada '
                f'{"bu seçimle " if item.get("filters") else ""}kayıt yok.', own,
                f'{when} satış yaptıysanız verisini yükleyin.']
    return [f'Bu karşılaştırmayı yapamıyorum: {listed} için dosyada kayıt yok, {which} eksik kalır.', own,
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
    if button.action == 'rate_ranking':  # tam soru: ekran yazıyı olduğu gibi sorar
        return f"{suffix(button.period.end[:4], 'loc')} iade oranı en yüksek ürünler hangileri?"
    if button.action == 'compare':
        return (f'{period_name(button.compare_to, today)} ile '
                f'{suffix(period_name(button.period, today), "acc")} karşılaştır')
    return BUTTON_TEXT[button.action]


def _button_fields(buttons, sel, today):
    """Düğme yazıları ve aynı sırada ne yaptıkları (API ekrana ikisini birlikte verir)."""
    return {'buttons': [button_text(b, sel, today) for b in buttons],
            'button_specs': [b.model_dump(mode='json') for b in buttons]}


# --- tek soruda iki ölçü (17 Aralık kalıbı) -----------------------------------------------------------------------

PAIRS = (('sales', 'profit'), ('units', 'profit'), ('orders', 'profit'), ('profit', 'margin'))  # birleştirilen çiftler, cevaptaki sırasıyla


def pair_order(metrics):
    """İki ölçü birlikte yazılabiliyorsa cevaptaki sırası ('sales', 'profit'), yoksa None."""
    return next((pair for pair in PAIRS if set(pair) == set(metrics)), None)


def _moved(word, comp, unit):
    """'satışınız 5.790 TL az' · 'kârınız 635 TL fazla' · 'satışınız hemen hemen aynı'."""
    if not significant(comp.metric, comp.before, comp.after):
        return f'{word} hemen hemen aynı'
    return f'{word} {_amount(comp.metric, abs(comp.after - comp.before), unit)} {"fazla" if comp.after > comp.before else "az"}'


COUNT_VERB = {'units': 'sattınız', 'orders': 'aldınız'}


def _moved_count(metric, comp, unit):
    """Adet ve siparişte birim tutarın içinde: '26 adet fazla sattınız' · '4 sipariş az aldınız'."""
    if metric not in COUNT_VERB:
        return _moved(NOUN[metric], comp, unit)
    if not significant(comp.metric, comp.before, comp.after):
        return f'{NOUN[metric]} hemen hemen aynı'
    return (f'{_amount(comp.metric, abs(comp.after - comp.before), unit)} '
            f'{"fazla" if comp.after > comp.before else "az"} {COUNT_VERB[metric]}')


def _pair_buttons(first, second):
    """İki seçimin düğmeleri, aynı eylem bir kez, en fazla 2."""
    chosen = {}
    for button in [*first.buttons, *second.buttons]:
        chosen.setdefault(button.action, button)
    return list(chosen.values())[:2]


def write_pair(first, second, today, unit='TL'):
    """İki ölçü tek cevapta. first/second: pair_order sırasıyla iki seçim (aynı dönem ve süzgeç).
    Satış + kâr: '1–8 Aralık'ta 48 ürün sattınız: 16.930 TL; 2.860 TL kâr ettiniz.' · iki ölçünün değişimi · iade ·
    zarar edenler · satışın ürün tablosu. Kâr + marj: 'Kasım'da 11.855 TL kâr ettiniz; kâr marjınız %14,8 (80.070 TL
    satıştan).' · önceki dönem · zarar edenler · marj tablosu. {'text', 'buttons', 'hidden'} ya da yazılamıyorsa None."""
    if is_new_ranking(first) and is_profit_ranking(second):
        return _ranking_pair(first, second, today, unit)
    if first.answer[0].metric in ('sales', 'units', 'orders'):
        sales, profit = first, second
        metric = sales.answer[0].metric
        if not (is_new_total(sales) and not is_day_answer(sales) and is_new_profit(profit)):
            return None
        lines = [_first_line(_when(sales.period, today), sales, unit)
                 + f'; {_profit_amount(profit.answer[0].value, unit)} ettiniz.']
        a, b = sales.comparison, profit.comparison
        if a is not None and b is not None and a.type == b.type == 'change' and a.before_period == b.before_period:
            lines.append(f'{suffix(period_name(a.before_period, today), "dat")} göre {_moved_count(metric, a, unit)}, '
                         f'{_moved("kârınız", b, unit)}.')
        lines += [line for line in (_returns_line(sales, unit), _loss_line(profit, unit)) if line]
        hidden = [note_line(n, sales, today, unit) for n in sales.hidden_notes if n.type != 'loss'] + [PROFIT_SOURCE]
        missing = sales.note if sales.note is not None and sales.note.type == 'missing_months' else None
        if missing is not None:  # metin en fazla 4 satır: sığmazsa ayrıntının başına
            (lines if len(lines) < 4 else hidden).insert(len(lines) if len(lines) < 4 else 0,
                                                         note_line(missing, sales, today, unit))
        if metric == 'sales':
            lines += table_lines(sales.table, unit, sales.returned) if sales.table else []
        else:  # adet ya da sipariş + kâr (18 Aralık): tek liste kâr listesi, satırda adet
            lines += profit_table_lines(profit.table, unit) if profit.table else []
        return {'text': '\n'.join(lines), **_button_fields(_pair_buttons(sales, profit), sales, today),
                'hidden': hidden}
    profit, margin = first, second
    if not (is_new_profit(profit) and is_ratio_answer(margin) and margin.kind == 'ratio'):
        return None
    basis, comp = margin.basis, margin.comparison
    lines = [f'{_scoped(_when(margin.period, today), margin)} {_amount("sales", basis.sales, unit)} satıştan '
             f'{_profit_amount(profit.answer[0].value, unit)} ettiniz; kâr marjınız {_percent(margin.answer[0].value)}.']
    old = profit.comparison
    if comp is not None and old is not None and old.type == 'change' and old.before_period == comp.before_period:
        lines.append(f'{suffix(period_name(comp.before_period, today), "loc")} {_profit_amount(old.before, unit)} '
                     f'etmiştiniz; marjınız {_percent(comp.before)} idi.')
    lines += [line for line in (_loss_line(margin, unit),) if line]
    missing = margin.note if margin.note is not None and margin.note.type == 'missing_months' else None
    if missing is not None:
        lines.append(note_line(missing, margin, today, unit))
    lines += margin_table_lines(margin.table, unit) if margin.table is not None else []
    return {'text': '\n'.join(lines), **_button_fields(margin.buttons, margin, today),
            'hidden': [PROFIT_SOURCE, MARGIN_BASIS]}


def _ranking_pair(sales, profit, today, unit):
    """Satış + kâr sıralaması tek cevapta (18 Aralık): iki listenin birincisi, satışta üstte olup zarar ettiren ya da
    kâr listesine girmeyen ürünler, sonra tek liste: kâr listesi, satırda satış."""
    when = _when(sales.period, today)
    first_sale, first_profit = sales.table.rows[0], profit.table.rows[0]
    lines = [f'{when} en çok satan ürününüz {first_sale.label}: {_amount("sales", first_sale.sales, unit)}; '
             + (f'en çok kâr getiren de o: {_amount("profit", first_profit.profit, unit)}.'
                if first_profit.label == first_sale.label else
                f'en çok kâr getiren {first_profit.label}: {_amount("profit", first_profit.profit, unit)}.')]
    sold = [row.label for row in sales.table.rows if row.products == 1]
    earned = {row.label for row in profit.table.rows if row.products == 1}
    losses = {n.label: n.value for n in [profit.note, *profit.hidden_notes] if n is not None and n.type == 'loss'}
    losing = [label for label in sold if label in losses]
    if losing:
        label = losing[0]
        lines.append(f'{label} satışta {sold.index(label) + 1}. sırada ama size '
                     f'{_amount("profit", abs(losses[label]), unit)} zarar ettirdi.')
    else:
        missing = [label for label in sold if label not in earned]
        if missing:
            lines.append(f'Satışta ilk {len(sold)}\'te olup kârda olmayan: {", ".join(missing)}.')
    if first_sale.returned_units:
        lines.append(f'{first_sale.label}: iadeler düşülünce satışı '
                     f'{_amount("sales", first_sale.sales - first_sale.returned_sales, unit)}.')
    lines += profit_table_lines(profit.table, unit, with_sales=True)
    buttons = [b for b in _pair_buttons(sales, profit) if b.action != 'show_products']
    return {'text': '\n'.join(lines), **_button_fields(buttons, profit, today),
            'hidden': [PROFIT_SOURCE]}


# Trendyol'da satışla birlikte sorulan ikinci ölçü (22 Aralık). Satış sipariş gününe, iade ve hakediş işlem gününe göre.
SALES_PAIRS = ('orders', 'returns', 'payout')
PAIR_BASIS_LINE = ('Satış sipariş gününe, alacağınız para ekstredeki işlem gününe göre sayıldı; aradaki farkın hepsi '
                   'kesinti değildir.')
MAX_LINES = 4  # eval/answer_rules.py: metinde en fazla 4 satır


def is_sales_pair(metrics):
    return len(metrics) == 2 and 'sales' in metrics and any(metric in SALES_PAIRS for metric in metrics)


def _sales_and_orders_lines(sales, orders, today, unit):
    """'Kasım'da 42 sipariş aldınız: 48 ürün, 16.930 TL.' · iki ölçünün değişimi · iade ve kalan."""
    when, money = _when(orders.period, today), _amount('sales', _figure(sales, 'sales'), unit)
    if orders.period.start[:4] == str(today.year):
        lines = [_first_line(when, orders, unit) + '.']
    else:  # yıl da yazılınca satırda dört rakam olurdu
        lines = [f'{_scoped(when, orders, "orders")} {_count(orders.answer[0].value)} sipariş aldınız: {money}.']
    a, b = orders.comparison, sales.comparison
    if a is not None and b is not None and a.type == b.type == 'change' and a.before_period == b.before_period:
        before = period_name(a.before_period, today)
        if significant(a.metric, a.before, a.after) or significant(b.metric, b.before, b.after):
            lines.append(f'{suffix(before, "dat")} göre {_moved_count("orders", a, unit)}, '
                         f'{_moved("satışınız", b, unit)}.')
        else:
            lines.append(f'Sipariş sayınız da satışınız da {suffix(before, "ins")} hemen hemen aynı.')
    returned = _returns_line(sales, unit)
    return lines + ([returned] if returned else [])


def second_figure_line(sel, today, unit):
    """Satışın yanında sorulan iade ya da hakediş, tek cümle."""
    when = _scoped(_when(sel.period, today), sel)
    if sel.answer[0].metric == 'payout':
        if sel.answer[0].value < 0:
            return (f"{when} Trendyol'dan alacağınız yok: kesintiler ve iadeler satıştan "
                    f'{_lira(-sel.answer[0].value, unit)} fazla.')
        return (f"{when} Trendyol'dan {_lira(sel.answer[0].value, unit)} alacaksınız; bu para kâr değil, ürünleri "
                'alırken ödediğiniz para henüz düşülmedi.')
    if not sel.answer[0].value:
        return f'{when} hiç iade gelmedi.'
    return (f'{when} size {_count(sel.answer[0].value)} {_thing(sel)} iade geldi: '
            f'{_amount("sales", sel.returned.sales, unit)}.')


def _returns_differ_line(sales, returns):
    """Satıştan düşülen iade ile dönemde gelen iade neden farklı; tutarlar aynıysa None."""
    taken = sales.returned.sales if sales.returned is not None else 0
    came = returns.returned.sales if returns.returned is not None else 0
    if abs(taken - came) < 0.5:
        return None
    apart = 'bu yüzden iki rakamı birbirinden çıkarmayın.'
    if came > taken:
        return f'Gelen iadelerin bir kısmı daha önceki satışlarınızdan olabilir; {apart}'
    return f'Satıştan düşülen iadelerin {"bir kısmı" if came else "hepsi"} bu dönemden sonra geldi; {apart}'


def write_sales_pair(sales, other, today, unit='TL', late=None):
    """Trendyol'da satış + sipariş / iade / hakediş tek cevapta, en çok 4 satır. late: eksik son günler cümlesi.
    Sığmayan açıklama ayrıntıya ('hidden') gider; late ve kesin olmayan rakam uyarısı hep metindedir."""
    metric, hidden = other.answer[0].metric, []
    if metric == 'orders':
        lines, extra = _sales_and_orders_lines(sales, other, today, unit), []
    else:
        lines = [f'{_scoped(_when(sales.period, today), sales, "sell")} '
                 f'{_amount("sales", _figure(sales, "sales"), unit)} sattınız'
                 f'{_left(_figure(sales, "sales"), sales.returned, unit)}.', second_figure_line(other, today, unit)]
        # ürün dağılımının tahmini olması yazılmaz: bu cevapta hakedişin ürün tablosu yok
        lines += caution_lines(other.model_copy(update={'estimated': None}) if other.estimated == 'table' else other,
                               unit)
        extra = [PAIR_BASIS_LINE if metric == 'payout' else _returns_differ_line(sales, other)]
    if sales.note is not None and sales.note.type == 'missing_months':
        extra.insert(0, note_line(sales.note, sales, today, unit))
    for line in filter(None, extra):
        (lines if len(lines) + bool(late) < MAX_LINES else hidden).append(line)
    if late and len(lines) < MAX_LINES:
        lines.append(late)
    elif late:
        lines[0] += ' ' + late
    lines += table_lines(sales.table, unit, sales.returned) if sales.table else []
    return {'text': '\n'.join(lines), **_button_fields(_pair_buttons(sales, other), sales, today), 'hidden': hidden}


RATE_NOUN = {'margin': ('kâr marjı', 'Kâr marjınız'), 'return_rate': ('iade oranı', 'İade oranınız'),
             'avg_order_value': ('ortalama sipariş tutarı', 'Ortalama sipariş tutarınız')}


def is_rate_ranking(sel):
    return sel.state == 'ok' and sel.kind == 'ranking' and sel.answer[0].metric in RATE_NOUN


def is_rate_trend(sel):
    return sel.state == 'ok' and sel.kind == 'trend' and sel.answer[0].metric in RATE_NOUN


def _rate_ranking_lines(sel, request, today, unit):
    """'Kasım'da kâr marjı en yüksek ürününüz Kahve Fincanı: %29,2; 3.480 TL satıştan 1.015 TL kâr.' · zarar
    edenler · tablo. İade oranında: 'Kasım'da iade oranı en yüksek ürününüz Döküm Tava: %15,4; 13 taneden 2'si geri
    geldi.' (parantez içinde rakam yok: eval/answer_rules.py kural 2)"""
    metric, top = sel.answer[0].metric, sel.answer[0]
    side = 'en düşük' if request.get('order') == 'asc' else 'en yüksek'
    group = BREAKDOWN_NOUN.get(request.get('group_by'), BREAKDOWN_NOUN['product'])[1]
    head = f'{_scoped(_when(sel.period, today), sel)} {RATE_NOUN[metric][0]} {side} {group} {top.label}: '
    rows = {row.label: row for row in sel.table.rows if row.products == 1} if sel.table else {}
    row = rows.get(top.label)
    note = [note_line(sel.note, sel, today, unit)] if sel.note is not None else []
    if metric == 'avg_order_value':
        low = min(sel.answer, key=lambda f: (f.value, f.label)) if request.get('order') != 'asc' else max(
            sel.answer, key=lambda f: (f.value, f.label))
        basis = ('tek sipariş geldi' if row.orders == 1 else
                 f'{_count(row.orders)} siparişte {_amount("sales", row.sales, unit)}')
        lines = [f'{head}{_lira_round(top.value, unit)}; {basis}.']
        if row.returned_units:
            lines.append(f'Bu satıştan iadeler düşülünce {_amount("sales", row.sales - row.returned_sales, unit)} kalıyor.')
        if low.label != top.label and sel.ranked_from == len(sel.answer):  # liste kısaysa en düşük listede değildir
            lines.append(f'{"En yüksek" if request.get("order") == "asc" else "En düşük"} {low.label}: '
                         f'{_lira_round(low.value, unit)}.')
        return lines + note + [f'{i}. {f.label} · {_lira_round(f.value, unit)} · {_count(rows[f.label].orders)} sipariş · '
                               f'{_amount("sales", rows[f.label].sales, unit)}{_row_left(rows[f.label], unit)}'
                               for i, f in enumerate(sel.answer, 1) if f.label in rows]
    if metric == 'margin':
        basis = (f'; {_amount("sales", row.sales, unit)} satıştan {_amount("profit", abs(row.profit), unit)} '
                 f'{"zarar" if row.profit < 0 else "kâr"}') if row else ''
        lines = [f'{head}{_percent(top.value).replace("-", "−")}{basis}.']
        losing = [f.label for f in sel.answer if f.value < 0]
        if losing:
            lines.append(f'{" ve ".join(losing[:2]) if len(losing) <= 2 else ", ".join(losing[:3]) + " ve diğerleri"} '
                         f'zarar {"ediyor" if len(losing) == 1 else "ediyor"}: marj{"ı" if len(losing) == 1 else "ları"} '
                         f'eksi.')
        lines += note + (margin_table_lines(sel.table, unit) if sel.table else [])
        return lines
    if metric == 'return_rate' and all(f.value == 0 for f in sel.answer) and request.get('order') != 'asc':
        lines = [f'{_scoped(_when(sel.period, today), sel)} sattıklarınızdan hiç iade gelmedi.']
    elif row is not None:
        lines = [f'{head}{_percent(top.value)}; {_count(row.sold_units)} taneden {possessive(row.returned_units)} '
                 f'geri geldi.']
    else:
        lines = [f'{head}{_percent(top.value)}, hiç iade gelmedi.']
    if sel.too_few:
        one = BREAKDOWN_NOUN[request.get('group_by', 'product')][0]
        lines.append(f'{MIN_RATE_UNITS} adetten az satılan {_count(sel.too_few)} {one} sıraya girmedi: az satışta tek bir '
                     'iade oranı çok yükseltir.')
    if row is not None and row.sold_units < MIN_RATE_UNITS:
        lines.append('Az satılan üründe tek bir iade oranı çok değiştirir; satılan adede de bakın.')
    return lines + note + (return_table_lines(sel.table, unit) if sel.table else [])


def is_profit_comparison(sel):
    return sel.state == 'ok' and sel.kind == 'comparison' and sel.answer[0].metric == 'profit'


def _profit_word(value, unit):
    """'11.855 TL' · zararsa '720 TL zarar'."""
    return _amount('profit', abs(value), unit) + (' zarar' if value < 0 else '')


def _profit_comparison_lines(sel, today, unit):
    """'Kasım'da 11.855 TL kâr ettiniz; Ekim'de 8.215 TL idi, 3.640 TL arttı.' · kârı en çok artan ve düşen ürün ·
    zarar eden ürün · tablo (ürün · önceki · şimdiki · fark)."""
    comp = sel.comparison
    now = period_name(comp.after_period, today)
    old = period_name(comp.before_period, today)  # tabloda kısa ad: "1–8 Kasım"
    before = suffix(old, 'loc')
    if comp.asked_period is not None:  # gün sayısı farklı: cümlede "Kasım'ın aynı günlerinde"
        before = f'{suffix(period_name(comp.asked_period, today), "gen")} aynı günlerinde'
    diff = comp.after - comp.before
    did = 'zarar ettiniz' if comp.after < 0 else 'kâr ettiniz'
    move = ('değişmedi' if abs(diff) < 0.5 else
            f'{_amount("profit", abs(diff), unit)} {"arttı" if diff > 0 else "azaldı"}')
    lines = [f'{_scoped(_when(sel.period, today), sel)} {_amount("profit", abs(comp.after), unit)} {did}; '
             f'{before} {_profit_word(comp.before, unit)} idi, {move}.']
    table = sel.table
    if table is not None:
        top, bottom = table.rows[0], table.rows[-1]
        for row, up in ((top, True), (bottom, False)):
            gap = row.after - row.before
            if (gap > 0) != up or (not up and row is top and len(table.rows) > 1) or abs(gap) < 0.5:
                continue
            lines.append(f'Kârı en çok {"artan" if up else "düşen"} {GROUP_WORD[table.group]} {row.label}: {before} '
                         f'{_profit_word(row.before, unit)}, {suffix(now, "loc")} {_profit_word(row.after, unit)}.')
    if sel.note is not None:
        lines.append(note_line(sel.note, sel, today, unit))
    if table is None:
        return lines
    sign = lambda v: ('+' if v > 0 else '−' if v < 0 else '') + _amount('profit', abs(v), unit)  # noqa: E731
    money = lambda v: ('−' if v < 0 else '') + _amount('profit', abs(v), unit)  # noqa: E731
    return lines + [f'{row.label} · {old} {money(row.before)} · {now} {money(row.after)} · {sign(row.after - row.before)}'
                    for row in table.rows]


def is_profit_trend(sel):
    return sel.state == 'ok' and sel.kind == 'trend' and sel.answer[0].metric == 'profit'


def _profit_trend_lines(sel, today, unit):
    """'Haziran–Kasım'da aylık kârınız 8.215 TL ile 11.855 TL arasında; en yüksek Kasım, en düşük Ekim.' · son ayın
    önceki aya göre hareketi · eksik ve bitmemiş ay · ay satırları (zarar ayı eksi)."""
    known = [f for f in sel.answer if f.value is not None]
    money = lambda v: ('−' if v < 0 else '') + _amount('profit', abs(v), unit)  # noqa: E731
    high = max(known, key=lambda f: (f.value, f.label))
    low = min(known, key=lambda f: (f.value, f.label))
    head = _scoped(_when(sel.period, today), sel)
    losing = all(f.value < 0 for f in known)
    if losing:  # her ay zarar: "en çok zarar" ve "zarar azaldı" diye yaz
        lines = [f'{head} her ay zarar ettiniz: aylık {_amount("profit", abs(high.value), unit)} ile '
                 f'{_amount("profit", abs(low.value), unit)} arasında; en çok zarar {month_name(low.label, today)}.']
    else:
        lines = [f'{head} aylık kârınız {money(low.value)} ile {money(high.value)} arasında; '
                 f'en yüksek {month_name(high.label, today)}, en düşük {month_name(low.label, today)}.']
    if len(known) > 1:
        last, before = known[-1], known[-2]
        gap = last.value - before.value
        if abs(gap) < 0.5:
            move = 'aynı kaldı'
        elif losing and before.value < 0:
            move = f'zarar {_amount("profit", abs(gap), unit)} ' + ('azaldı' if gap > 0 else 'arttı')
        else:
            move = f'{_amount("profit", abs(gap), unit)} ' + ('arttı' if gap > 0 else 'azaldı')
        lines.append(f'{suffix(month_name(last.label, today), "loc")} {_profit_word(last.value, unit)}; '
                     f'{suffix(month_name(before.label, today), "loc")} {_profit_word(before.value, unit)} idi, {move}.')
    tail = []
    note = sel.note if sel.note is not None and sel.note.type == 'missing_months' else None
    if note and note.months:
        tail.append(f'{months_text(note.months, today)} için dosyada kayıt yok')
    if sel.unfinished_month is not None:
        tail.append(f'{month_name(sel.unfinished_month, today)} henüz {date.fromisoformat(sel.file.end).day} günlük, '
                    f'listede yok')
    if tail:
        lines.append(_cap('; '.join(tail)) + '.')
    return lines + [f'{MONTH_NAMES[int(f.label[5:]) - 1]} · ' + ('kayıt yok' if f.value is None else money(f.value))
                    for f in sel.answer]


def is_rate_changes(sel):
    return sel.state == 'ok' and sel.kind == 'comparison' and sel.table is not None and sel.table.type == 'rate_changes'


def _rate_changes_lines(sel, today, unit):
    """'Kasım'da kâr marjı Ekim'e göre 2 kategoride arttı, 2 kategoride düştü.' · genel oran · en çok artan · en çok
    düşen (satırda en fazla 3 rakam, parantezsiz: eval/answer_rules.py) · tablo (grup · önceki · şimdiki · fark)."""
    table, comp = sel.table, sel.comparison
    noun, word = RATE_NOUN[table.metric][0], GROUP_WORD[table.group]
    amounts = table.metric == 'avg_order_value'
    pct = lambda v: _lira_round(v, unit) if amounts else _percent(v).replace('-', '−')  # noqa: E731
    gap = lambda row: (_lira_round(abs(row.after - row.before), unit) if amounts  # noqa: E731
                       else f'{_points(row.after - row.before)} puan')
    now, old = period_name(comp.after_period, today), period_name(comp.before_period, today)
    mine = {'margin': 'kâr marjınız', 'return_rate': 'iade oranınız',
            'avg_order_value': 'ortalama sipariş tutarınız'}[table.metric]
    overall = f'Bütün {word}lerde {mine} {pct(comp.after)}; {suffix(old, "loc")} {pct(comp.before)} idi.'
    moved = lambda row: row.after - row.before  # noqa: E731
    def detail(row, up):
        return (f'{_cap(_mover(table.metric, up, word))} {row.label}: {suffix(old, "loc")} {pct(row.before)}, '
                f'{suffix(now, "loc")} {pct(row.after)}; {gap(row)} {"arttı" if up else "düştü"}.')
    head = f'{_cap(suffix(now, "loc"))} {noun} {suffix(old, "dat")} göre'
    if table.only is not None:  # tek yön sorusu: "marjı düşen kategoriler"
        up = table.only == 'rise'
        count, verb = (table.rose, 'arttı') if up else (table.fell, 'düştü')
        if count == 0:
            other = table.fell if up else table.rose
            if other:
                lines = [f'{head} hiçbir {word}de {"artmadı" if up else "düşmedi"}; {_count(other)} {word}de '
                         f'{"düştü" if up else "arttı"}.', overall]
            else:
                lines = [f'{head} hiçbir {word}de değişmedi.', overall]
        else:
            names = [row.label for row in table.rows]
            listed = _joined(names) if count <= 3 else ', '.join(names[:3]) + ' ve diğerleri'
            lines = [f'{head} {_count(count)} {word}de {verb}: {listed}.', overall, detail(table.rows[0], up)]
    else:
        counts = [f'{_count(n)} {word}de {verb}' for n, verb in ((table.rose, 'arttı'), (table.fell, 'düştü')) if n]
        counts = ', '.join(counts) if counts else f'hiçbir {word}de değişmedi'
        lines = [f'{head} {counts}.', overall]
        top, bottom = table.rows[0], table.rows[-1]
        for row, up in ((top, True), (bottom, False)):
            if (moved(row) > 0) != up or moved(row) == 0 or (not up and row is top):
                continue
            lines.append(detail(row, up))
    if sel.note is not None:
        lines.append(note_line(sel.note, sel, today, unit))
    return lines + [f'{row.label} · {old} {pct(row.before)} · {now} {pct(row.after)} · '
                    f'{"+" if moved(row) > 0 else "−" if moved(row) < 0 else ""}{gap(row)}'
                    for row in table.rows]


def _rate_trend_lines(sel, today, unit):
    """'Kâr marjınız Haziran–Kasım arasında %13,5 ile %15,6 arasında; en yüksek Temmuz.' · son ayın önceki aya göre
    hareketi · eksik ay · ay satırları."""
    metric = sel.answer[0].metric
    known = [f for f in sel.answer if f.value is not None]
    amounts = metric == 'avg_order_value'
    pct = lambda v: _lira_round(v, unit) if amounts else _percent(v).replace('-', '−')  # noqa: E731
    high = max(known, key=lambda f: f.value)
    low = min(known, key=lambda f: f.value)
    lines = [f'{RATE_NOUN[metric][1]} {_scoped(_when(sel.period, today), sel)} {pct(low.value)} ile {pct(high.value)} arasında; '
             f'en yüksek {month_name(high.label, today)}, en düşük {month_name(low.label, today)}.']
    last, before = known[-1], known[-2]
    if not significant(metric, before.value, last.value) if amounts else abs(last.value - before.value) < RATE_SAME:
        move = 'hemen hemen aynı'
    else:
        move = 'yükseldi' if last.value > before.value else 'düştü'
    lines.append(f'{suffix(month_name(last.label, today), "loc")} {pct(last.value)}; '
                 f'{suffix(month_name(before.label, today), "loc")} {pct(before.value)} idi, {move}.')
    if sel.note is not None:
        lines.append(note_line(sel.note, sel, today, unit))
    lines += _unfinished_line(sel, today)
    lines += [f'{MONTH_NAMES[int(f.label[5:]) - 1]} · ' + ('kayıt yok' if f.value is None else pct(f.value))
              for f in sel.answer]
    return lines


def write(sel, item, today, unit='TL'):
    """{'text', 'buttons', 'hidden'}: kullanıcının gördüğü metin, düğme yazıları, ayrıntıya giden not satırları."""
    if sel.state in ('outside_file', 'no_records'):
        lines = _empty_lines(sel, today)
    elif sel.state == 'insufficient_data':
        lines = _gap_lines(sel, item, today, unit)
    elif is_day_answer(sel):
        lines = _day_lines(sel, today, unit)
    elif is_new_total(sel):
        lines = _period_lines(sel, today, unit)
    elif is_rate_changes(sel):
        lines = _rate_changes_lines(sel, today, unit)
    elif is_return_rate_change(sel):
        lines = _return_rate_change_lines(sel, today, unit)
    elif is_returns_change(sel):
        request = item['request']
        lines = _returns_change_lines(sel, today, unit,
                                      request.get('only') if request.get('sort_by') == 'change' else None)
    elif is_returns_trend(sel):
        lines = _returns_trend_lines(sel, today, unit)
    elif is_returns_ranking(sel):
        lines = _returns_ranking_lines(sel, item['request'], today, unit)
    elif is_ratio_answer(sel):
        lines = (_ratio_comparison_lines if sel.kind == 'comparison' else _ratio_lines)(sel, today, unit)
    elif is_changes(sel):
        lines = _changes_lines(sel, today, unit)
    elif is_money(sel):
        lines = _money_lines(sel, today, unit)
    elif is_new_profit(sel):
        lines = _profit_lines(sel, today, unit)
    elif is_returns_count(sel):
        lines = _returns_count_lines(sel, today, unit)
    elif is_new_rate(sel):
        lines = _rate_lines(sel, today, unit)
    elif is_money_series(sel):
        lines = _money_series_lines(sel, item['request'], today, unit)
    elif is_rate_ranking(sel):
        lines = _rate_ranking_lines(sel, item['request'], today, unit)
    elif is_rate_trend(sel):
        lines = _rate_trend_lines(sel, today, unit)
    elif is_profit_trend(sel):
        lines = _profit_trend_lines(sel, today, unit)
    elif is_new_trend(sel):
        lines = _trend_lines(sel, today, unit)
    elif is_breakdown(sel):
        lines = _breakdown_lines(sel, today, unit)
    elif is_new_ranking(sel):
        lines = _ranking_lines(sel, item['request'], today, unit)
    elif is_profit_ranking(sel):
        lines = _profit_ranking_lines(sel, item['request'], today, unit)
    elif is_profit_comparison(sel):
        lines = _profit_comparison_lines(sel, today, unit)
    elif is_new_comparison(sel):
        lines = _comparison_lines(sel, today, unit)
    else:
        lines = _answer_lines(sel, item['request'], today, unit)
        lines += [line for line in (_comparison_line(sel, today, unit),
                                    sel.note and note_line(sel.note, sel, today, unit)) if line]
    cautions = caution_lines(sel, unit)  # metnin sonuna, tablo satırlarının önüne
    if cautions:
        at = next((i for i, line in enumerate(lines) if ' · ' in line), len(lines))
        lines = lines[:at] + cautions + lines[at:]
    sales_day = _sales_day_line(sel, today) if sel.sales_day_differs else None
    if sales_day:
        at = next((i for i, line in enumerate(lines) if ' · ' in line), len(lines))
        if at < MAX_LINES:
            lines, sales_day = [*lines[:at], sales_day, *lines[at:]], None  # sığmazsa ayrıntıya
    margin = (is_ratio_answer(sel) or is_rate_ranking(sel) or is_rate_trend(sel) or is_rate_changes(sel)
              or is_breakdown(sel)) and sel.answer[0].metric == 'margin'
    hidden = [note_line(note, sel, today, unit) for note in sel.hidden_notes
              if not ((is_new_profit(sel) or margin) and note.type == 'loss')]  # kâr cevabı zararları metinde yazdı
    if is_new_profit(sel) or margin:
        hidden.append(PROFIT_SOURCE)
    if margin:
        hidden.append(MARGIN_BASIS)
    if is_money(sel) and sel.scope:
        hidden.append('Ürüne bağlı tutar; mağazanın geneline kesilenler (hizmet bedeli, reklam, ceza, stopaj) buna '
                      'dahil değil.')
    if sel.state == 'ok' and sel.answer and sel.answer[0].metric in MONEY_METRICS:
        if sales_day:
            hidden.append(sales_day)
        hidden.append(BASIS_LINE)
    if is_payout_ranking(sel):
        notes = [*([PAYOUT_NEGATIVE] if sel.table.rows[-1].amount < 0 else []), *([PAYOUT_ESTIMATE] if sel.estimated else [])]
        if item['request'].get('group_by') == 'category':
            notes = [note.replace('yazan üründe', 'yazan kategoride').replace('üründen zarar', 'kategoriden zarar')
                     .replace('Ürün rakamları', 'Kategori rakamları') for note in notes]
        hidden = notes + hidden
    return {'text': '\n'.join(lines), **_button_fields(sel.buttons, sel, today),
            'hidden': hidden}
