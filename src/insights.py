"""İçgörü paketi: hesaplanmış bir query sonucunun yanında 'öne çıkan' kısa gerçekler üretir.

İlke: içgörü de Python'da hesaplanır. Model (P3b) yalnızca hazır içgörüler arasından seçip cümle kurar;
sayı bekçisi özetteki rakamları sonuç ve içgörülerin 'numbers' listesiyle karşılaştırır.

Kurallar:
- Sebep söylenmez, yalnızca aritmetik: "artışın %74,0 payı Ev Tekstili'nden geliyor" bir toplama sonucudur.
- Her içgörünün bir eşiği var; eşiğin altında içgörü üretilmez (önemsiz şeyi söylemek profesyonel durmaz).
- Hesap mevcut query fonksiyonlarıyla yapılır; böylece içgörüdeki rakam cevaptaki rakamla aynı yoldan gelir.
- İade kuralı veya özel sipariş biçimi varsa grup ve ay hesapları cevapla tutarsız olabilir; içgörü üretilmez.

Bir içgörü: {'kind', 'score', 'text', 'numbers'}. score 0-1 arası önem; numbers metindeki rakamlar (Türkçe biçim).
"""
from calendar import monthrange
from datetime import date

from .importing import order_options
from .period_comparison import METRICS as COMPARISON_READERS
from .query_breakdown import grouped_compare_answer
from .query_rank import GROUPS, _formatter
from .query_trend import MONTH_NAMES, trend_answer

# Gruplara bölünebilen (toplanabilir) ölçüler. Sipariş sayısı gruplara bölünmez: bir sipariş birden fazla
# kategoride ürün içerebilir. Oranlar (marj, iade oranı) toplanmaz.
ADDITIVE = ('sales', 'profit', 'units')
TOOLS = {'sales': 'get_total_sales', 'profit': 'get_net_profit', 'units': 'get_units_sold',
         'orders': 'get_order_count'}
# Türkçe ekler tahmin edilmez; her ölçü ve grup için hazır yazılır.
CHANGE_SUBJECT = {'sales': 'Satıştaki', 'profit': 'Kârdaki', 'units': 'Satılan adetteki'}
METRIC_LOCATIVE = {'sales': 'satışta', 'profit': 'kârda', 'units': 'satılan adette', 'orders': 'sipariş sayısında'}
METRIC_GENITIVE = {'sales': 'satışın', 'units': 'satılan adedin'}
# grup → (yalın, belirtme/iyelik '“X” kategorisi', çıkma '“X” kategorisinden', çıkma yalın 'bir kategoriden')
GROUP_FORMS = {'product': ('ürün', 'ürünü', 'ürününden', 'üründen'),
               'category': ('kategori', 'kategorisi', 'kategorisinden', 'kategoriden'),
               'region': ('bölge', 'bölgesi', 'bölgesinden', 'bölgeden')}

# Eşikler. Birlikte okuma turunda ayarlanacak; değiştirirken testleri de güncelle.
MIN_CHANGE_PERCENT = 10.0     # değişimin kaynağı: toplam değişim en az bu kadar olmalı
MIN_DRIVER_SHARE = 30.0       # en büyük katkı, toplam değişimin en az bu payı olmalı
MIN_OPPOSITE_SHARE = 20.0     # ters yönde giden grup, toplam değişimin en az bu büyüklüğünde olmalı
MIN_RANK_MONTHS = 4           # dönem sırası: dosyada en az bu kadar tam ay olmalı
MIN_GROUPS = 5                # yoğunlaşma: en az bu kadar grup
SINGLE_SHARE = 35.0           # tek grup bağımlılığı
TOP3_SHARE = 50.0             # ilk 3 grubun payı
SHOWN = 2                     # şablon cevapta gösterilen en fazla içgörü


def build_insights(item, path, config, *, file_period=None, returns_rule=None):
    """Bir run_tool_calls sonucu için önem sırasına dizilmiş içgörü listesi. Uygun içgörü yoksa []."""
    answer = item.get('answer') or {}
    if answer.get('status') != 'ok' or returns_rule is not None or any(order_options(config).values()):
        return []
    insights = []
    # Tek bir dönem toplamı (sıralama, trend, kırılım veya gruplu karşılaştırma değil).
    total = not item.get('group_by') and not any(answer.get(key) for key in ('rankings', 'series', 'tables',
                                                                            'comparisons'))
    if total and 'comparison' in item:
        insights += change_drivers(item, path, config)
    if total and file_period is not None:
        insights += period_rank(item, path, config, file_period)
    if answer.get('rankings'):
        insights += concentration(answer['rankings'])
    return sorted(insights, key=lambda insight: -insight['score'])


