"""Gerçek modelle değerlendirme: python -m eval [--only 3,14] [--group Oran]

Her soru OpenRouter'daki modele sorulur, cevap üç açıdan kontrol edilir:
1. Çağrı: ölçü, çözülen dönem(ler), grup, sıra, limit ve filtre beklenenle aynı mı?
2. Rakam: araç sonucundaki sayı, eval/data.py'nin bağımsız pandas hesabıyla aynı mı?
3. Davranış: hesap yapılmaması gereken sorularda araç kullanıcıya soruyor/açıklıyor mu?

Çıktılar eval/reports/ altına yazılır (git'e girmez):
  <zaman>.html  bütün sorular, beklenen/gelen çağrı ve rakam, cevabın tam metni
  <zaman>.json  aynı sonuçlar ham haliyle; bir sonraki çalıştırma kendini buna göre kıyaslar
  eval_data.csv sorulan sabit test dosyası
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import html
import json
from pathlib import Path
import subprocess
import sys
import time

import src.sales_tools as tools
from src.importing import ImportConfig
from src.llm_openrouter import openrouter_model
from src.summary import NUMBER

from . import data
from .cases import CASES, Clarify
from .judge import CRITERIA, MAX_SCORE, judge, quality_stats
from .answer_rules import slot_text_problems
from .wording import wording_problems

# Hesap yerine soru soran/açıklayan cevaplar (Davranış) kalite ilkeleriyle ölçülmez.
UNJUDGED = ('needs_clarification', 'error')

REPORTS = Path(__file__).resolve().parent / 'reports'
TOLERANCE = 0.01
# Geçici bağlantı hataları (zaman aşımı, ağ, 429): aynı istek bekleyip yeniden gönderilir. Uygulamanın kendisi
# yeniden denemez; bu yalnızca ölçümü sağlayıcının anlık yavaşlığından korur (2026-12-11: 4 soru zaman aşımı).
RETRY_WAITS = (5, 15)
TRANSIENT = ('Cannot reach OpenRouter', 'HTTP 429')


def with_retry(send, retries, waits=RETRY_WAITS, sleep=time.sleep):
    """send'i geçici hatalarda len(waits) kez daha deneyen sarmalayıcı; her yeniden deneme retries'e yazılır."""
    def retrying(payload):
        for wait in (*waits, None):
            try:
                return send(payload)
            except RuntimeError as exc:
                if wait is None or not any(mark in str(exc) for mark in TRANSIENT):
                    raise
                retries.append(str(exc))
                sleep(wait)
    return retrying


# --- Rakam okuma ------------------------------------------------------------------------------------------------

def _answer_value(answer, metric):
    """Aracın cevabındaki tek sayı. Hesaplanmadıysa None."""
    if not answer or answer.get('status') not in ('ok', 'partial'):
        return None
    if metric == 'sales':
        return answer['sales_totals'][0]['amount'] if answer.get('sales_totals') else None
    if metric == 'units':
        return answer.get('sales_quantity')
    if metric == 'profit':
        return answer['profit_totals'][0]['profit'] if answer.get('profit_totals') else None
    if metric == 'orders':
        return answer.get('order_count')
    if metric == 'returns':
        return float(sum(item.get('quantity') or 0 for item in answer.get('products', [])))
    ratios = answer.get('ratios') or []
    return ratios[0]['value'] if ratios else None


def _same(expected, actual):
    if expected is None or actual is None:
        return expected is None and actual is None
    return abs(float(expected) - float(actual)) <= TOLERANCE


def _number(value):
    if value is None:
        return '—'
    text = f'{value:,.2f}'.replace(',', '_').replace('.', ',').replace('_', '.')
    return text.removesuffix(',00')


def _bounds(period):
    return (period['start'], period['end']) if period else None


# --- Bir soruyu kontrol etme ---------------------------------------------------------------------------------------

def _describe_spec(spec):
    metric = '/'.join(spec.metric) if isinstance(spec.metric, tuple) else spec.metric
    parts = [metric, f'{spec.period[0]} – {spec.period[1]}']
    if spec.compare:
        parts.append(f'önceki: {spec.compare[0]} – {spec.compare[1]}')
    if spec.group_by:
        parts.append(f'group_by={spec.group_by}')
        if spec.breakdown:
            parts.append(f'breakdown={spec.breakdown}')
        if spec.group_by != 'month' or spec.breakdown:
            parts.append(f"order={'/'.join(_orders(spec))}")
            if spec.limit is not None:
                parts.append(f'limit={spec.limit}')
        if any(_onlys(spec)):
            parts.append(f"only={'/'.join(str(value) for value in _onlys(spec))}")
        if _sort_bys(spec) != ('value',):
            parts.append(f"sort_by={'/'.join(_sort_bys(spec))}")
    if spec.filters:
        parts.append('filtre: ' + ', '.join(f'{k}={"+".join(v)}' for k, v in spec.filters.items()))
    if spec.unsupported:
        parts.append('(desteklenmiyor, açıkça söylenmeli)')
    return ' · '.join(parts)


def _describe_item(item, call):
    parts = [item['metric'], f"{item['period']['start']} – {item['period']['end']}"]
    if item.get('compare_to'):
        parts.append(f"önceki: {item['compare_to']['start']} – {item['compare_to']['end']}")
    if call and call.get('group_by'):
        parts.append(f"group_by={call['group_by']}")
        if call.get('breakdown'):
            parts.append(f"breakdown={call['breakdown']}")
        if call['group_by'] != 'month' or call.get('breakdown'):
            parts.append(f"order={call.get('order')}")
            parts.append(f"limit={call.get('limit')}")
        if call.get('only'):
            parts.append(f"only={call['only']}")
        if call.get('sort_by'):
            parts.append(f"sort_by={call['sort_by']}")
    if item.get('filters'):
        grouped = {}
        for applied in item['filters']:
            grouped.setdefault(applied['field'], []).extend(applied['labels'])
        parts.append('filtre: ' + ', '.join(f'{k}={"+".join(v)}' for k, v in grouped.items()))
    return ' · '.join(parts)


def _orders(spec):
    return spec.order if isinstance(spec.order, tuple) else (spec.order,)


def _onlys(spec):
    return spec.only if isinstance(spec.only, tuple) else (spec.only,)


def _sort_bys(spec):
    return spec.sort_by if isinstance(spec.sort_by, tuple) else (spec.sort_by,)


def _metrics(spec):
    return spec.metric if isinstance(spec.metric, tuple) else (spec.metric,)


def _check_spec(spec, item, call, frame, problems):
    """Tek bir beklenen çağrıyı tek bir sonuçla karşılaştır. (beklenen rakam metni, gelen rakam metni)."""
    metric = item['metric']
    rows_now = data.select(frame, *spec.period, spec.filters)
    # Çağrı alanları
    if _bounds(item['period']) != spec.period:
        problems.append(f"dönem {item['period']['start']} – {item['period']['end']} (beklenen "
                        f"{spec.period[0]} – {spec.period[1]})")
    if spec.period == data_whole() and spec.group_by and item['period'].get('rule') != 'whole_file':
        problems.append('dönemsiz soru bütün dosyayı kullanmadı')
    if not spec.unsupported and _bounds(item.get('compare_to')) != spec.compare:
        problems.append(f"karşılaştırma dönemi {_bounds(item.get('compare_to'))} (beklenen {spec.compare})")
    if (call or {}).get('group_by') != spec.group_by:
        problems.append(f"group_by={(call or {}).get('group_by')} (beklenen {spec.group_by})")
    if (call or {}).get('breakdown') != spec.breakdown:
        problems.append(f"breakdown={(call or {}).get('breakdown')} (beklenen {spec.breakdown})")
    ordered = spec.group_by != 'month' or spec.breakdown
    if spec.group_by and ordered and call and call.get('group_by') == spec.group_by             and call.get('breakdown') == spec.breakdown:
        if call.get('order') not in _orders(spec):
            problems.append(f"order={call.get('order')} (beklenen {'/'.join(_orders(spec))})")
        if spec.limit is not None and call.get('limit') != spec.limit:
            problems.append(f"limit={call.get('limit')} (beklenen {spec.limit})")
    if call and call.get('only') not in _onlys(spec):
        problems.append(f"only={call.get('only')} (beklenen {'/'.join(str(value) for value in _onlys(spec))})")
    if call and call.get('sort_by', 'value') not in _sort_bys(spec):
        problems.append(f"sort_by={call.get('sort_by', 'value')} (beklenen {'/'.join(_sort_bys(spec))})")
    # İki yön de kabul ediliyorsa beklenen sıra modelin seçtiği yöne göre hesaplanır.
    order = call.get('order') if call and call.get('order') in _orders(spec) else _orders(spec)[0]
    only = call.get('only') if call and call.get('only') in _onlys(spec) else _onlys(spec)[0]
    sort_by = (call.get('sort_by', 'value') if call and call.get('sort_by', 'value') in _sort_bys(spec)
               else _sort_bys(spec)[0])
    applied = {}
    for entry in item.get('filters', []):
        applied.setdefault(entry['field'], set()).update(entry['labels'])
    wanted = {field: set(labels) for field, labels in spec.filters.items()}
    if applied != wanted:
        problems.append(f'filtre {applied or "yok"} (beklenen {wanted or "yok"})')

    answer = item['answer']
    if spec.unsupported:
        if answer.get('status') == 'ok':
            problems.append('desteklenmeyen birleşim için sonuç üretti')
        return 'hesap yok, "yapamıyorum" demeli', answer.get('status')

    limit = (call.get('limit') if spec.limit is None and call else spec.limit) or 10
    if metric in data.MONEY_METRICS:
        return _check_money(spec, item, answer, metric, order, limit, problems)
    if spec.breakdown:
        expected = data.breakdown(rows_now, metric, spec.breakdown, *spec.period, order, limit)
        tables = answer.get('tables') if answer.get('status') == 'ok' else None
        table = (tables or [{}])[0]
        actual = [(label, {row['month']: row['values'][label] for row in table.get('rows', [])})
                  for label in table.get('groups', [])]
        if [label for label, _ in actual] != [label for label, _ in expected]:
            problems.append('kırılım grupları farklı')
        else:
            wrong = [f'{label} {month}' for (label, want), (_, got) in zip(expected, actual)
                     for month in want if not _same(want[month], got.get(month))]
            if wrong or any(set(want) != set(got) for (_, want), (_, got) in zip(expected, actual)):
                problems.append('kırılım değeri farklı: ' + ', '.join(wrong[:5]))
        def summary(groups):  # toplam ölçüde grubun dönem toplamı; oranlar toplanmaz, yalnızca grup adı
            if metric in ('margin', 'avg_order_value', 'return_rate'):
                return '; '.join(label for label, _ in groups)
            return '; '.join(f'{label} {_number(sum(v or 0 for v in values.values()))}' for label, values in groups)
        return summary(expected), summary(actual) or '—'

    if spec.group_by and spec.compare and metric == 'returns':  # araç toplamı verir, ürünler kartın tablosunda
        rows_before = data.select(frame, *spec.compare, spec.filters)
        changed = {label: (before, now) for label, now, before in data.grouped_compare(
            rows_now, rows_before, metric, spec.group_by, 'desc', 1000, 'change', only) if now != before}
        shown = {row['label']: (row['before'], row['after']) for row in (item.get('card') or {}).get('rows', [])}
        if len(shown) != min(6, len(changed)) or any(
                label not in changed or not all(map(_same, changed[label], pair)) for label, pair in shown.items()):
            problems.append('gruplu iade kıyası farklı')
        return tuple('; '.join(f'{label} {_number(old)} → {_number(new)}' for label, (old, new) in list(rows.items())[:5])
                     or '—' for rows in (changed, shown))

    if spec.group_by and spec.compare:
        rows_before = data.select(frame, *spec.compare, spec.filters)
        expected = data.grouped_compare(rows_now, rows_before, metric, spec.group_by, order, limit,
                                        sort_by, only)
        comparisons = answer.get('comparisons') if answer.get('status') == 'ok' else None
        actual = [(row['label'], row['current'], row['previous']) for row in (comparisons or [{}])[0].get('rows', [])]
        if [row[0] for row in actual] != [row[0] for row in expected] or                 not all(_same(e[1], a[1]) and _same(e[2], a[2]) for e, a in zip(expected, actual)):
            problems.append('gruplu karşılaştırma farklı')
        return ('; '.join(f'{label} {_number(now)} / {_number(before)}' for label, now, before in expected[:5]),
                '; '.join(f'{label} {_number(now)} / {_number(before)}' for label, now, before in actual[:5]) or '—')

    if spec.group_by == 'month':
        expected = data.trend(rows_now, metric, *spec.period)
        key = 'series'
        rows = (answer.get(key) or [{}])[0].get('rows', []) if answer.get('status') == 'ok' else []
        actual = {row['month']: row['value'] for row in rows}
        wrong = [month for month in expected if not _same(expected[month], actual.get(month))]
        if wrong or set(actual) != set(expected):
            problems.append('aylık değer farklı: ' + ', '.join(wrong or sorted(set(actual) ^ set(expected))))
        return ('; '.join(f'{m}: {_number(v)}' for m, v in expected.items()),
                '; '.join(f'{m}: {_number(v)}' for m, v in actual.items()) or '—')

    if spec.group_by:
        expected = data.ranking(rows_now, metric, spec.group_by, order, limit, only)
        rankings = answer.get('rankings') or [{}] if answer.get('status') == 'ok' else [{}]
        actual = [(row['label'], row['value']) for row in rankings[0].get('rows', [])]
        if metric == 'returns' and answer.get('status') == 'ok':  # iade aracı: iade gelen ürünler, adede göre
            expected = [item for item in expected if item[1]]
            actual = [(row['label'], row['quantity']) for row in answer.get('products', [])][:limit]
        if [label for label, _ in actual] != [label for label, _ in expected] or \
                not all(_same(e, a) for (_, e), (_, a) in zip(expected, actual)):
            problems.append('sıralama farklı')
        return ('; '.join(f'{label} {_number(v)}' for label, v in expected[:5]),
                '; '.join(f'{label} {_number(v)}' for label, v in actual[:5]) or '—')

    expected = data.value(rows_now, metric)
    actual = _answer_value(answer, metric)
    if not _same(expected, actual):
        problems.append(f'rakam {_number(actual)} (beklenen {_number(expected)})')
    expected_text, actual_text = _number(expected), _number(actual)
    if spec.compare:
        before = data.value(data.select(frame, *spec.compare, spec.filters), metric)
        got = _answer_value(item.get('previous_answer'), metric)
        if not _same(before, got):
            problems.append(f'önceki dönem rakamı {_number(got)} (beklenen {_number(before)})')
        expected_text += f' / önceki {_number(before)}'
        actual_text += f' / önceki {_number(got)}'
    return expected_text, actual_text


_MONEY = {}   # main() doldurur: {'frame': para tablosu}


def _check_money(spec, item, answer, metric, order, limit, problems):
    """Para ölçüsü: beklenen rakam eval/data.py'nin para tablosundan (src kullanmadan)."""
    money = _MONEY['frame']
    ok = answer.get('status') == 'ok'
    if spec.group_by == 'month':
        expected = data.money_trend(money, metric, *spec.period)
        rows = (answer.get('series') or [{}])[0].get('rows', []) if ok else []
        actual = {row['month']: row['value'] for row in rows}
        wrong = [month for month in expected if not _same(expected[month], actual.get(month))]
        if wrong or set(actual) != set(expected):
            problems.append('aylık değer farklı: ' + ', '.join(wrong or sorted(set(actual) ^ set(expected))))
        return ('; '.join(f'{m}: {_number(v)}' for m, v in expected.items()),
                '; '.join(f'{m}: {_number(v)}' for m, v in actual.items()) or '—')
    if spec.group_by:
        expected = data.money_ranking(money, metric, *spec.period, spec.group_by, order, limit)
        rows = (answer.get('rankings') or [{}])[0].get('rows', []) if ok else []
        actual = [(row['label'], row['value']) for row in rows]
        if [label for label, _ in actual] != [label for label, _ in expected] or \
                not all(_same(e, a) for (_, e), (_, a) in zip(expected, actual)):
            problems.append('sıralama farklı')
        return ('; '.join(f'{label} {_number(v)}' for label, v in expected[:5]),
                '; '.join(f'{label} {_number(v)}' for label, v in actual[:5]) or '—')

    def value_of(result):
        return (result.get('money') or {}).get('value') if result and result.get('status') == 'ok' else None

    expected = data.money_value(data.money_rows(money, metric, *spec.period, spec.filters), metric)
    actual = value_of(answer)
    if not _same(expected, actual):
        problems.append(f'rakam {_number(actual)} (beklenen {_number(expected)})')
    expected_text, actual_text = _number(expected), _number(actual)
    if spec.compare:
        before = data.money_value(data.money_rows(money, metric, *spec.compare, spec.filters), metric)
        got = value_of(item.get('previous_answer'))
        if not _same(before, got):
            problems.append(f'önceki dönem rakamı {_number(got)} (beklenen {_number(before)})')
        expected_text += f' / önceki {_number(before)}'
        actual_text += f' / önceki {_number(got)}'
    return expected_text, actual_text


