"""Kalite yargıcı: cevap altın cevap kalıbına uyuyor mu? (python -m eval --judge)

Doğruluk (passed) rakamın doğru olup olmadığını ölçer; bu modül cevabın işe yarar olup olmadığını ölçer.

13 Aralık 2026'da ölçütler altın cevap kalıbına (eval/ALTIN_CEVAPLAR.md) göre yeniden yazıldı. Eski 6 ölçütün 4'ü
bilgi eklemeyi ödüllendiriyordu ("öne çıkan bir şey söylüyor mu", "bugüne bağlıyor mu"); kısa ve seçici cevap düşük
puan alıyordu. 5 ilke artık yuvalara dağılır ve yargıç her yuvanın işini yapıp yapmadığına bakar:
  soru   cevap yuvası: ilk satır sorulanı tam cümleyle veriyor
  anlam  kıyas yuvası: rakamın iyi mi kötü mü olduğu için bir ölçü gerekiyorsa var ve iki tarafı belli
  not    not yuvası: en fazla bir not ve en önemlisi (rakamı yanlış gösteren eksik veri > zarar > nedeni)
  dugme  düğmeler: 1–2 tane, bu cevabın doğal devamı; öneri metinde değil düğmede
  acik   ilk kez kullanan biri tek okumada anlıyor (her % yanında tutar, "siz", tam cümle, teknik terim yok)
  sade   gereksiz bir şey yok: tekrar, genel teklif, hesap yöntemi anlatımı, sorulmamış ikinci not
"Güncel" ilkesi ayrıntıya gider; yargıç ölçmez. Satır sınırı ve yasak kalıplar kodla ölçülür (eval/golden.py,
eval/wording.py); yargıç anlamı ölçer.

Ayar (13 Aralık 2026): 5 altın vakanın yuvalı cevabı 6/6; aynı soruların eski yolla yazılan cevabı 2–5/6.

Yargıç kullanıcının ilk gördüğü ekranı görür: metin, düğme yazıları ve grafik türü. Model özeti varsa "Ayrıntılar:"
öncesi. 0/1 puan 1-10 ölçeğinden daha tutarlıdır; gerekçe puandan önce yazdırılır. Eval verisi sentetiktir, gerçek
satıcı verisi yargıca gitmez.
"""
import json
import re

from src.llm_openrouter import build_payload
from src.summary import DETAILS_HEADING

CRITERIA = {
    'soru': 'Sorulanı ilk satırda veriyor',
    'anlam': 'Gereken ölçüyü veriyor',
    'not': 'Tek ve en önemli not',
    'dugme': 'Düğmeler doğal devam',
    'acik': 'Tek okumada anlaşılıyor',
    'sade': 'Gereksiz bir şey yok',
}
MAX_SCORE = len(CRITERIA)
CHART_WORDS = {'line': 'çizgi (aylık seri)', 'hbar': 'yatay çubuk (sıralama)', 'pair': 'iki dönem yan yana çubuk',
               'bars': 'aylık çubuklar'}
