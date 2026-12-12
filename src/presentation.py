"""Kısa sunum: kullanıcının önce gördüğü cevap (v2 planı 5. adım).

Sorun (12 Aralık 2026): kullanıcı aynı bilgiyi iki kez görüyordu — modelin 5 cümlelik paragrafı ve altında uzun
şablon (Dayanak, tablo, Analiz maddeleri). Yeni düzen:

  ana cümle                       sorunun cevabı, tek satır
  • en fazla 2 isteğe bağlı madde  paket satırlarından (rol: list, context, highlight, since)
  ⚠ uyarılar                      her zaman: zarar, kaydı olmayan ay
  Not: ...                        tek satır: dosyanın başı, "bugün" sayılan gün, kârın kaynağı
  Şunu da sorabilirsin: “...”

Yapıyı Python kurar; zorunlu kısım (ana rakam, uyarılar) modelden bağımsızdır. İki yol:
  A (python_lead/python_picks)  ana cümle ve madde seçimi sabit kurallarla. Model kapalıyken veya model
                                başarısız olduğunda kullanılır (yedek).
  B (choose_with_model)          model sorunun diline uygun ana cümleyi yazar ve maddelerden en fazla 2'sini seçer.
                                Ana cümle sayı bekçisinden geçer; geçmezse A kullanılır.
Şablonun tamamı kaybolmaz: 'details' alanında durur, sohbette "göster" ile açılır.

Kapsam: şimdilik tek sonuçlu, süzgeçsiz, tek dönem toplamı ve tek gün soruları (paketi olan). Karşılaştırma,
sıralama ve trend eski şablonla gösterilir.
"""
from datetime import date
import json
import re

from .answer_package import LABEL, PERCENT, fmt
from .answer_v2_text import day_words, period_words
from .package_line import role
from .query_trend import MONTH_NAMES
from .summary import SCALE_WORD, WORD_RATIO, numbers, unknown_numbers

# 'day' seçenek değildir: ana cümleyle aynı şeyi söyler (12 Aralık eval #13: "Dün 4 sipariş aldın" + aynı gün
# satırı). Satış sorusunda ana cümlenin kendisidir; diğer ölçülerde modele yalnızca bağlam olarak gider.
OPTIONAL = ('list', 'context', 'highlight', 'since', 'since_flat')
PRIORITY = ('list', 'context', 'since', 'highlight')  # A'nın seçim sırası; since_flat yeni bir şey söylemez
MAX_PICKS = 2
MAX_LEAD_CHARS = 220
WEEKDAYS = ('Pazartesi', 'Salı', 'Çarşamba', 'Perşembe', 'Cuma', 'Cumartesi', 'Pazar')
# "Bugün" sayılan günün söylenmesi gereken dönem biçimleri: kullanıcı takvime göre sorar, hesap dosyanın son gününe göre.
RELATIVE = ('relative_day', 'relative_month', 'last_n', 'year_to_date', 'same_days_last_month')
DETAILS_HINT = 'Hesabın ayrıntıları için “göster” yaz.'
DETAIL_PHRASES = ('göster', 'ayrıntılar', 'ayrıntıları göster', 'evet', 'evet göster', 'detay', 'detaylar')
JSON_OBJECT = re.compile(r'\{.*\}', re.S)


# --- Hangi cevaplar ------------------------------------------------------------------------------------------------

def presentable(results, v2):
    """Kısa sunum yalnızca tek, süzgeçsiz, başarılı bir dönem toplamında (tek gün dahil) kullanılır."""
    if len(results) != 1 or not v2 or v2.get('status') != 'answered':
        return False
    item, state = results[0], (v2.get('results') or [{}])[0].get('state')
    return (state == 'ok' and (item.get('answer') or {}).get('status') == 'ok' and bool(item.get('package'))
            and not item.get('filters') and 'compare_to' not in item and not item.get('group_by')
            and not item.get('breakdown') and main_value(item) is not None)


