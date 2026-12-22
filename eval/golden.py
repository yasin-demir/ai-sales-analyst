"""Altın cevap ölçümü: cevaplar eval/ALTIN_CEVAPLAR.md'deki ölçütleri karşılıyor mu? (python -m eval.golden)

Altın cevaplar örnektir; ölçüt birebir metin değil, listeler (12 Aralık 2026 kararı):
  Olmazsa olmaz  cevapta mutlaka geçmesi gerekenler (rakamlar, ürün adları) — soruya özel, .md dosyasında
  Yasak          hiç geçmemesi gerekenler — soruya özel (.md) + her cevap için ortak (aşağıda, COMMON)
  Satır sınırı   en fazla 4 satır metin; liste ve tablo satırları sayılmaz (17 Aralık kalıbı; 13 Aralık'ta 3)
  Düğme          düğme yazıları sırasıyla aynı olmalı
  Grafik         türü aynı olmalı (yok / çizgi / yatay çubuk / çubuk); grafiğin rakamları yuva testlerinde
                 (tests/test_answer_selection.py) ölçülür
Karakter sayısı ölçüt değildir: kısa ama sıkıştırılmış bir cevap da kötüdür. Son kontrol insanın okumasıdır.

Soru sabit bir araç çağrısıyla çalıştırılır (model yok: soruyu anlama ayrı ölçülür, eval/__main__.py); ücretsiz ve
her çalıştırmada aynı sonuç.
"""
import argparse
import json
from pathlib import Path
import re
import sys
import tempfile

from eval import data
from src.importing import ImportConfig
from src.sales_tools import answer_with_tools

GOLDEN = Path(__file__).with_name('ALTIN_CEVAPLAR.md')
SECTION = re.compile(r'^## \d+\. (?P<question>.+?) \(#(?P<id>\d+)\)\n.*?```text\n(?P<answer>.*?)\n```\n'
                     r'\nOlmazsa olmaz: (?P<must>[^\n]*)\n\nYasak: (?P<banned>[^\n]*)\n'
                     r'(?:\nGrafik: (?P<chart>[^\n]*)\n)?(?:\nDüğme: (?P<buttons>[^\n]*)\n)?', re.M | re.S)
ITEM = re.compile(r'`([^`]+)`')

# Her cevap için ortak yasaklar: (açıklama, düzenli ifade). Kaynak: 12 Aralık kararları ve eski cevapların kalıntıları.
COMMON = (
    ('ISO tarih', re.compile(r'\b\d{4}-\d{2}-\d{2}\b')),
    ('"Dayanak:" paragrafı', re.compile(r'Dayanak:')),
    ('tablo çizgisi', re.compile(r'───')),
    ('eski bölüm başlığı', re.compile(r'^(?:Ayrıntılar|Analiz|Öne çıkanlar):', re.M)),
    ('"Sonraki adım" teklifi', re.compile(r'Sonraki adım:')),
    ('öneri sorusu (karar 7)', re.compile(r'Şunu da sorabilirsin')),
    ('"göster yaz" satırı (karar 1)', re.compile(r'göster” yaz')),
    ('kâr sütunu notu (karar 2)', re.compile(r'kâr sütunundan')),
    ('tekrar eden kayıt notu (karar 6)', re.compile(r'birebir tekrar eden')),
)
CHANGE = re.compile(r'%\d[\d,]*\s*(?:artış|düşüş|yüksek|düşük|fazla|arttı|düştü|azaldı)')
MAX_LINES = 4
LIST_LINE = re.compile(r'^\d+\. | · ')  # numaralı liste satırı ya da " · " ile ayrılmış seri
AMOUNT = re.compile(r'\d[\d.,]*\s*(?:TL|sipariş|adet)')


def _month(months_ago):
    return {'type': 'relative_month', 'months_ago': months_ago}


def _range(start, end):
    return {'type': 'range', 'start': {'month': start[0], 'day': start[1]}, 'end': {'month': end[0], 'day': end[1]}}


# Sorunun doğru araç çağrısı (eval/cases.py'deki beklenen çağrının araç formu).
CALLS = {
    3: [{'metric': 'sales', 'period': {'type': 'month', 'month': 1}}],
    13: [{'metric': 'orders', 'period': {'type': 'relative_day', 'days_ago': 1}}],
    20: [{'metric': 'sales', 'period': _month(1), 'group_by': 'product', 'limit': 5}],
    31: [{'metric': 'sales', 'period': {'type': 'unspecified'}, 'group_by': 'month'}],
    84: [{'metric': 'sales', 'period': _range((9, 1), (11, 30)), 'compare_to': _range((6, 1), (8, 31))}],
}


