"""Ekstrenin son günleri: sipariş ekstreye birkaç gün sonra geçer, o günlerin satışı eksik olabilir (22 Aralık 2026).

Gerçek bir 2026 ekstresinde siparişlerin yüzde 87,5'i 7 gün içinde ekstreye geçti. Sorulan dönem ekstrenin son
LATE_DAYS gününe değiyorsa cevap bunu söyler:
  sayı ve tutar   son cümle olarak ayrı satır (metin zaten 4 satırsa ilk satırın sonuna)
                  tek günün hükmü de kesin değil: "Şimdilik zayıf bir gün"; iyi gün iyi kalır, rakam yalnızca artar
  kıyas           ilk satırın sonuna: hükmün hemen yanında; hangi tarafın eksik olduğuna göre fark azalır ya da büyür
  diğerleri       (sıralama, dağılım, aylık gidiş, oran) yalnızca ayrıntıya
  sipariş yok     son günlerde ya da ekstre bittikten sonra: "kayıt yok, başka dosya yükleyin" yerine siparişin henüz
                  geçmemiş olabileceği; bitiş günü son siparişin değil ekstrenin son günü
Bakılan, sorulan dönemdir; cevabın yazdığı dönem son siparişin gününde biter ve gerçek bir ekstrede o gün ekstrenin
sonundan 10 güne kadar geride kalabiliyor: "bu ay" 1–5 Aralık yazılsa da eksik günler sorulan ayın içindedir.
Para ölçüleri ve iade sayısı işlem gününe göre sayılır; onlarda eksik gün yoktur.
"""
from datetime import date, timedelta

from .answer_writer import MAX_LINES, NORMAL_DAY, WEAK_DAY, _joined, period_name, significant, suffix
from .date_text import day_words

LATE_DAYS = 7
TOTAL_METRICS = ('sales', 'orders', 'units')
SALES_METRICS = (*TOTAL_METRICS, 'return_rate', 'avg_order_value')


def late_span(period, statement_end):
    """Dönemin, ekstrenin son LATE_DAYS gününe düşen kısmı; değmiyorsa None. Tarihler ISO metni."""
    first = (date.fromisoformat(statement_end) - timedelta(days=LATE_DAYS - 1)).isoformat()
    start, end = max(period['start'], first), min(period['end'], statement_end)
    return {'start': start, 'end': end} if start <= end else None


def _orders_line(span, today, ending=''):
    return f'{period_name(span, today)} siparişlerinin bir kısmı ekstrenize henüz geçmemiş olabilir{ending}.'


def _span(span):
    return {'start': span.start, 'end': span.end}


def _comparison_ending(sel, after_late, before_late):
    """Yalnızca bir taraf eksikse o taraf artacak: fark azalır ya da büyür. Yön belli değilse rakamlar değişebilir."""
    comp = sel.comparison
    if sel.direction is not None and sel.others is None:  # tek yönlü liste: hüküm toplamı değil listeyi anlatır
        more = sel.direction == 'rise' if sel.movers else None
    else:
        more = comp.after > comp.before if significant(comp.metric, comp.before, comp.after) else None
    if more is None or bool(after_late) == bool(before_late):  # ikisi de değilse: eksik günler kıyaslanan günlerden sonra
        return 'bu rakamlar değişebilir'
    return 'aradaki fark büyüyebilir' if more == bool(after_late) else 'aradaki fark azalabilir'


def empty_text(period, statement_end, today, filtered=False, returns=False):
    """Siparişi olmayan dönem için cevap; dönem ekstrenin son günlerinden önceyse None (eski cevap kalır)."""
    name = period_name(period, today)
    if returns and period['start'] > statement_end:
        return (f'{name} için kaydınız yok: ekstreniz {suffix(day_words(statement_end), "loc")} bitiyor.\n'
                f'{name} iadelerini görmek için yeni ekstre yükleyin.')
    if returns:  # ekstrenin içindeki gün iadede hep bilinir
        return None
    if period['start'] > statement_end:
        return (f'{name} için kaydınız yok: ekstreniz {suffix(day_words(statement_end), "loc")} bitiyor.\n'
                'Birkaç gün sonra yeni ekstre yükleyin; siparişler ekstreye birkaç gün sonra geçer.')
    if late_span(period, statement_end) is None:
        return None
    when = 'o gün' if period['start'] == period['end'] else 'o günlerde'
    return (f'{name} için ekstrenizde {"bu seçimle " if filtered else ""}henüz sipariş yok.\n'
            f'Siparişler ekstreye birkaç gün sonra geçer; {when} satış yaptıysanız birkaç gün sonra yeni ekstre '
            'yükleyin.')


