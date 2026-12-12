"""Kalite yargıcı: cevap "akıllı bir asistan" gibi mi? (python -m eval --judge)

Doğruluk (passed) rakamın doğru olup olmadığını ölçer; bu modül cevabın işe yarar olup olmadığını ölçer.
Kullanıcıyla 11 Aralık 2026'da kabul edilen 5 ilke ve 12 Aralık'ta eklenen "açık" ölçütü, her biri 0 veya 1 puan
(toplam 0-6):
  soru      asıl soruyu cevaplıyor ("ne sattım" → ürünler; "nasıl" → yön ve büyüklük)
  anlam     rakama bir ölçüte göre anlam veriyor (normal gün, önceki dönem, toplam içindeki yer)
  one_cikan sorulmamış ama önemli bir şey söylüyor (ciroyu taşıyan, zarar, sıra dışı değer)
  guncel    sonucu bugüne veya gidişe bağlıyor
  sonraki   soruya özgü somut bir sonraki soru veya adım öneriyor
  acik      ilk kez kullanan bir işletme sahibi tek okumada anlıyor (her % yanında tutar, kıyasta iki taraf)
"Açık" ötekilerden bağımsızdır: kısa ve boş bir cevap açık olabilir, dolu bir cevap karışık olabilir.

Yargıç yalnızca kullanıcının önce okuduğu kısmı görür: özet varsa "Ayrıntılar:" öncesi, yoksa şablonun tamamı.
0/1 puan 1-10 ölçeğinden daha tutarlıdır; gerekçe puandan önce yazdırılır (kısa düşünme). Eval verisi
sentetiktir, gerçek satıcı verisi yargıca gitmez.
"""
import json
import re

from src.llm_openrouter import build_payload
from src.summary import DETAILS_HEADING

CRITERIA = {
    'soru': 'Asıl soruyu cevaplıyor',
    'anlam': 'Rakama anlam veriyor',
    'one_cikan': 'Öne çıkan bir şey söylüyor',
    'guncel': 'Bugüne / gidişe bağlıyor',
    'sonraki': 'Sonraki adımı öneriyor',
    'acik': 'Tek okumada anlaşılıyor',
}
MAX_SCORE = len(CRITERIA)
JUDGE_PROMPT = """Bir satış analiz asistanının cevabını değerlendiriyorsun. Kullanıcı küçük bir e-ticaret satıcısı.
Ölçtüğün şey rakamın doğruluğu değil (o ayrıca kontrol ediliyor); cevabın akıllı bir asistan gibi işe yarayıp
yaramadığı. Her ilke için 1 (karşılıyor) veya 0 (karşılamıyor) ver. Emin değilsen 0 ver.

soru: Kullanıcının asıl sorduğunu cevaplıyor mu? "Ne sattım" diyene ürünler, "nasıl gidiyor" diyene yön ve
  büyüklük, "hangisi" diyene isimler gerekir. Yalnızca bir toplam tutar vermek "ne sattım"ı cevaplamaz.
anlam: Rakamı bir ölçüte göre yorumluyor mu? Normal bir güne/aya, önceki döneme veya toplam içindeki paya göre
  iyi mi, kötü mü, olağan mı söylüyor. Yalnızca rakamı tekrar etmek 0.
one_cikan: Sorulmamış ama satıcı için önemli bir şey söylüyor mu? Ciroyu taşıyan ürün, zarar eden ürün, sıra dışı
  bir değer, bir risk. Veri eksikliği uyarısı (eksik ay, kısmi ay) tek başına 1 sayılmaz.
guncel: Sonucu bugüne veya gidişe bağlıyor mu? "O günden beri", "son haftalarda", "artış sürüyor" gibi.
sonraki: Bu soruya özgü somut bir sonraki soru veya adım öneriyor mu? "Başka sorunuz var mı" veya "tabloyu
  göstereyim mi" gibi genel teklifler 0.
acik: Bu aracı ilk kez kullanan bir işletme sahibi cevabı tek okumada, geri dönmeden anlıyor mu? Diğer ilkelerden
  bağımsız puanla: kısa ve basit bir cevap açık olabilir, bilgi dolu bir cevap karışık olabilir. Şunlardan biri
  varsa 0: tutarı verilmemiş bir yüzde ("%12 düştü" ama kaç TL'den kaç TL'ye belli değil); iki tarafı belli olmayan
  bir kıyas (neyle kıyaslandığı veya eski değer yok); tek cümleye sıkıştırılmış birden fazla rakam ve fikir;
  açıklanmamış teknik terim, İngilizce kelime veya kod/markdown kalıntısı; aynı şeye farklı rakamlar veya iki
  farklı okunabilen cümle.

Örnek, soru "7 gün önce ne sattım?":
- "7 gün önce, yani 1 Aralık'ta toplam 5.230 TL satış yapmışsınız." → yalnızca acik=1 (toplam=1): anlaşılır ama
  boş.
- "1 Aralık Salı 4 siparişte 5.230 TL sattınız. Kasım'da ortalama bir gün 2.700 TL idi; bu gün neredeyse 2 katı.
  Cironun çoğu (3.100 TL) tek bir Avize satışından geldi. O gün 3 Çaydanlık sattınız ama 120 TL zarar ettiniz.
  O günden beri satışlar sakin. Şunu da sorabilirsin: Çaydanlık neden zarar ediyor?" → hepsi 1 (toplam=6).
- Aynı bilgiler "1 Aralık: 5.230 TL (Kasım ort. +%94, Avize %59, Çaydanlık -120), sonrası sakin; Çaydanlık neden
  zarar ediyor?" diye sıkıştırılırsa → acik=0, diğerleri 1 (toplam=5).

Yalnızca şu biçimde tek bir JSON nesnesi yaz, başka hiçbir şey yazma:
{"gerekce": "en fazla 2 kısa cümle", "soru": 0, "anlam": 0, "one_cikan": 0, "guncel": 0, "sonraki": 0, "acik": 0}
"""
JSON_OBJECT = re.compile(r'\{.*\}', re.S)