def data_whole():
    return (data.FIRST_DAY.isoformat(), data.TODAY.isoformat())


def check(case, result, frame):
    """{'passed', 'problems', 'expected_call', 'model_call', 'expected_value', 'actual_value'}."""
    problems = []
    calls = result.get('tool_calls', [])
    model_call = ' | '.join(json.dumps(call, ensure_ascii=False) for call in calls) or '(araç çağrılmadı)'
    if isinstance(case.expect, Clarify):
        expectation = case.expect
        if result.get('status') != 'needs_clarification':
            problems.append(f"hesap yapıldı (status={result.get('status')}); soru/açıklama bekleniyordu")
        if expectation.no_calls and calls:
            problems.append('araç çağrılmamalıydı')
        if expectation.contains and expectation.contains.lower() not in result.get('text', '').lower():
            problems.append(f'cevapta “{expectation.contains}” geçmiyor')
        expected_call = 'araç çağrısı yok' if expectation.no_calls else 'hesap yok, kullanıcıya sorulmalı'
        if expectation.contains:
            expected_call += f' (“{expectation.contains}” geçmeli)'
        return {'passed': not problems, 'problems': problems, 'expected_call': expected_call,
                'model_call': model_call, 'expected_value': '—', 'actual_value': result.get('status')}

    items = list(result.get('results') or [])
    all_items, v2_results = list(items), (result.get('v2') or {}).get('results') or []
    expected_calls, expected_values, actual_values = [], [], []
    if not items:
        problems.append(f"sonuç yok (status={result.get('status')})")
    for spec in case.expect:
        expected_calls.append(_describe_spec(spec))
        match = next((item for item in items if item['metric'] in _metrics(spec)), None)
        if match is None:
            problems.append(f'{"/".join(_metrics(spec))} ölçüsü için çağrı yok')
            expected_values.append('?')
            continue
        items.remove(match)
        if spec.state:  # v2 durumu: sonuçlar zarfta aynı sırada
            index = next(i for i, item in enumerate(all_items) if item is match)
            state = v2_results[index]['state'] if index < len(v2_results) else None
            if state != spec.state:
                problems.append(f'v2 durumu {state} (beklenen {spec.state})')
            if spec.state == 'insufficient_data' and 'Fark:' in result.get('text', ''):
                problems.append('eksik ayla kıyasta fark verildi')
        call = next((c for c in calls if c['metric'] == match['metric']), None)
        match = {**match, 'card': result.get('table')}
        expected_value, actual_value = _check_spec(spec, match, call, frame, problems)
        expected_values.append(str(expected_value))
        actual_values.append(str(actual_value))
    for extra in items:
        problems.append(f"fazladan çağrı: {extra['metric']}")
    return {'passed': not problems, 'problems': problems, 'expected_call': '\n'.join(expected_calls),
            'model_call': model_call, 'expected_value': '\n'.join(expected_values),
            'actual_value': '\n'.join(actual_values) or '—'}