def main_value(item):
    answer, metric = item.get('answer') or {}, item.get('metric')
    if metric == 'sales':
        return answer['sales_totals'][0]['amount'] if answer.get('sales_totals') else None
    if metric == 'profit':
        return answer['profit_totals'][0]['profit'] if answer.get('profit_totals') else None
    if metric == 'units':
        return answer.get('sales_quantity')
    if metric == 'orders':
        return answer.get('order_count')
    ratios = answer.get('ratios') or []
    return ratios[0]['value'] if ratios and metric in LABEL else None


# --- Parçalar ------------------------------------------------------------------------------------------------------

def _effective(item, coverage):
    """Hesaba giren dönem: dosyanın dışına taşan kısım kırpılır (yılbaşından beri → dosyanın ilk günü)."""
    start, end = item['period']['start'], item['period']['end']
    if coverage:
        start, end = max(start, coverage['file']['start']), min(end, coverage['file']['end'])
    return date.fromisoformat(start), date.fromisoformat(end)


def _when(start, end):
    if start == end:
        return f'{day_words(start)} {WEEKDAYS[start.weekday()]}'
    return period_words(start, end)


def python_lead(item, coverage, unit='TL'):
    """A'nın ana cümlesi: 'Eylül – Kasım 2026: toplam kâr 31.715 TL.' Tek gün satış sorusunda paketin gün satırı
    (sipariş sayısıyla) zaten bu cümledir."""
    day = next((text for text in item['package'] if role(text) == 'day'), None)
    if day and item['metric'] == 'sales':
        return str(day)
    metric, value = item['metric'], main_value(item)
    when = _when(*_effective(item, coverage))
    if metric == 'profit' and value < 0:
        return f'{when}: toplam zarar {fmt(metric, -value, unit)}.'
    if metric == 'units':
        return f'{when}: {fmt(metric, value, unit)} ürün satıldı.'
    if metric == 'orders':
        return f'{when}: {fmt(metric, value, unit)} alındı.'
    label = {'sales': 'toplam satış', 'profit': 'toplam kâr'}.get(metric, LABEL[metric])
    return f'{when}: {label} {fmt(metric, value, unit)}.'


def options(item):
    """İsteğe bağlı maddeler."""
    return [str(text) for text in item['package'] if role(text) in OPTIONAL]


def day_detail(item, lead):
    """Tek gün satırı ana cümle değilse (sipariş, kâr, adet sorusu) modele bağlam olarak gider: seçilemez."""
    day = next((str(text) for text in item['package'] if role(text) == 'day'), None)
    return day if day != lead else None


def clipped_range(item, coverage):
    """Dönem dosyanın başına göre kırpıldıysa hesaba giren aralık ('1 Haziran 2026 – 8 Aralık 2026'), yoksa None.
    12 Aralık eval #8: model "Yılbaşından beri 377.440 TL" yazdı; dosya 1 Haziran'da başlıyor."""
    if not coverage or item['period']['start'] >= coverage['file']['start']:
        return None
    return _when(*_effective(item, coverage))


def python_picks(item):
    """A: sabit öncelik — sorunun listesi, ölçüt, kayda değer gidişat, öne çıkan; en fazla 2."""
    roles = [role(text) for text in item['package'] if role(text) in OPTIONAL]
    picked = []
    for wanted in PRIORITY:
        picked += [index for index, name in enumerate(roles) if name == wanted and index not in picked][:1]
    return picked[:MAX_PICKS]


def warnings(item, coverage):
    """Her zaman gösterilen uyarılar: paketteki ⚠ zarar satırları ve kaydı olmayan aylar."""
    lines = [str(text) for text in item['package'] if role(text) == 'warning']
    missing = (coverage or {}).get('months_without_records') or []
    if missing:
        months = ', '.join(_month_words(month) for month in missing)
        lines.append(f'⚠ {months} için dosyada hiç kayıt yok. O ayda satış olduysa bu rakam eksik; o ayın '
                     f'verisini de yükle.')
    return lines


def _month_words(month):
    year, number = month.split('-')
    return f'{MONTH_NAMES[int(number) - 1]} {year}'


