"""P3b kısa model özeti ve sayı bekçisi.

Akış (yöntem A): query araçları her zamanki gibi çalışır ve Python şablon cevabı yazar. Özet açıksa modele tek bir
ek istek gider: soru + şablon cevabın modele gidecek kısmı. Model 1-3 cümlelik bir Türkçe özet yazar.

Sayı bekçisi: özetteki her rakam, modele gönderilen sonuçta veya soruda değer olarak birebir geçmeli
("1.500 TL" ile "1500 TL", "%60" ile "%60,00" aynı değer sayılır). Tek bir rakam tutmazsa, model hata verirse
veya cevap biçimi bozuksa özet atılır ve kullanıcı yalnızca şablon cevabı görür. Yani model yanlış bir rakam
söyleyemez; en kötü durumda özet görünmez.

Gizlilik: modele dosyanın satırları gitmez. Giden şey hesaplanmış sonuçtur (toplamlar, sıralamadaki grup adları
ve değerleri). Dosya adı ve sütun adlarını içeren "Dayanak:" paragrafları çıkarılır. Özet SALES_SUMMARY=off
ayarıyla veya terminalde --no-summary ile kapatılır.
"""
from decimal import Decimal, InvalidOperation
import os
import re

from .llm_openrouter import build_payload, load_env_file, send

SUMMARY_PROMPT = """Sen bir satış analiz asistanısın. Sana kullanıcının sorusu ve Python'un hesapladığı sonuç verilir.
Sonucu kullanıcıya kısa bir Türkçe özetle anlat: 1-3 cümle ('Analiz' bölümü varsa en fazla 5 cümle).
- Yalnızca verilen sonuçtaki bilgileri kullan; sonuçta olmayan bir şey söyleme.
- Rakamları sonuçta yazıldığı gibi aynen kopyala (örneğin 1.500 TL, %60,00). Yuvarlama ve yeni hesap yapma:
  sonuçta yazmayan bir fark, oran, toplam veya 'kat' üretme. Rakamı yazıyla yazma, 'bin' veya 'milyon' kullanma.
- Payı veya farkı kesirle anlatma ('yarısı', 'dörtte biri', 'iki katı'); sonuçtaki yüzdeyi yaz.
- Her rakamı sonuçta bağlı olduğu şeyle kullan: genel toplamı bir grubun toplamı gibi, ürün sayısını satılan
  adet gibi yazma.
- Önce sorunun doğrudan cevabını ver. 'Öne çıkanlar' varsa en önemlisini ekle.
- 'Analiz' bölümü varsa: önce sorunun cevabını ver (tek gün sorusunda o gün ne satıldığı). Sonra Analiz
  maddelerinden en önemli 2-3'ünü seç: önceki döneme veya ortalamaya göre durum, sıradaki yeri, değişimi
  yaratan veya toplamı taşıyan ürün, ⚠ zarar, o dönemden bu yana. 'O günden/dönemden bu yana' veya 'Bu ay'
  maddesi 'yüksek' veya 'düşük' diyorsa onu mutlaka ekle; satıcı bugünü merak eder. 'Eşit gün kıyası' varsa
  onu tam dönem kıyası yerine kullan. Ürün listesini kısalt: en fazla 3 ürün say.
  'Şunu da sorabilirsin' satırını en sona olduğu gibi ekle (bu satır tavsiye sayılmaz).
- Sonuçta uyarı varsa (⚠, eksik ay, kısmi ay) bunu bir cümleyle belirt.
- Sebep, tahmin veya tavsiye yazma.
- Düz metin yaz: başlık, madde işareti, tablo veya markdown kullanma.
"""
MAX_CHARS = 600  # 3 cümleyi aşan bir cevap özet değildir; şablon zaten ayrıntıyı veriyor
PACKAGE_MAX_CHARS = 800  # 'Analiz' varken 5 cümle ve öneri sorusu (answer_package.py)
PACKAGE_HEADING = 'Analiz:'
NUMBER = re.compile(r'\d+(?:[.,]\d+)*')
SCALE_WORD = re.compile(r'\d\s*(?:bin|milyon|milyar)\b', re.IGNORECASE)
# Yazıyla söylenen oranlar: bekçi rakamı göremez, model de hesaplamış olur. 11 Aralık 2026 eval'inde %24,35 pay
# "dörtte birinden fazlası" diye yazıldı. 'katkı' gibi kelimeler eşleşmez: 'kat'tan sonra sınır veya ı/ın gelmeli.
WORD_RATIO = re.compile(r'(?<!\w)(?:yarı\w*|çeyre\w*|(?:ikide|üçte|dörtte|beşte|onda) bir\w*|kat(?:ı\w*|ın\w*)?(?!\w))',
                        re.IGNORECASE)
DETAILS_HEADING = 'Ayrıntılar:'
OFF_VALUES = ('0', 'off', 'false', 'no', 'kapalı', 'kapali', 'hayır', 'hayir')