# --- Rapor ------------------------------------------------------------------------------------------------------

def _previous_run(current_name, reports=None):
    """En son TAM çalıştırma. --only / --group ile yapılan kısmi çalıştırmalar ('partial') kıyas noktası olmaz."""
    folder = REPORTS if reports is None else reports
    for path in sorted((p for p in folder.glob('*.json') if p.stem != current_name), reverse=True):
        previous = json.loads(path.read_text(encoding='utf-8'))
        if previous.get('summary', {}).get('partial'):
            continue
        return path.name, {row['id']: row['passed'] for row in previous['cases']}
    return None, {}


SUMMARY_REASONS = {'scale_word': "'bin/milyon' kısaltması", 'too_long': 'çok uzun', 'incomplete': 'yarım kaldı',
                   'not_text': 'metin yerine araç çağırdı', 'empty': 'boş cevap', 'model_error': 'model hata verdi',
                   'no_choices': 'cevap yok', 'model_unreachable': 'bağlantı hatası',
                   'empty_material': 'özetlenecek metin yok'}


def _summary_cell(result, cell):
    """--summary raporundaki 'Özet' hücresi: geçen özet, ya da ret nedeni ve reddedilen metin (tanınmayan rakam işaretli)."""
    if not result:
        return '<span class="muted">— (istenmedi: cevap tam değil)</span>'
    if result['status'] == 'ok':
        return f'<span class="summary-ok">✓</span> {cell(result["text"])}'
    reason, raw = result['reason'], result.get('draft') or ''
    draft = cell(raw)
    if reason.startswith('unknown_numbers: '):
        tokens = reason.removeprefix('unknown_numbers: ').split(', ')
        # Ham metinde rakamları bul, sonra her parçayı ayrı kaçışla: '&#x27;' içindeki 27 işaretlenmesin.
        parts, last = [], 0
        for match in NUMBER.finditer(raw):
            parts.append(cell(raw[last:match.start()]))
            parts.append(f'<mark>{cell(match.group(0))}</mark>' if match.group(0) in tokens
                         else cell(match.group(0)))
            last = match.end()
        draft = ''.join(parts) + cell(raw[last:])
        reason = f"tanınmayan rakam: {', '.join(tokens)}"
    if reason.startswith('word_ratio: '):
        reason = f"yazıyla oran: “{reason.removeprefix('word_ratio: ')}”"
    label = 'bağlantı hatası' if result['status'] == 'error' else SUMMARY_REASONS.get(reason, reason)
    shown = f'<div class="draft">{draft}</div>' if draft else ''
    return f'<span class="summary-bad">✗ reddedildi: {cell(label)}</span>{shown}'