JUDGE_PROMPT = """Bir satış analiz asistanının ekranını değerlendiriyorsun. Kullanıcı küçük bir e-ticaret satıcısı.
Ölçtüğün şey rakamın doğruluğu değil (o ayrıca kontrol ediliyor); ekranın işe yarar ve sade olup olmadığı.

Asistanın kalıbı: en fazla 4 satır metin (liste ve tablo satırları sayılmaz): 1) sorunun cevabı ve hüküm,
2–4) gerekiyorsa kıyas, iade ya da tek not; altında gerekiyorsa ürün tablosu. Altında 1–2 düğme (cevabın doğal devamı) ve gerekiyorsa bir grafik. Geri kalan her şey
"ayrıntı"dadır ve kullanıcı isterse açar; bu yüzden cevapta olmayan bir bilgi kendi başına eksik sayılmaz.

Her ölçüt için 1 (karşılıyor) veya 0 (karşılamıyor) ver. Emin değilsen 0 ver.

soru: İlk satır kullanıcının sorduğunu tam bir cümleyle veriyor mu? "Kaç sipariş" diyene sayı, "hangisi" diyene
  isimler, "trend" diyene aylar. Sorulan dönem dosyada yoksa bunu açıkça söylemek de cevaptır.
anlam: Rakamın iyi mi kötü mü, olağan mı olduğunu anlamak için bir ölçü gerekiyorsa veriyor mu (normal gün,
  önceki dönem, en yüksek / en düşük ay)? Kıyas varsa iki tarafı da belli mi (eski → yeni)? Ölçü gerekmiyorsa
  (dosyada olmayan dönem, kendisi zaten bir sıralama olan liste) ve gereksiz bir kıyas da yoksa 1.
not: En fazla bir not var mı ve o not en önemlisi mi? Öncelik: rakamı yanlış ya da eksik gösteren veri eksikliği
  (kaydı olmayan ay, dosyanın başlamadığı dönem) > zarar eden ürün > büyük bir değişimin nedeni. Bunlardan biri
  varken söylenmemişse 0; iki ayrı not varsa 0. Not gerekmiyorsa ve yoksa 1.
dugme: 1 veya 2 düğme var mı ve bu cevabın doğal devamı mı (sıralamada "tüm ürünler", zarar varsa "zarar eden
  ürünler", eksik veri varsa "dosya yükle")? Düğme yoksa, 2'den fazlaysa veya öneri metnin içine yazılmışsa
  ("Şunu da sorabilirsin", "göstereyim mi?") 0.
acik: Bu aracı ilk kez kullanan bir işletme sahibi tek okumada anlıyor mu? Şunlardan biri varsa 0: tutarı
  verilmemiş bir yüzde; neyin arttığı belli olmayan "arttı"; "16.690 TL satış, 2.860 TL kâr." gibi tam cümle
  olmayan not dili; teknik terim, İngilizce kelime, ISO tarih (2026-12-01) veya kod kalıntısı; "sen" ile "siz"
  karışık hitap; iki farklı okunabilen cümle.
sade: Gereksiz bir şey yok mu? Şunlardan biri varsa 0: aynı bilginin tekrarı; 3'ten fazla metin satırı (liste
  satırları hariç); hesabın nasıl yapıldığını anlatan cümleler ("Dayanak:", "sütunundan topladım"); tablo
  çizgisi; genel teklif; sorulmamış ve en önemlisi olmayan ikinci, üçüncü bilgi.

Örnek, soru "Dün kaç sipariş aldım?":
- Metin "Dün (7 Aralık Pazartesi) 4 sipariş aldınız, toplam 1.410 TL.\nNormalde günde 3–4 sipariş alıyorsunuz."
  Düğmeler: Siparişleri göster. Grafik: yok → hepsi 1 (toplam=6).
- Metin "7 Aralık 2026 Pazartesi: 4 sipariş, toplam 1.410 TL satış.\nSatılan ürünler: Vazo (3 adet, 780 TL), Kahve
  Fincanı (4 adet, 480 TL).\nÖnceki 4 haftanın kayıtlı gün ortalaması 3,3 sipariş; %22 fazla.\nŞunu da
  sorabilirsin: Vazo için aylık trend" Düğmeler: yok → soru=1, anlam=1, not=1; dugme=0 (öneri metinde), acik=0
  (not dili, tutarsız yüzde), sade=0 (4 satır, sorulmamış ürün listesi) (toplam=3).

Yalnızca şu biçimde tek bir JSON nesnesi yaz, başka hiçbir şey yazma:
{"gerekce": "en fazla 2 kısa cümle", "soru": 0, "anlam": 0, "not": 0, "dugme": 0, "acik": 0, "sade": 0}
"""
JSON_OBJECT = re.compile(r'\{.*\}', re.S)


def judged_part(text, summary=None):
    """Kullanıcının önce okuduğu kısım: geçen özet varsa yalnızca o, yoksa şablon cevabın tamamı."""
    if summary and summary.get('status') == 'ok' and f'\n\n{DETAILS_HEADING}\n' in text:
        return text.split(f'\n\n{DETAILS_HEADING}\n', 1)[0].strip()
    return text.strip()


def screen(answer, buttons=None, chart=None):
    """Yargıcın gördüğü ekran: metin, düğme yazıları, grafik türü. Düğmesi olmayan (eski yol) cevapta 'yok'."""
    chart_word = CHART_WORDS.get((chart or {}).get('type'), 'yok') if chart else 'yok'
    return (f'Metin:\n{answer}\n\nDüğmeler: {" · ".join(buttons) if buttons else "yok"}\n'
            f'Grafik: {chart_word}')


def build_judge_payload(question, answer, model=None, *, buttons=None, chart=None):
    payload = build_payload(JUDGE_PROMPT, f'Soru: {question.strip()}\n\nAsistanın ekranı:\n'
                            f'{screen(answer, buttons, chart)}', None, model)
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


def judge(question, text, summary=None, *, send, model=None, buttons=None, chart=None):
    """Bir ekranı 6 ölçüte göre puanla. send: OpenRouter gönderici (eval'de maliyeti kaydeden sarmalayıcı).
    buttons/chart: cevabın düğme yazıları ve grafiği (yuvalı cevapta; eski yolda yok)."""
    answer = judged_part(text, summary)
    if not answer:
        return {'status': 'error', 'note': 'boş cevap'}
    try:
        response = send(build_judge_payload(question, answer, model, buttons=buttons, chart=chart))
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