def insight_lines(insights, limit=SHOWN):
    """Şablon cevabın altına eklenecek 'Öne çıkanlar' bölümü."""
    if not insights:
        return ''
    return '\n'.join(['Öne çıkanlar:'] + [f"• {insight['text']}" for insight in insights[:limit]])


def _percent(value):
    """İçgörü cümlelerinde yüzde tek ondalıkla: 91,4."""
    return f'{value:.1f}'.replace('.', ',')


def _unit(code):
    return 'TL' if code == 'TRY' else str(code)


def _insight(kind, score, text, numbers):
    return {'kind': kind, 'score': round(score, 3), 'text': text, 'numbers': list(numbers)}


def _group_field(config, group_by):
    return next((name for name in GROUPS[group_by][0] if name in config.mapping), None)


# --- 1. Değişimin kaynağı -------------------------------------------------------------------------------------

def change_drivers(item, path, config):
    """İki dönem arasındaki toplam değişime en çok katkı yapan grup ve (varsa) ters yönde giden grup."""
    metric, comparison = item['metric'], item['comparison']
    if metric not in ADDITIVE or comparison.get('status') != 'ok':
        return []
    period, previous = item['period'], item['compare_to']
    for group_by in ('category', 'product'):
        if _group_field(config, group_by) is None:
            continue
        grouped = grouped_compare_answer(path, config, {'start': period['start'], 'end': period['end']},
                                         {'start': previous['start'], 'end': previous['end']}, metric, group_by,
                                         limit=10_000, sort_by='change')
        tables = {_unit(table['unit']): table['rows'] for table in grouped.get('comparisons', [])}
        # Tek kategorili dosyada (veya kategori filtresinde) kategori kırılımı bir şey söylemez: ürüne geç.
        if grouped.get('status') == 'ok' and any(len(rows) >= 2 for rows in tables.values()):
            break
    else:
        return []

    insights = []
    for row in comparison['rows']:
        unit, total = _unit(row['unit']), row['difference']
        rows = [r for r in tables.get(unit, ()) if r.get('difference') is not None]
        if not total or row['percent'] is None or abs(row['percent']) < MIN_CHANGE_PERCENT or len(rows) < 2:
            continue
        fmt = _formatter(metric, unit)
        rising = total > 0
        same = [r for r in rows if (r['difference'] > 0) == rising and r['difference']]
        if not same:
            continue
        driver = max(same, key=lambda r: abs(r['difference']))
        share = driver['difference'] / total * 100
        subject = f"{CHANGE_SUBJECT[metric]} {'artış' if rising else 'düşüş'}"
        amount = fmt(abs(driver['difference']))
        _, named, named_from, _ = GROUP_FORMS[group_by]
        signed = _signed(driver['difference'], amount)
        if MIN_DRIVER_SHARE <= share <= 100:
            text = (f"{subject}{'ın' if rising else 'ün'} %{_percent(share)} payı “{driver['label']}” {named_from} "
                    f"geliyor ({signed}).")
            numbers = [_percent(share), amount]
        elif share > 100:  # diğer gruplar ters yönde gitmiş; pay %100'ü aşar, yüzde yerine tutar söylenir
            text = f"{subject} en çok “{driver['label']}” {named_from} geldi ({signed})."
            numbers = [amount]
        else:
            continue
        insights.append(_insight('change_driver', 0.5 + min(share, 100) / 200, text, numbers))

        opposite = [r for r in rows if (r['difference'] < 0) == rising and r['difference']]
        if opposite:
            against = max(opposite, key=lambda r: abs(r['difference']))
            if abs(against['difference']) / abs(total) * 100 >= MIN_OPPOSITE_SHARE:
                against_amount = fmt(abs(against['difference']))
                verb = 'azaldı' if rising else 'arttı'
                text = f"Buna karşılık “{against['label']}” {named} {against_amount} {verb}."
                insights.append(_insight('opposite_mover', 0.55, text, [against_amount]))
    return insights


def _signed(value, formatted):
    return ('+' if value > 0 else '−') + formatted