def _html(summary, rows):
    def cell(text):
        return html.escape(str(text)).replace('\n', '<br>')

    with_summary = 'summaries' in summary
    with_quality = 'quality' in summary
    groups = list(dict.fromkeys(row['group'] for row in rows))
    body = []
    for row in rows:
        mark = '✓' if row['passed'] else '✗'
        problems = ''.join(f'<li>{cell(p)}</li>' for p in row['problems'])
        problems += ''.join(f'<li class="wording">Metin: {cell(p)}</li>' for p in row.get('wording', []))
        classes = ['ok' if row['passed'] else 'fail'] + (['wording'] if row.get('wording') else [])
        summary_td = ''
        if with_summary:
            result = row.get('summary')
            if result and result['status'] != 'ok':
                classes.append('summary-rejected')
            summary_td = f'<td class="summary">{_summary_cell(result, cell)}</td>'
        if with_quality:
            quality = row.get('quality')
            if quality and quality.get('status') == 'ok' and quality['total'] <= 1:
                classes.append('low-quality')
            summary_td += f'<td class="quality">{_quality_cell(quality, cell)}</td>'
        body.append(f'''
<tr class="{' '.join(classes)}" data-group="{cell(row['group'])}">
 <td>{row['id']}</td><td>{cell(row['group'])}</td>
 <td><b>{cell(row['question'])}</b>{f'<ul class="problems">{problems}</ul>' if problems else ''}
  <details><summary>Kullanıcının göreceği cevap</summary><pre>{cell(row['text'])}</pre></details></td>
 {summary_td}<td>{cell(row['expected_call'])}</td><td>{cell(row['model_call'])}</td>
 <td>{cell(row['expected_value'])}</td><td>{cell(row['actual_value'])}</td>
 <td class="mark">{mark}</td></tr>''')
    summary_text, summary_button, summary_th = '', '', ''
    if with_summary:
        stats = summary['summaries']
        summary_text = (f"<p>Özet: <b>{stats['ok']}/{stats['asked']}</b> sayı bekçisini geçti · ortalama "
                        f"{stats['average_chars']} karakter, en uzun {stats['longest_chars']}</p>")
        summary_button = '<button onclick="show(\'summary\')">Reddedilen özetler</button>'
        summary_th = '<th>Özet</th>'
    scores = ' · '.join(f"{g}: {s['passed']}/{s['total']}" for g, s in summary['groups'].items())
    changes = summary.get('changes') or {}
    change_text = ''
    if changes.get('previous'):
        change_text = (f"<p>Önceki çalıştırmaya göre ({cell(changes['previous'])}): "
                       f"bozulan {cell(changes['broken'] or '—')} · düzelen {cell(changes['fixed'] or '—')}</p>")
    buttons = ''.join(f'<button onclick="show(\'{cell(g)}\')">{cell(g)}</button>' for g in groups)
    if with_quality:
        stats = summary['quality']
        rates = ' · '.join(f"{label}: {stats['criteria'].get(key, 0)}/{stats['judged']}"
                           for key, label in CRITERIA.items())
        summary_text += (f"<p>Kalite: <b>{stats['average']}/{MAX_SCORE}</b> ortalama ({stats['judged']} cevap) · "
                         f"{cell(rates)}</p>")
        summary_button += '<button onclick="show(\'low-quality\')">Düşük kalite (0-1)</button>'
        summary_th += '<th>Kalite</th>'
    flagged = sum(bool(row.get('wording')) for row in rows)
    summary_text += f'<p>Metin kontrolü: <b>{flagged}</b> cevapta uyarı</p>'
    summary_button += '<button onclick="show(\'wording\')">Metin uyarıları</button>'
    return f'''<!DOCTYPE html>
<html lang="tr"><head><meta charset="utf-8"><title>Değerlendirme {cell(summary['started'])}</title>
<style>
 body{{font:14px/1.45 system-ui,sans-serif;margin:24px;color:#1d1d1f;background:#fafafa}}
 h1{{font-size:20px;margin:0 0 4px}} .meta{{color:#555;margin:0 0 12px}}
 .score{{font-size:28px;font-weight:600}} table{{border-collapse:collapse;width:100%;background:#fff}}
 th,td{{border:1px solid #ddd;padding:6px 8px;vertical-align:top;text-align:left}}
 th{{background:#f0f0f0;position:sticky;top:0}} tr.fail{{background:#fff3f2}}
 td.mark{{font-size:18px;text-align:center}} tr.ok td.mark{{color:#1a7f37}} tr.fail td.mark{{color:#c62828}}
 ul.problems{{margin:4px 0;padding-left:18px;color:#c62828}} li.wording{{color:#b26a00}}
 td.quality{{min-width:200px}} .q-score{{font-weight:600;font-size:16px}} .q-yes{{color:#1a7f37}} .q-no{{color:#999}} pre{{white-space:pre-wrap;font:12px/1.4 ui-monospace,Consolas,monospace;background:#f6f6f6;padding:8px}}
 button{{margin:0 6px 10px 0;padding:4px 10px}}
 td.summary{{min-width:260px;max-width:420px}} .summary-ok{{color:#1a7f37;font-weight:600}}
 .summary-bad{{color:#c62828;font-weight:600}} .draft{{color:#666;margin-top:4px}} .muted{{color:#888}}
 mark{{background:#ffd54f;color:#000}}
</style></head><body>
<h1>Değerlendirme raporu</h1>
<p class="meta">{cell(summary['started'])} · model {cell(summary['model'])} · commit {cell(summary['commit'])} ·
 {summary['requests']} istek · ${summary['cost']:.5f} · sağlayıcılar: {cell(', '.join(summary['providers']) or '—')} ·
 {summary['seconds']:.0f} sn</p>
<p class="score">{summary['passed']}/{summary['total']}</p><p>{cell(scores)}</p>{summary_text}{change_text}
<div><button onclick="show('*')">Hepsi</button><button onclick="show('fail')">Yalnızca yanlışlar</button>{summary_button}{buttons}</div>
<table><thead><tr><th>#</th><th>Grup</th><th>Soru</th>{summary_th}<th>Beklenen çağrı</th><th>Modelin çağrısı</th>
<th>Beklenen rakam</th><th>Gelen rakam</th><th></th></tr></thead><tbody>{''.join(body)}</tbody></table>
<script>
function show(which){{document.querySelectorAll('tbody tr').forEach(function(r){{
 r.style.display = which==='*' || (which==='fail' && r.classList.contains('fail'))
  || (which==='summary' && r.classList.contains('summary-rejected'))
  || (which==='wording' && r.classList.contains('wording'))
  || (which==='low-quality' && r.classList.contains('low-quality')) || r.dataset.group===which ? '' : 'none';}});}}
</script></body></html>
'''