def summary_enabled():
    """Varsayılan açık. .env veya ortamda SALES_SUMMARY=off yazılırsa modele özet isteği gitmez."""
    load_env_file()
    return os.environ.get('SALES_SUMMARY', 'on').strip().lower() not in OFF_VALUES


def model_material(text):
    """Şablon cevabın modele gidecek kısmı: dosya adı ve sütun adlarını içeren 'Dayanak:' paragrafları çıkarılır."""
    paragraphs = [part for part in text.split('\n\n') if not part.lstrip().startswith('Dayanak:')]
    return '\n\n'.join(paragraphs).strip()


def number_value(token):
    """Türkçe yazılmış bir rakamın değeri: '1.500' → 1500, '60,00' → 60.00, '2026' → 2026. Okunamazsa None."""
    if ',' in token:
        token = token.replace('.', '').replace(',', '.')  # nokta binlik, virgül ondalık
    elif re.fullmatch(r'\d{1,3}(?:\.\d{3})+', token):
        token = token.replace('.', '')
    try:
        return Decimal(token)
    except InvalidOperation:
        return None


def numbers(text):
    return {number_value(token) for token in NUMBER.findall(text)} - {None}


def unknown_numbers(summary, *sources):
    """Özette geçen ama kaynaklarda (sonuç, soru) değer olarak geçmeyen rakamlar. Boş liste = bekçi geçti."""
    allowed = set().union(*(numbers(source) for source in sources))
    return [token for token in NUMBER.findall(summary) if number_value(token) not in allowed]


def build_summary_payload(question, material, model=None):
    content = f'Soru: {question.strip()}\n\nHesaplanan sonuç:\n{material}'
    payload = build_payload(SUMMARY_PROMPT, content, None, model)
    # Düşünme kapalı. 11 Aralık 2026 eval'inde (--summary) açıkken 75 özetin 10'u max_tokens içinde düşünürken
    # kesildi (#57'de 1825 düşünme token'ı). Kapalıyken aynı sorular ~130 token'da tamamlandı; özet bir kopyalama
    # işi, akıl yürütme gerektirmiyor.
    payload['reasoning'] = {'enabled': False}
    return payload


def summarize(question, text, *, model=None, transport=None):
    """Şablon cevap için kısa özet iste ve sayı bekçisinden geçir.

    Dönen sözlük: {'status': 'ok' | 'rejected' | 'error', 'text': özet (yalnızca ok'ta), 'reason': neden,
    'draft': modelin yazdığı metin}. draft reddedilen özette de dolu kalır; kullanıcıya hiç gösterilmez, yalnızca
    eval raporunda neyin neden reddedildiğini incelemek içindir.
    """
    material = model_material(text)
    if not material:
        return {'status': 'rejected', 'text': '', 'reason': 'empty_material', 'draft': ''}
    try:
        response = (transport or send)(build_summary_payload(question, material, model))
    except (RuntimeError, ValueError, OSError):
        return {'status': 'error', 'text': '', 'reason': 'model_unreachable', 'draft': ''}
    summary, reason = _summary_text(response)
    if reason is None and len(summary) > (PACKAGE_MAX_CHARS if PACKAGE_HEADING in material else MAX_CHARS):
        reason = 'too_long'
    if reason is None and SCALE_WORD.search(summary):
        reason = 'scale_word'
    if reason is None:
        unknown = unknown_numbers(summary, material, question)
        if unknown:
            reason = 'unknown_numbers: ' + ', '.join(unknown)
    if reason is None and WORD_RATIO.search(summary):
        reason = 'word_ratio: ' + WORD_RATIO.search(summary).group(0)
    if reason is not None:
        return {'status': 'rejected', 'text': '', 'reason': reason, 'draft': summary}
    return {'status': 'ok', 'text': summary, 'reason': '', 'draft': summary}


def _summary_text(response):
    """OpenAI formatındaki cevaptan özet metnini al. (metin, None) ya da ('', ret nedeni)."""
    if not isinstance(response, dict) or 'error' in response:
        return '', 'model_error'
    choices = response.get('choices')
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        return '', 'no_choices'
    message = choices[0].get('message')
    content = message.get('content') if isinstance(message, dict) else None
    text = ' '.join(content.split()) if isinstance(content, str) else ''  # satır sonları tek boşluğa
    if choices[0].get('finish_reason') != 'stop':
        return text, 'incomplete'  # 'length': yarım kalmış bir cümle gösterilmez
    if not isinstance(message, dict) or message.get('tool_calls'):
        return text, 'not_text'
    if not text:
        return '', 'empty'
    return text, None


def with_summary(summary, text):
    """Kullanıcıya gösterilecek metin: önce özet, altında şablon cevabın tamamı."""
    return f'{summary}\n\n{DETAILS_HEADING}\n{text}'