# .md'deki grafik sözcüğü → yuvadaki grafik türü (çubuk: kıyasta yan yana çubuk ya da aylık çubuklar)
CHART_TYPES = {'yok': {None}, 'çizgi': {'line'}, 'yatay çubuk': {'hbar'}, 'çubuk': {'pair', 'bars'}}


def _buttons(field):
    return [part.strip() for part in (field or '').split('·') if part.strip()]


def golden_cases(path=GOLDEN):
    """[{'id', 'question', 'answer', 'must', 'banned', 'chart', 'buttons'}] dosyadaki sırayla."""
    return [{'id': int(m['id']), 'question': m['question'], 'answer': m['answer'].strip(),
             'must': ITEM.findall(m['must']), 'banned': ITEM.findall(m['banned']),
             'chart': (m['chart'] or '').strip(), 'buttons': _buttons(m['buttons'])}
            for m in SECTION.finditer(path.read_text('utf-8'))]


def shape_problems(buttons, chart, case):
    """Düğme ve grafik ölçütlerinin ihlalleri. chart: cevabın 'chart' alanı (yoksa None)."""
    found = [] if buttons == case['buttons'] else [f"düğmeler: {buttons} (beklenen {case['buttons']})"]
    word = case['chart'].split(' — ')[0].strip()
    wanted = CHART_TYPES.get(word)
    got = chart['type'] if chart else None
    if wanted is None:
        found.append(f'grafik: bilinmeyen tür sözcüğü "{word}"')
    elif got not in wanted:
        found.append(f'grafik: {got} (beklenen {word})')
    return found


def problems(text, case):
    """Cevabın metin ölçütlerinin ihlalleri (Türkçe açıklama listesi). Boş liste = geçti."""
    found = [f'eksik: {item}' for item in case['must'] if item not in text]
    found += [f'yasak: {item.strip()}' for item in case['banned'] if item in text]
    found += [f'yasak: {name}' for name, pattern in COMMON if pattern.search(text)]
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    text_lines = [line for line in lines if not LIST_LINE.search(line)]
    if len(text_lines) > MAX_LINES:
        found.append(f'satır sınırı: {len(text_lines)} satır metin (en fazla {MAX_LINES})')
    found += [f'tekrar eden satır: {line[:60]}' for line in sorted({l for l in lines if lines.count(l) > 1})]
    found += [f'tutarı yazılmamış değişim: {line[:60]}' for line in lines if CHANGE.search(line)
              and not AMOUNT.search(CHANGE.sub('', line))]
    return found


def _transport(calls):
    def send(payload):
        return {'choices': [{'finish_reason': 'tool_calls', 'message': {'content': '', 'tool_calls': [
            {'function': {'name': 'query', 'arguments': json.dumps(call)}} for call in calls]}}]}
    return send


def produce(question, calls, path, config):
    """Cevabın tamamı (text, buttons, chart, ...)."""
    return answer_with_tools(question, path, config, data.TODAY, transport=_transport(calls),
                             returns_rule=data.RETURN_RULE, present=True)


def measure(only=None, show=True):
    """[(id, ihlaller, üretilen metin)]. show: sonucu yazdır."""
    rows = []
    with tempfile.TemporaryDirectory() as folder:
        path = data.write_dataset(Path(folder) / 'eval_data.csv')
        config = ImportConfig(mapping=dict(data.COLUMNS), mapping_reviewed=True, currency='TRY', allow_returns=True)
        for case in golden_cases():
            if only and case['id'] not in only:
                continue
            result = produce(case['question'], CALLS[case['id']], path, config)
            text = result['text'].strip()
            found = problems(text, case) + shape_problems(result.get('buttons', []), result.get('chart'), case)
            rows.append((case['id'], found, text))
            if show:
                print(f"{'✓' if not found else '✗'} #{case['id']} {case['question']}")
                for problem in found:
                    print(f'    - {problem}')
    if show:
        print(f'\nGeçen: {sum(not found for _, found, _ in rows)}/{len(rows)}')
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(prog='python -m eval.golden', description=__doc__.splitlines()[0])
    parser.add_argument('--only', help='Yalnızca bu soru numaraları, ör. 1,14')
    parser.add_argument('--show', action='store_true', help='Üretilen cevapların metnini de yazdır')
    args = parser.parse_args(argv)
    only = {int(part) for part in args.only.split(',')} if args.only else None
    rows = measure(only)
    if args.show:
        for case_id, _, text in rows:
            print(f'\n===== #{case_id}\n{text}')
    return 0 if all(not found for _, found, _ in rows) else 1


if __name__ == '__main__':
    sys.exit(main())