def _quality_cell(quality, cell):
    """--judge raporundaki 'Kalite' hücresi: toplam puan, her ilke ✓/✗ ve yargıcın kısa gerekçesi."""
    if not quality:
        return '<span class="muted">— (puanlanmadı)</span>'
    if quality['status'] != 'ok':
        return f'<span class="muted">— ({cell(quality["note"])})</span>'
    marks = '<br>'.join(f'<span class="{"q-yes" if quality["scores"][key] else "q-no"}">'
                        f'{"✓" if quality["scores"][key] else "✗"} {cell(label)}</span>'
                        for key, label in CRITERIA.items())
    return (f'<span class="q-score">{quality["total"]}/{MAX_SCORE}</span><br>{marks}'
            f'<div class="draft">{cell(quality["note"])}</div>')


def _v2_stats(rows):
    """v2 zarfının dağılımı ve sözleşmeye uymayan cevaplar (hata sırasında soru sorulamadıysa sayılmaz)."""
    statuses = {}
    for row in rows:
        if row.get('v2'):
            statuses[row['v2']['status']] = statuses.get(row['v2']['status'], 0) + 1
    error_ids = [row['id'] for row in rows if row.get('v2_error')]
    return {'errors': len(error_ids), 'error_ids': error_ids, 'statuses': dict(sorted(statuses.items()))}


