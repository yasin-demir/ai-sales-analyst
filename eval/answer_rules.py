"""Cevap metninin okunabilirlik kuralları (17 Aralık 2026 kararı, eval/ALTIN_CEVAPLAR_TASLAK_16ARALIK.md Bölüm 1).

Kullanıcı her cevabı tek tek okuyup düzeltmek zorunda kalmasın diye kurallar burada makine ile denetlenir:
  1. "net", "brüt", "ciro" kelimeleri ve "sen" hitabı yok.
  2. Parantez içinde rakam yok (tarih dahil).
  3. Metinde en fazla 4 satır; bir satırda en fazla 3 rakam. Tarihler ("7 Aralık", "1–8 Kasım",
     "1 Haziran 2026") ve liste sıra numaraları sayılmaz. Görsel (tablo, grafik) denetlenmez: rakamlar orada durur.
  4. "en çok artan / düşen / azalan" neyin arttığını aynı cümlecikte söyler: "Satışı en çok artan ürün …",
     "Sipariş sayısı en çok azalan şehir …" (17 Aralık 2026: "En çok artan Bursa" ne arttığını söylemiyordu).
Yuvalı cevapların metnine eval de bu kuralları uygular (slot_text_problems): tablo satırları (" · ") hariç.
Hükmün veriden çıkması ve satış/iade kuralı metinden değil, seçim kodundan denetlenir.
"""
from pathlib import Path
import re

MONTHS = 'Ocak|Şubat|Mart|Nisan|Mayıs|Haziran|Temmuz|Ağustos|Eylül|Ekim|Kasım|Aralık'
DATE = re.compile(rf'\b\d{{1,2}}(?:\s*[–-]\s*\d{{1,2}})?\s+(?:{MONTHS})(?:\s+\d{{4}})?')
LIST_NUMBER = re.compile(r'^\s*\d+\.\s')
NUMBER = re.compile(r'\d[\d.,]*')
IN_PARENTHESES = re.compile(r'\([^)]*\d[^)]*\)')
BANNED = (
    ('"net" kelimesi', re.compile(r'\bnet\b', re.I)),
    ('"brüt" kelimesi', re.compile(r'\bbrüt\b', re.I)),
    ('"ciro" kelimesi', re.compile(r'\bciro\b', re.I)),
    ('"sen" hitabı', re.compile(r'\bsorabilirsin\b|\bsen\b', re.I)),
)
MOVER = re.compile(r'en çok (?:artan|düşen|azalan)', re.I)
MEASURE = re.compile(r'satış|sipariş|kâr|marj|adet|iade|komisyon|kargo|tutar|kesinti', re.I)
TABLE_LINE = re.compile(r' · ')
MAX_NUMBERS = 3
MAX_LINES = 4
EXAMPLES = Path(__file__).with_name('ALTIN_CEVAPLAR_TASLAK_16ARALIK.md')
BLOCK = re.compile(r'```text\n(.*?)\n```', re.S)


def numbers_in(line):
    """Satırdaki rakam sayısı; tarihler ve liste sıra numarası sayılmaz."""
    return len(NUMBER.findall(DATE.sub('', LIST_NUMBER.sub('', line))))


def problems(text):
    """Kurala uymayan her satır için okunur bir açıklama; kurallara uyan cevapta boş liste."""
    lines = [line for line in text.splitlines() if line.strip()]
    found = [f'metin {len(lines)} satır (en fazla {MAX_LINES})'] if len(lines) > MAX_LINES else []
    for line in lines:
        for name, pattern in BANNED:
            if pattern.search(line):
                found.append(f'yasak {name}: {line}')
        if IN_PARENTHESES.search(line):
            found.append(f'parantez içinde rakam: {line}')
        if numbers_in(line) > MAX_NUMBERS:
            found.append(f'satırda {numbers_in(line)} rakam (en fazla {MAX_NUMBERS}): {line}')
        for clause in re.split(r'[.;:](?=\s|$)', line):
            mover = MOVER.search(clause)
            if mover and not MEASURE.search(clause[:mover.start()]):
                found.append(f'neyin arttığı/düştüğü yazmıyor: {clause.strip()}')
    return found


def slot_text_problems(text):
    """Yuvalı cevabın metin satırları (tablo satırları hariç) için kural ihlalleri."""
    return problems('\n'.join(line for line in text.splitlines()
                               if line.strip() and not TABLE_LINE.search(line) and not LIST_NUMBER.match(line)))


def example_answers(path=EXAMPLES):
    """Altın cevap dosyasının örnek cevap metinleri (Bölüm 2); Bölüm 1'deki kalıp blokları dahil değil."""
    text = Path(path).read_text(encoding='utf-8')
    return BLOCK.findall(text.split('## Bölüm 2', 1)[1])