def note(item, coverage):
    """Tek satırlık not: dosyanın başlangıcı (kırpıldıysa), "bugün" sayılan gün, kârın kaynağı, ayrıntılar."""
    parts = []
    if coverage and item['period']['start'] < coverage['file']['start']:
        parts.append(f'Dosyan {day_words(coverage["file"]["start"])} tarihinde başlıyor; öncesi hesapta yok.')
    if coverage and (item.get('request') or {}).get('period', {}).get('type') in RELATIVE:
        parts.append(f'“Bugün” olarak dosyandaki son günü ({day_words(coverage["file"]["end"])}) aldım.')
    if item['metric'] in ('profit', 'margin'):
        parts.append('Kâr, dosyandaki kâr sütunundan; hangi giderlerin düşüldüğü dosyada yazmıyor.')
    parts.append(DETAILS_HINT)
    return 'Not: ' + ' '.join(parts)


def suggestion(item):
    return next((str(text) for text in item['package'] if role(text) == 'suggest'), None)


def compose(lead, picked, warning_lines, note_line, suggest_line):
    body = [f'• {text}' for text in picked] + warning_lines
    blocks = [lead, '\n'.join(body), note_line, suggest_line or '']
    return '\n\n'.join(block for block in blocks if block)


# --- B: model ------------------------------------------------------------------------------------------------------

PRESENT_PROMPT = """Sen bir satış analiz asistanısın. Kullanıcı küçük bir işletme sahibi. Sana sorusu ve Python'un
hesapladığı sonuç verilir: ana rakam, numaralı ek bilgiler ve her durumda ayrıca gösterilecek uyarılar.

Görevin iki şey:
1. "giris": soruyu doğrudan cevaplayan TEK bir Türkçe cümle (en fazla 200 karakter). Ana rakamı mutlaka yaz.
   Sorunun diline uy: "ne sattım" diyene ne satıldığını, "ne kadar" diyene tutarı söyle. Kullanıcıya "sen" diye
   hitap et ("sattın", "kâr ettin").
2. "secim": numaralı ek bilgilerden, bu soruyu soran işletme sahibi için en önemli olanları seç: en fazla 2 numara,
   önem sırasıyla. Giriş cümlesinde zaten söylediğini seçme. Yeni bir şey söylemeyen bilgiyi seçme. Hiçbiri
   gerekmiyorsa boş liste.

Kurallar:
- Rakamları verilen metinde yazıldığı gibi aynen yaz. Yeni rakam, oran, fark veya toplam hesaplama; 'yarısı',
  'iki katı' gibi kesir ve kat yazma.
- Uyarıları giriş cümlesine yazma; onlar ayrıca gösterilecek.
- Sebep, tahmin veya tavsiye yazma. Markdown kullanma.

Yalnızca şu biçimde tek bir JSON nesnesi yaz, başka hiçbir şey yazma:
{"giris": "...", "secim": [1, 2]}
"""


def model_material(question, lead, option_lines, warning_lines, *, detail=None, covered=None):
    numbered = '\n'.join(f'{index}. {text}' for index, text in enumerate(option_lines, 1)) or '(yok)'
    shown = '\n'.join(f'- {text}' for text in warning_lines) or '(yok)'
    head = f'Soru: {question.strip()}\n\nAna rakam: {lead}'
    if detail:
        head += f'\nO günün özeti (seçilemez, istersen girişte kullan): {detail}'
    if covered:
        head += (f'\nDönem: dosya sorulan dönemin başını kapsamıyor; hesap yalnızca {covered} dönemine ait. '
                 f'Giriş cümlesinde bu tarih aralığını aynen yaz.')
    return f'{head}\n\nEk bilgiler:\n{numbered}\n\nHer durumda ayrıca gösterilecek uyarılar:\n{shown}'


def build_present_payload(material, model=None):
    from .llm_openrouter import build_payload
    payload = build_payload(PRESENT_PROMPT, material, None, model)
    payload['reasoning'] = {'enabled': False}  # seçim ve tek cümle; düşünme gerekmiyor (summary.py ile aynı karar)
    return payload


