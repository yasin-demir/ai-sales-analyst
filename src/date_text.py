"""Kullanıcıya giden tarih yazıları. Program içinde tarih yıl-ay-gün (2026-03-14) kalır, çünkü öyle doğru sıralanır;
ekrana giderken buradan geçer: cümlede '14 Mart 2026', tablo hücresinde '14.03.2026'.

Bu modül paketteki başka modülleri içe aktarmaz; böylece her yerden döngüsüz kullanılabilir.
"""
from calendar import monthrange
from datetime import date, datetime

MONTH_NAMES = ('Ocak', 'Şubat', 'Mart', 'Nisan', 'Mayıs', 'Haziran',
               'Temmuz', 'Ağustos', 'Eylül', 'Ekim', 'Kasım', 'Aralık')


def _day(value):
    if isinstance(value, datetime):
        return value.date()
    return date.fromisoformat(str(value)[:10]) if isinstance(value, str) else value


def month_runs(months):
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


def joined(names):
    return ', '.join(names[:-1]) + ' ve ' + names[-1] if len(names) > 1 else names[0]


def day_words(value):
    """Cümle içindeki gün: '14 Mart 2026'."""
    day = _day(value)
    return f'{day.day} {MONTH_NAMES[day.month - 1]} {day.year}'


def period_words(start, end):
    """'Kasım 2026', 'Ocak – Aralık 2025', '8 Aralık 2026', '1 Haziran 2026 – 30 Kasım 2026'."""
    start, end = _day(start), _day(end)
    if start == end:
        return day_words(start)
    if start.day == 1 and end.day == monthrange(end.year, end.month)[1]:
        months, year, month = [], start.year, start.month
        while (year, month) <= (end.year, end.month):
            months.append(f'{year}-{month:02d}')
            year, month = (year + 1, 1) if month == 12 else (year, month + 1)
        return joined(month_runs(months))
    return f'{day_words(start)} – {day_words(end)}'


def table_date(value):
    """Tablo hücresindeki gün: '14.03.2026'. Boş değer '—' olur."""
    if value is None or value == '':
        return '—'
    return _day(value).strftime('%d.%m.%Y')