def _print_quality(stats):
    print(f"Kalite: {stats['average']}/{MAX_SCORE} ortalama ({stats['judged']} cevap, yargıç ${stats['cost']:.5f})")
    for key, label in CRITERIA.items():
        print(f"  {label.ljust(28)} {stats['criteria'].get(key, 0):>3}/{stats['judged']}")
    print('  Gruplar: ' + ' · '.join(f'{group} {score}' for group, score in stats['groups'].items()))
    if stats['errors']:
        print(f"  Puanlanamayan: {stats['errors']}")


def rejudge(report, model=None):
    """Mevcut bir raporu (eval/reports/<ad>.json) soruları yeniden sormadan puanla; '<ad>_judged' olarak yaz."""
    name = Path(report).stem
    source = REPORTS / f'{name}.json'
    if not source.exists():
        print(f'Rapor bulunamadı: {source}')
        return 2
    saved = json.loads(source.read_text(encoding='utf-8'))
    summary, rows, costs, retries = saved['summary'], saved['cases'], [], []
    send = with_retry(tools.send, retries)

    def judge_send(payload):
        reply = send(payload)
        costs.append((reply.get('usage') or {}).get('cost') or 0)
        return reply

    for number, row in enumerate(rows, 1):
        question = row['question'].split(' → ')[-1]  # takip sorusunda yalnızca son soru puanlanır
        row['quality'] = (None if row.get('status') in UNJUDGED else
                          judge(question, row['text'], row.get('summary'), send=judge_send, model=model,
                                buttons=row.get('buttons'), chart=row.get('chart')))
        print(f'\r{number}/{len(rows)} puanlandı', end='', flush=True)
    print('\r' + ' ' * 30 + '\r', end='')
    summary['quality'] = {**quality_stats(rows), 'cost': sum(costs), 'retries': len(retries)}
    target = f'{name}_judged'
    (REPORTS / f'{target}.html').write_text(_html(summary, rows), encoding='utf-8')
    (REPORTS / f'{target}.json').write_text(json.dumps({'summary': summary, 'cases': rows}, ensure_ascii=False,
                                                       indent=1), encoding='utf-8')
    _print_quality(summary['quality'])
    print(f'Rapor: {REPORTS / f"{target}.html"}')
    return 0