def parse_choice(response, *, lead, material, question, option_count, covered=None):
    """Modelin cevabı → (giriş cümlesi, seçilen 0 tabanlı sıralar, None) ya da ('', [], ret nedeni)."""
    if not isinstance(response, dict) or 'error' in response:
        return '', [], 'model_error'
    try:
        choice = response['choices'][0]
        if choice.get('finish_reason') != 'stop':
            return '', [], 'incomplete'
        data = json.loads(JSON_OBJECT.search(choice['message']['content']).group(0))
        text, picks = ' '.join(str(data['giris']).split()), data['secim']
    except (KeyError, IndexError, TypeError, AttributeError, ValueError):
        return '', [], 'not_json'
    if not text:
        return '', [], 'empty'
    if len(text) > MAX_LEAD_CHARS:
        return text, [], 'too_long'
    if SCALE_WORD.search(text):
        return text, [], 'scale_word'
    unknown = unknown_numbers(text, material, question)
    if unknown:
        return text, [], 'unknown_numbers: ' + ', '.join(unknown)
    if WORD_RATIO.search(text):
        return text, [], 'word_ratio: ' + WORD_RATIO.search(text).group(0)
    if not numbers(lead) & numbers(text):
        return text, [], 'no_main_number'  # ana rakamı söylemeyen giriş soruyu cevaplamaz
    if covered and ' '.join(covered.split(' – ')[0].split()[:2]) not in text:  # "1 Haziran" ("1 Haziran'dan" da olur)
        return text, [], 'clipped_range'  # dosya sorulan dönemin başını kapsamıyor; giriş bunu gizlememeli
    if (not isinstance(picks, list) or len(picks) > MAX_PICKS or len(set(map(str, picks))) != len(picks)
            or not all(isinstance(p, int) and not isinstance(p, bool) and 1 <= p <= option_count for p in picks)):
        return text, [], 'bad_picks'
    return text, [p - 1 for p in picks], None


def choose_with_model(question, lead, option_lines, warning_lines, *, send, model=None, detail=None, covered=None):
    """B: {'status': 'ok' | 'rejected' | 'error', 'text': giriş, 'picks': [...], 'reason', 'draft'}.
    Biçim summary.summarize ile aynı: eval istatistikleri ve rapor aynı alanları okur."""
    material = model_material(question, lead, option_lines, warning_lines, detail=detail, covered=covered)
    try:
        response = send(build_present_payload(material, model))
    except (RuntimeError, ValueError, OSError):
        return {'status': 'error', 'text': '', 'picks': [], 'reason': 'model_unreachable', 'draft': ''}
    text, picks, reason = parse_choice(response, lead=lead, material=material, question=question,
                                       option_count=len(option_lines), covered=covered)
    if reason:
        return {'status': 'rejected', 'text': '', 'picks': [], 'reason': reason, 'draft': text}
    return {'status': 'ok', 'text': text, 'picks': picks, 'reason': '', 'draft': text}


# --- Birleştirme ---------------------------------------------------------------------------------------------------

def present(question, results, v2, *, use_model=False, send=None, model=None):
    """(kısa metin, model sonucu ya da None). use_model=False → A; True → B, başarısızsa A."""
    item = results[0]
    coverage = (v2.get('results') or [{}])[0].get('coverage')
    lead = python_lead(item, coverage)
    option_lines, warning_lines = options(item), warnings(item, coverage)
    picks, outcome = python_picks(item), None
    if use_model:
        outcome = choose_with_model(question, lead, option_lines, warning_lines, send=send, model=model,
                                    detail=day_detail(item, lead), covered=clipped_range(item, coverage))
        if outcome['status'] == 'ok':
            lead, picks = outcome['text'], outcome['picks']
    text = compose(lead, [option_lines[index] for index in picks], warning_lines, note(item, coverage),
                   suggestion(item))
    return text, outcome
