"""Cevap metninin kurallı kontrolü: rakam doğru olsa bile cümle yanlış/yanıltıcı mı?

Araç doğruluğundan (passed) ayrı tutulur; raporda "Metin" uyarısı olarak görünür. Her kural, elle okumada
bulunmuş gerçek bir hatadan gelir (eval 2026-12-11):
- whole_file: süzülmüş sonuç için "dosyadaki satışın tamamı" (#4, #5, #15, #43).
- returns_note: iadeler düşüldüğü halde "iade kuralı uygulanmadı" (~45 cevap, 17 özet).
- unequal_days: farklı uzunlukta dönemler uyarısız kıyaslandı (#70, #75); özet uyarıyı atladı.
"""
from datetime import date
import re

RATIOS = {'margin', 'avg_order_value', 'return_rate'}
WHOLE_FILE = re.compile(r'dosyadaki (?:tüm|bütün) satış|dosyadaki satış (?:tutarının|adedinin) tamamı', re.I)
# "iade/iptal kuralı ayrıca uygulanmadı", "iade veya iptal düzeltmesi yapılmamıştır", "kural uygulanmadığı için"
RETURNS_NOT_APPLIED = re.compile(r'iade[^.\n]{0,30}(?:kural|düzeltme)[^.\n]{0,30}(?:uygulanma|yapılma)', re.I)
UNEQUAL_NOTE = 'gün sayısı farklı'
# Yuvalı cevap: kıyas, önceki dönemin aynı uzunluktaki başıyla yapıldı. Eski kalıp "aynı günlerine", 17 Aralık kalıbı
# "ilk 8 günde" (ya da "ilk günde"), para ve oran kalıbı "Kasım'ın aynı günlerinde" yazar.
ALIGNED_NOTE = re.compile(r'aynı günlerin(?:e|de)|ilk (?:\d+ )?günde')


def _days(period):
    return (date.fromisoformat(period['end']) - date.fromisoformat(period['start'])).days + 1


def _unequal(item):
    """Gün sayısı farklı ve ikisi de tam takvim ayı değil (31 günlük Ekim ile 30 günlük Eylül adil)."""
    before = item.get('compare_to')
    if not before or item.get('metric') in RATIOS:
        return False
    now = item['period']
    both_months = now.get('rule') == before.get('rule') == 'complete_month'
    return _days(now) != _days(before) and not both_months


def wording_problems(text, summary=None, items=(), v2=None):
    """Kullanıcının gördüğü metindeki kural ihlalleri (Türkçe açıklama listesi).

    text: kullanıcının gördüğü tam cevap (özet + ayrıntılar). summary: özet sonucu ({'status', 'text'}) veya None.
    items: araç sonuçları (period, compare_to, metric); eski raporlarda yoksa dönem kuralı atlanır.
    v2: cevabın v2 zarfı; durumu 'ok' olmayan sonuçta kıyas yapılmadığı için gün sayısı kuralı atlanır.
    """
    problems = []
    if match := WHOLE_FILE.search(text):
        problems.append(f'“{match.group(0)}”: süzülmüş sonuç dosyanın tamamı gibi anlatılıyor')
    if match := RETURNS_NOT_APPLIED.search(text):
        problems.append(f'“{match.group(0)}”: iade notu kurala/dosyaya bakmıyor')
    summary_text = summary['text'] if summary and summary.get('status') == 'ok' else ''
    states = [result['state'] for result in (v2 or {}).get('results', [])]
    for index, item in enumerate(items):
        if index < len(states) and states[index] != 'ok':  # kıyas yapılmadı (ör. insufficient_data): uyarı gereksiz
            continue
        if not _unequal(item):
            continue
        days = f"{_days(item['period'])} gün / {_days(item['compare_to'])} gün"
        if UNEQUAL_NOTE not in text.lower() and not ALIGNED_NOTE.search(text):
            problems.append(f'farklı uzunlukta dönemler ({days}) uyarısız kıyaslandı')
        elif summary_text and 'gün' not in summary_text:
            problems.append(f'özet farklı uzunlukta dönem uyarısını ({days}) atladı')
        break
    return problems