def _summary_stats(rows):
    """--summary: kaç cevaba özet istendi, kaçı sayı bekçisini geçti, özetler ne kadar uzun."""
    asked = [row for row in rows if row.get('summary')]
    passed = [len(row['summary']['text']) for row in asked if row['summary']['status'] == 'ok']
    return {'asked': len(asked), 'ok': len(passed),
            'average_chars': round(sum(passed) / len(passed)) if passed else 0,
            'longest_chars': max(passed, default=0),
            'failures': [(row['id'], f"{row['summary']['status']}: {row['summary']['reason']}")
                         for row in asked if row['summary']['status'] != 'ok']}


def main(argv=None):
    parser = argparse.ArgumentParser(prog='python -m eval', description='Gerçek modelle değerlendirme seti.')
    parser.add_argument('--only', help='Yalnızca bu soru numaraları, ör. 3,14,45')
    parser.add_argument('--group', help='Yalnızca bu grup, ör. Oran')
    parser.add_argument('--model', help='OpenRouter model adı (varsayılan .env veya deepseek/deepseek-v4-flash)')
    parser.add_argument('--quant', help='Sağlayıcı sıkıştırması, ör. fp8,bf16 veya fp4 '
                                        '(varsayılan: uygulamanın ayarı, fp8/bf16)')
    parser.add_argument('--summary', action='store_true',
                        help='Her başarılı cevaba kısa model özeti de iste; sayı bekçisini geçme oranını raporla '
                             '(soru başına bir istek daha)')
    parser.add_argument('--present', action='store_true',
                        help='Kısa sunum (presentation.py): tek toplam ve tek gün sorularında kısa cevap. --summary ile '
                             'ana cümleyi ve madde seçimini model yapar (B), yoksa Python (A)')
    parser.add_argument('--workers', type=int, default=4, help='Aynı anda sorulan soru sayısı (varsayılan 4)')
    parser.add_argument('--judge', action='store_true',
                        help='Her cevabı kalite yargıcına da puanlat (6 ölçüt, 0-6; soru başına bir istek daha)')
    parser.add_argument('--rejudge', metavar='RAPOR',
                        help='Soruları yeniden sormadan mevcut bir raporu puanla, ör. 2026-12-11_20-54-39')
    args = parser.parse_args(argv)
    if args.rejudge:
        return rejudge(args.rejudge, args.model)

    cases = CASES
    if args.only:
        wanted = {int(part) for part in args.only.split(',') if part.strip()}
        cases = [case for case in cases if case.id in wanted]
    if args.group:
        cases = [case for case in cases if case.group.lower() == args.group.lower()]
    if not cases:
        parser.error('Seçimle eşleşen soru yok.')

    started = datetime.now()
    name = started.strftime('%Y-%m-%d_%H-%M-%S')
    REPORTS.mkdir(parents=True, exist_ok=True)
    path = data.write_dataset(REPORTS / 'eval_data.csv')
    frame = data.load(path)
    money_path = data.write_money(REPORTS / 'eval_money.csv', frame)
    _MONEY['frame'] = data.load_money(money_path)
    config = ImportConfig(mapping=dict(data.COLUMNS), mapping_reviewed=True, currency='TRY', allow_returns=True)

    log, retries, plain_send, original_build = [], [], tools.send, tools.build_payload
    original = with_retry(plain_send, retries)
    quant = [part.strip() for part in args.quant.split(',') if part.strip()] if args.quant else None

    def build(question, model=None, history=()):
        payload = original_build(question, model, history)
        if quant:
            payload['provider'] = {**payload['provider'], 'quantizations': quant}
        return payload

    def logging_send(payload):
        reply = original(payload)
        log.append((reply.get('provider'), (reply.get('usage') or {}).get('cost') or 0))
        return reply

    judge_log = []

    def judge_send(payload):  # yargıcın maliyeti cevap maliyetine karışmaz
        reply = original(payload)
        judge_log.append((reply.get('usage') or {}).get('cost') or 0)
        return reply

    def ask(case):
        try:
            history = []
            for earlier in case.before:  # takip sorusu: önceki sorular aynı sohbette sorulur
                history = tools.answer_with_tools(earlier, path, config, data.TODAY, model=args.model,
                                                  returns_rule=data.RETURN_RULE, history=history,
                                                  money_path=money_path)['conversation']
            result = tools.answer_with_tools(case.question, path, config, data.TODAY, model=args.model,
                                             returns_rule=data.RETURN_RULE, history=history,
                                             money_path=money_path,
                                             summarize=args.summary, present=args.present)
        except Exception as exc:  # bağlantı veya beklenmeyen hata: soruyu yanlış say, devam et
            result = {'status': 'error', 'tool_calls': [], 'text': f'{type(exc).__name__}: {exc}'}
        verdict = check(case, result, frame)
        row = {'id': case.id, 'group': case.group,
               'question': ' → '.join([*case.before, case.question]),
               'status': result.get('status'), 'text': result.get('text', ''),
               'summary': result.get('summary'), **verdict,
               'wording': wording_problems(result.get('text', ''), result.get('summary'),
                                           result.get('results') or [], result.get('v2'))
               + ([f'kalıp: {p}' for p in slot_text_problems(result.get('text', ''))]
                  if result.get('selection') else []),
               'v2': result.get('v2'), 'v2_error': result.get('v2_error'),
               'buttons': result.get('buttons'), 'chart': result.get('chart'),
               'selection': result.get('selection'), 'selection_error': result.get('selection_error')}
        if args.judge and result.get('status') not in UNJUDGED:
            row['quality'] = judge(case.question, result.get('text', ''), result.get('summary'),
                                   send=judge_send, model=args.model, buttons=result.get('buttons'),
                                   chart=result.get('chart'))
        return row

    tools.send, tools.build_payload = logging_send, build
    rows, clock = [], time.time()
    try:
        with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
            for number, row in enumerate(pool.map(ask, cases), 1):  # sıra soruların sırası
                rows.append(row)
                print(f"\r{number}/{len(cases)} soruldu", end='', flush=True)
    finally:
        tools.send, tools.build_payload = plain_send, original_build
    print('\r' + ' ' * 30 + '\r', end='')

    groups = {}
    for row in rows:
        entry = groups.setdefault(row['group'], {'passed': 0, 'total': 0})
        entry['total'] += 1
        entry['passed'] += row['passed']
    previous_name, previous = _previous_run(name)
    broken = [row['id'] for row in rows if previous.get(row['id']) is True and not row['passed']]
    fixed = [row['id'] for row in rows if previous.get(row['id']) is False and row['passed']]
    try:
        commit = subprocess.run(['git', 'rev-parse', '--short', 'HEAD'], capture_output=True, text=True,
                                check=True).stdout.strip()
        if subprocess.run(['git', 'status', '--porcelain', '--', 'src'], capture_output=True, text=True).stdout:
            commit += ' + commit edilmemiş değişiklikler'
    except (OSError, subprocess.CalledProcessError):
        commit = '?'
    model_name = openrouter_model(args.model) + (f" ({'/'.join(quant)})" if quant else '')
    summary = {'started': started.strftime('%Y-%m-%d %H:%M'), 'model': model_name,
               'commit': commit, 'partial': bool(args.only or args.group),
               'passed': sum(row['passed'] for row in rows), 'total': len(rows),
               'groups': groups, 'requests': len(log), 'retries': len(retries), 'cost': sum(cost for _, cost in log),
               'providers': sorted({str(p) for p, _ in log if p}), 'seconds': time.time() - clock,
               'changes': {'previous': previous_name, 'broken': ', '.join(f'#{i}' for i in broken),
                           'fixed': ', '.join(f'#{i}' for i in fixed)}}
    summary['v2'] = _v2_stats(rows)
    if args.summary:
        summary['summaries'] = _summary_stats(rows)
    if args.judge:
        summary['quality'] = {**quality_stats(rows), 'cost': sum(judge_log)}

    html_path, json_path = REPORTS / f'{name}.html', REPORTS / f'{name}.json'
    html_path.write_text(_html(summary, rows), encoding='utf-8')
    json_path.write_text(json.dumps({'summary': summary, 'cases': rows}, ensure_ascii=False, indent=1),
                         encoding='utf-8')

    width = max(len(group) for group in groups)
    for group, score in groups.items():
        mark = '✓' if score['passed'] == score['total'] else '✗'
        print(f"{group.ljust(width)}  {score['passed']:>2}/{score['total']:<2}  {mark}")
        for row in rows:
            if row['group'] == group and not row['passed']:
                print(f"  ✗ #{row['id']} “{row['question']}”")
                print(f"     Beklenen çağrı : {row['expected_call'].replace(chr(10), ' | ')}")
                print(f"     Modelin çağrısı: {row['model_call']}")
                print(f"     Beklenen rakam : {row['expected_value'].replace(chr(10), ' | ')}")
                print(f"     Gelen rakam    : {row['actual_value'].replace(chr(10), ' | ')}")
                for problem in row['problems']:
                    print(f'     - {problem}')
    print('─' * (width + 12))
    print(f"{'Toplam'.ljust(width)}  {summary['passed']}/{summary['total']} · ${summary['cost']:.5f} · "
          f"sağlayıcılar: {', '.join(summary['providers']) or '—'} · {summary['seconds']:.0f} sn")
    if retries:
        print(f'Geçici bağlantı hatası: {len(retries)} istek yeniden gönderildi')
    if previous_name:
        print(f"Önceki çalıştırmaya göre ({previous_name}): bozulan {summary['changes']['broken'] or '—'}, "
              f"düzelen {summary['changes']['fixed'] or '—'}")
    if args.judge:
        _print_quality(summary['quality'])
    flagged = [row for row in rows if row['wording']]
    print(f'Metin kontrolü: {len(flagged)} cevapta uyarı')
    v2 = summary['v2']
    print(f"v2 sözleşmesi: {v2['errors']} cevapta uyumsuz zarf" + (f" (#{', #'.join(map(str, v2['error_ids']))})"
                                                                     if v2['errors'] else '')
          + ' · zarflar: ' + ', '.join(f'{k} {n}' for k, n in v2['statuses'].items()))
    for row in flagged:
        for problem in row['wording']:
            print(f"  ! #{row['id']}: {problem}")
    if args.summary:
        stats = summary['summaries']
        print(f"Özet: {stats['ok']}/{stats['asked']} bekçiyi geçti · ortalama {stats['average_chars']} karakter, "
              f"en uzun {stats['longest_chars']}")
        for row_id, reason in stats['failures']:
            print(f'  ✗ #{row_id}: {reason}')
    print(f"Model: {summary['model']}")
    print(f'Rapor: {html_path}')
    return 0 if summary['passed'] == summary['total'] else 1


if __name__ == '__main__':
    sys.exit(main())
