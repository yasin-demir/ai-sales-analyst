"""query yolunun cevabından v2 zarfını (AnswerResponse) üret: her sonucun durumu, kapsamı ve zarf durumu.

Durum metinden tahmin edilmez; veriden hesaplanır:
  - dosyanın tarih aralığı ve kaydı olan aylar (filtresiz dosya),
  - dönemdeki kayıt sayısı (filtre uygulanmış; run_tool_calls 'records_in_period' olarak yazar),
  - hesabın gerektirdiği sütunun eşlenip eşlenmediği,
  - run_tool_calls'un kendi verdiği nedenler ('unsupported': order_format, not_implemented).

Sıra (contracts_v2): unsupported > outside_file > no_records > insufficient_data > ok.
Bu modül şimdilik ek bilgidir: kullanıcıya giden metni değiştirmez.
"""
from datetime import date

from pydantic import ValidationError

from .contracts_v2 import AnswerResponse, envelope_status

# Hesabın gerektirdiği alan: (eşleme adlarından biri, ya da dosya ayarı). returns/return_rate burada yok: iade
# kuralı ayrı bir ayardır ve hesap fonksiyonu kendisi denetler.
_METRIC_NEEDS = {'profit': ('profit',), 'margin': ('profit',), 'units': ('quantity',),
                 'orders': ('order_id',), 'avg_order_value': ('order_id',)}
_GROUP_NEEDS = {'product': ('product', 'product_id'), 'category': ('category',), 'region': ('region',)}


def months_between(start, end):
    result, year, month = [], start.year, start.month
    while (year, month) <= (end.year, end.month):
        result.append(f'{year}-{month:02d}')
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return result


def coverage(span, file_first, file_last, record_months):
    """İstenen dönemin dosyayla ilişkisi. Dosya dışı aylar ile dosya içindeki kayıtsız aylar ayrı listelerde."""
    start, end = date.fromisoformat(span['start']), date.fromisoformat(span['end'])
    inside_file = set(months_between(file_first, file_last))
    requested = months_between(start, end)
    return {
        'requested': {'start': start.isoformat(), 'end': end.isoformat()},
        'file': {'start': file_first.isoformat(), 'end': file_last.isoformat()},
        'overlaps_file': start <= file_last and end >= file_first,
        'clipped_to_file': start < file_first or end > file_last,
        'months_outside_file': [m for m in requested if m not in inside_file],
        'months_without_records': ([m for m in requested if m in inside_file and m not in record_months]
                                   if start <= file_last and end >= file_first else []),
    }


def missing_field(request, config):
    """Hesap için gereken sütun eşlenmemişse True. Kâr, gider ayarlarından da hesaplanabilir; sipariş, ayardan."""
    mapping = config.mapping
    needs = list(_METRIC_NEEDS.get(request['metric'], ()))
    if needs == ['profit'] and getattr(config, 'contribution', None):
        needs = []
    if needs == ['order_id'] and getattr(config, 'orders', None):
        needs = []
    if needs and not any(name in mapping for name in needs):
        return True
    for key in ('group_by', 'breakdown'):
        group = request.get(key)
        if group in _GROUP_NEEDS and not any(name in mapping for name in _GROUP_NEEDS[group]):
            return True
    return False


def result_state(item, config, cov, compare_cov):
    """(state, reason). Karar tablosu sırasıyla."""
    answer = item['answer']
    if item.get('unsupported'):
        return 'unsupported', item['unsupported']
    if answer.get('status') != 'ok' and missing_field(item['request'], config):
        return 'unsupported', 'missing_field'
    if cov is not None and not cov['overlaps_file']:
        return 'outside_file', None
    if answer.get('status') != 'ok':
        if item.get('records_in_period') == 0:
            return 'no_records', None
        return 'unsupported', 'not_computable'  # kayıt var, sütun var, değer tanımsız (ör. satışı 0 olan marj)
    if item['request'].get('compare_to') is not None:
        # Kıyasta iki dönemden birinde dosya dışı ya da kayıtsız ay varsa fark sahte bir artış/düşüş gösterir.
        comparison = item.get('comparison')
        if (comparison is not None and comparison.get('status') != 'ok') or any(gaps(c) for c in (cov, compare_cov)):
            return 'insufficient_data', None
    return 'ok', None


def gaps(cov):
    """Dönemin dosyayla eksik örtüşen kısmı: dosya dışı aylar, kayıtsız aylar ya da hiç örtüşmeme."""
    return cov is not None and (not cov['overlaps_file'] or cov['months_outside_file'] or cov['months_without_records'])


def build(question, engine, config, file_dates, *, clarification=None, metric_dates=None):
    """AnswerResponse sözlüğü. Sözleşmeye uymazsa (None, hata metni): v2 henüz ek bilgi, cevabı düşürmez.
    metric_dates: kayıt tarihleri satışınkinden farklı ölçüler, {ölçü: tarihler} (iade geldiği, para işlem gününde)."""
    def bounds(days):
        return min(days), max(days), {f'{day.year}-{day.month:02d}' for day in days}

    results = []
    for item in engine.get('results', []):
        days = (metric_dates or {}).get(item['metric']) or file_dates
        cov = coverage(item['period'], *bounds(days)) if file_dates else None
        compare_cov = (coverage(item['compare_to'], *bounds(days))
                       if file_dates and item['request'].get('compare_to') is not None and item.get('compare_to')
                       else None)
        state, reason = result_state(item, config, cov, compare_cov)
        result = {'state': state, 'request': item['request'], 'coverage': cov}
        if reason:
            result['reason'] = reason
        if item['request'].get('compare_to') is not None and file_dates:
            result['compare_coverage'] = compare_cov
        results.append(result)
    envelope = {'schema_version': 2, 'question': question,
                'status': envelope_status([result['state'] for result in results]),
                'clarification': clarification, 'results': results}
    try:
        return AnswerResponse.model_validate(envelope).model_dump(mode='json', exclude_unset=True), None
    except ValidationError as exc:
        return None, str(exc)