def judged_part(text, summary=None):
    """Kullanıcının önce okuduğu kısım: geçen özet varsa yalnızca o, yoksa şablon cevabın tamamı."""
    if summary and summary.get('status') == 'ok' and f'\n\n{DETAILS_HEADING}\n' in text:
        return text.split(f'\n\n{DETAILS_HEADING}\n', 1)[0].strip()
    return text.strip()


def build_judge_payload(question, answer, model=None):
    payload = build_payload(JUDGE_PROMPT, f'Soru: {question.strip()}\n\nAsistanın cevabı:\n{answer}', None, model)
    payload['reasoning'] = {'enabled': False}  # gerekçe alanı yeterli; düşünme token'ı 2048'i yiyebiliyor
    return payload


def parse_verdict(response):
    """Model cevabından {'status': 'ok', 'scores', 'total', 'note'} ya da {'status': 'error', 'note'}."""
    try:
        content = response['choices'][0]['message']['content']
        data = json.loads(JSON_OBJECT.search(content).group(0))
        scores = {}
        for key in CRITERIA:
            value = data[key]
            if value not in (0, 1, True, False):
                raise ValueError(key)
            scores[key] = int(value)
    except (KeyError, IndexError, TypeError, AttributeError, ValueError):
        return {'status': 'error', 'note': 'yargıç cevabı okunamadı'}
    return {'status': 'ok', 'scores': scores, 'total': sum(scores.values()),
            'note': str(data.get('gerekce', '')).strip()}


def judge(question, text, summary=None, *, send, model=None):
    """Bir cevabı 6 ölçüte göre puanla. send: OpenRouter gönderici (eval'de maliyeti kaydeden sarmalayıcı)."""
    answer = judged_part(text, summary)
    if not answer:
        return {'status': 'error', 'note': 'boş cevap'}
    try:
        response = send(build_judge_payload(question, answer, model))
    except (RuntimeError, ValueError, OSError):
        return {'status': 'error', 'note': 'yargıca ulaşılamadı'}
    return parse_verdict(response)


def quality_stats(rows):
    """Raporun üst satırı: ortalama puan, her ilkeyi karşılayan cevap oranı, grup ortalamaları."""
    judged = [row for row in rows if (row.get('quality') or {}).get('status') == 'ok']
    if not judged:
        return {'judged': 0, 'average': 0, 'criteria': {}, 'groups': {}, 'errors': len(rows)}
    criteria = {key: sum(row['quality']['scores'][key] for row in judged) for key in CRITERIA}
    groups = {}
    for row in judged:
        groups.setdefault(row['group'], []).append(row['quality']['total'])
    return {'judged': len(judged), 'average': round(sum(row['quality']['total'] for row in judged) / len(judged), 2),
            'criteria': criteria, 'groups': {g: round(sum(v) / len(v), 2) for g, v in groups.items()},
            'errors': sum(1 for row in rows if (row.get('quality') or {}).get('status') == 'error')}
