"""Cümlede kısa ürün adı (27 Aralık 2026): Trendyol adları 6–12 kelime, iki satırlık cümleyi okunmaz yapıyor.

"Mira Parlak Gümüş Yandan Tokalı Kalın Topuklu Ayakkabı" → "Mira Parlak Gümüş". Aynı kelimelerle başlayan
başka ürün varsa ayrılana kadar kelime eklenir; ayrılmıyorsa ad tam kalır. Yalnızca cümleler kısalır: tablo satırları
(" · "), grafik ve ayrıntı tam adı yazar.
"""
import re

SHORT_WORDS = 3
KEPT_WORDS = 5  # bu kadar kelimelik ad zaten okunur ve ürünün ne olduğu sondadır: "Siyah Deri Kadın Çanta"
LOOSE_END = re.compile(r'(?:\W|\b(?:ve|ile|için|\d+))$', re.I)  # "Selva Çizme 5", "Bardak ve" diye bitmesin
VOWEL = re.compile('[aıoueiöüAIOUEİÖÜ]')


def short_names(names):
    """{tam ad: kısa ad}, yalnızca kısalanlar. names: mağazanın ürün adları."""
    words = {name: name.split() for name in {str(name) for name in names}}
    starts = {}
    for parts in words.values():
        for count in range(SHORT_WORDS, len(parts) + 1):
            key = tuple(parts[:count])
            starts[key] = starts.get(key, 0) + 1
    short = {}
    for name, parts in words.items():
        if len(parts) <= KEPT_WORDS:
            continue
        for count in range(SHORT_WORDS, len(parts)):
            text = ' '.join(parts[:count])
            if starts[tuple(parts[:count])] == 1 and not LOOSE_END.search(text):
                short[name] = text
                break
    return short


def shorten(text, names):
    """Cümlelerdeki uzun adları kısalt. Addan sonraki "da / de" kısa ada uyar: "Ayakkabı da" → "Gümüş de"."""
    short = short_names(names)
    if not text or not short:
        return text
    found = re.compile('(?<!\\w)(' + '|'.join(re.escape(name) for name in sorted(short, key=len, reverse=True))
                       + r')(?!\w)( d[ae](?= ))?')

    def replace(match):
        name = short[match[1]]
        if not match[2]:
            return name
        vowels = VOWEL.findall(name)
        return name + (' da' if vowels and vowels[-1] in 'aıouAIOU' else ' de' if vowels else match[2])
    return '\n'.join(line if ' · ' in line else found.sub(replace, line) for line in text.split('\n'))