# --- 2. Dönemin dosyadaki sırası ------------------------------------------------------------------------------

def _single_month(period):
    """Dönem tam bir takvim ayıysa (yıl, ay); değilse None."""
    start, end = date.fromisoformat(period['start']), date.fromisoformat(period['end'])
    if start.day != 1 or (start.year, start.month) != (end.year, end.month):
        return None
    return (start.year, start.month) if end.day == monthrange(end.year, end.month)[1] else None


def period_rank(item, path, config, file_period):
    """Tam bir ay soruldu ve dosyada yeterince tam ay var: bu ay dosyadaki en yüksek / en düşük aylardan mı?"""
    metric = item['metric']
    month = _single_month(item['period'])
    if metric not in TOOLS or month is None:
        return []
    values = COMPARISON_READERS[TOOLS[metric]][1](item['answer'])
    trend = trend_answer(path, config, {'start': file_period['start'], 'end': file_period['end']}, metric)
    if trend.get('status') != 'ok':
        return []
    key = f'{month[0]}-{month[1]:02d}'
    insights = []
    for series in trend['series']:
        full = [row for row in series['rows'] if not row['partial'] and not row['no_records']]
        current = next((row for row in full if row['month'] == key), None)
        if current is None or len(full) < MIN_RANK_MONTHS:
            continue
        # Trend ile cevabın aynı rakamı verdiğinden emin ol; değilse (farklı kural/biçim) sessizce atla.
        unit = series['unit']
        answer_value = values.get(unit, values.get('TRY' if unit == 'TL' else unit))
        if answer_value is None and len(values) == 1 and metric in ('units', 'orders'):
            answer_value = next(iter(values.values()))
        if answer_value is None or abs(answer_value - current['value']) > 0.005:
            continue
        ordered = sorted(full, key=lambda row: -row['value'])
        rank = ordered.index(current) + 1
        count = len(full)
        places = {1: ('en yüksek ay', 0.9), count: ('en düşük ay', 0.85)}
        if count >= 6:  # az ayda "2. sırada" neredeyse her ay için doğru olur; söylemeye değmez
            places.update({2: ('2. sırada', 0.7), count - 1: ('sondan 2. sırada', 0.65)})
        place = places.get(rank)
        if place is None:  # ortalarda bir ay: söylenecek bir şey yok
            continue
        name = f'{MONTH_NAMES[month[1] - 1]} {month[0]}'
        text = f'{name}, dosyadaki {count} tam ay içinde {METRIC_LOCATIVE[metric]} {place[0]}.'
        numbers = [str(month[0]), str(count)] + (['2'] if '2.' in place[0] else [])
        insights.append(_insight('period_rank', place[1], text, numbers))
    return insights


# --- 3. Yoğunlaşma -------------------------------------------------------------------------------------------

def concentration(rankings):
    """Sıralamada satışın birkaç grupta toplanması: tek grup bağımlılığı veya ilk 3 grubun payı."""
    insights = []
    for ranking in rankings:
        rows = ranking['rows']
        if (ranking['metric'] not in ('sales', 'units') or ranking['order'] != 'desc' or ranking.get('only')
                or ranking['total'] <= 0 or ranking['total_groups'] < MIN_GROUPS or not rows
                or rows[0].get('share_percent') is None):
            continue
        group_word, _, _, plain_from = GROUP_FORMS[ranking['group_by']]
        metric_word = METRIC_GENITIVE[ranking['metric']]
        top = rows[0]
        if top['share_percent'] >= SINGLE_SHARE:
            share = _percent(top['share_percent'])
            text = f"Toplam {metric_word} %{share} payı tek bir {plain_from} geliyor: “{top['label']}”."
            insights.append(_insight('single_dependence', 0.6 + top['share_percent'] / 250, text, [share]))
        elif len(rows) > 3 and ranking['total_groups'] > 5:
            # Liste 3 satırsa ranked_answer zaten "listelenen 3 ... payı" diyor; tekrar etme.
            top3 = sum(row['share_percent'] for row in rows[:3])
            if top3 >= TOP3_SHARE:
                share = _percent(top3)
                text = (f"İlk 3 {group_word}, {ranking['total_groups']} {group_word} içinde toplam {metric_word} "
                        f"%{share} payını oluşturuyor.")
                insights.append(_insight('top3_share', 0.5 + top3 / 400, text, ['3', str(ranking['total_groups']), share]))
    return insights