def empty_answer(results, v2_results, statement_end, today):
    """Bütün sonuçlar aynı dönemin satış (ya da iade) ölçüleriyse ve hiçbirinde kayıt yoksa empty_text; değilse None."""
    returns = all(item['metric'] == 'returns' for item in results)
    if not v2_results or any(not v2 or v2['state'] not in ('outside_file', 'no_records') or not v2['coverage']
                             or not (returns or item['metric'] in SALES_METRICS) for item, v2 in zip(results, v2_results)):
        return None
    periods = {(v2['coverage']['requested']['start'], v2['coverage']['requested']['end']) for v2 in v2_results}
    if len(periods) != 1:
        return None
    start, end = periods.pop()
    return empty_text({'start': start, 'end': end}, statement_end, today,
                      any(item.get('filters') for item in results), returns)


def _empty_side(item, sel, statement_end):
    """Yapılamayan kıyasın, bütünüyle ekstrenin son günlerinde kalan boş tarafı; öyle bir taraf yoksa None."""
    if sel.state != 'insufficient_data':
        return None
    for side in (item.get('period'), item.get('compare_to')):
        if side and (side['start'], side['end']) != (sel.period.start, sel.period.end):
            late = late_span(side, statement_end)
            if late and late['start'] == side['start']:
                return side
    return None


def add_warning(written, sel, item, statement_end, today):
    """write() çıktısına uyarıyı ekle; dönem son günlere değmiyorsa aynısını döndür."""
    if sel.state not in ('ok', 'insufficient_data') or sel.answer[0].metric not in SALES_METRICS:
        return written
    lines = written['text'].split('\n')
    empty = _empty_side(item, sel, statement_end)
    if empty:  # "bazı aylar için kayıt yok" yerine hangi günün siparişinin henüz geçmediği
        reason, advice = empty_text(empty, statement_end, today, bool(item.get('filters'))).split('\n')
        lines = [f'Bu karşılaştırmayı yapamıyorum: {reason}', *lines[1:-1], advice]
        written = {**written, 'text': '\n'.join(lines)}
    if sel.state == 'ok' and sel.answer[0].metric in TOTAL_METRICS and sel.kind == 'comparison':
        after = late_span(_span(sel.comparison.after_period), statement_end)
        before = late_span(_span(sel.comparison.before_period), statement_end)
        if not (after or before or late_span(item['period'], statement_end)):
            return written
        lines[0] += (' Son günlerin siparişleri ekstrenize henüz tam geçmemiş olabilir; '
                     f'{_comparison_ending(sel, after, before)}.')
        return {**written, 'text': '\n'.join(lines)}
    monthly = sel.kind in ('trend', 'breakdown')  # bunlarda yalnızca listelenen tam aylar
    late = late_span(_span(sel.period) if monthly else item['period'], statement_end)
    if late is None:
        return written
    if sel.state == 'ok' and sel.answer[0].metric in TOTAL_METRICS and sel.kind in ('count', 'total'):
        lines = [f'Şimdilik {text[0].lower()}{text[1:]}' if text.startswith((WEAK_DAY, NORMAL_DAY)) else text
                 for text in lines]
        line = _orders_line(late, today, '; bu rakam artabilir')
        at = next((i for i, text in enumerate(lines) if ' · ' in text), len(lines))  # tablo satırlarının önüne
        if at < MAX_LINES:
            lines.insert(at, line)
        else:
            lines[0] += ' ' + line
        return {**written, 'text': '\n'.join(lines)}
    return {**written, 'hidden': [*written['hidden'], _orders_line(late, today)]}


def plain_warning(results, statement_end, today, ending='bu rakamlar değişebilir'):
    """Tek soruda birden çok rakam için cümle; hiçbir sonuç son günlere değmiyorsa None."""
    spans = [late_span(period, statement_end) for item in results
             if item['metric'] in SALES_METRICS and item['answer'].get('status') == 'ok'
             for period in (item.get('period'), item.get('compare_to')) if period]
    spans = [span for span in spans if span]
    if not spans:
        return None
    whole = {'start': min(s['start'] for s in spans), 'end': max(s['end'] for s in spans)}
    return _orders_line(whole, today, f'; {ending}')


def options_warning(options, statement_end, today):
    """Dönemsiz sorunun seçenekleri için tek cümle: hangi seçeneklerin rakamı artabilir; hiçbiri değilse None."""
    late = [(option['label'].lower(), span) for option in options if option['metric'] in TOTAL_METRICS
            and (span := late_span(option['span'], statement_end))]
    if not late:
        return None
    whole = {'start': min(span['start'] for _, span in late), 'end': max(span['end'] for _, span in late)}
    return _orders_line(whole, today, f'; {_joined([label for label, _ in late])} '
                                      f'{"rakamı" if len(late) == 1 else "rakamları"} artabilir')
