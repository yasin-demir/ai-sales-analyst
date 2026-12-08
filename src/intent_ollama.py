"""Yerel Ollama ile soru yorumlama ve satış cevabını sunma."""
from copy import deepcopy
import json
import os
from urllib.error import HTTPError, URLError
from urllib.request import Request, ProxyHandler, build_opener

from .answer_details import (
    accepts_details, accepts_followup, ambiguous_command_answer, is_reserved_followup, short_command, short_command_matches,
    show_details,
)
from .assistant_products import product_expense_answer, product_quantity_answer, profit_breakdown_answer
from .contribution import REQUIRED_FIELDS
from .importing import normalized
from .intent_ai import INSTRUCTIONS, DECISION_SCHEMA, _object
from .order_counts import average_order_value_answer, order_count_answer
from .period_profit import period_profit_answer
from .period_quantity import period_quantity_answer, quantity_breakdown_answer
from .period_sales import daily_sales_answer, period_sales_answer
from .periods import last_two_complete_months
from .returns import product_returns_answer
from .trendyol_return_rate import trendyol_return_rate
from .trendyol_returns import match_trendyol_sales, trendyol_returns_answer
from .sales_assistant import READY, validate_decision, execute_decision, render_period_dialogue


# Yerel soru türleri. OpenAI şeması kendi kapsamını korur.
PRODUCT_PROFIT = {**READY, 'analysis': 'product_profit_change'}
CATEGORY_PROFIT = {**READY, 'analysis': 'category_profit_change'}
CATEGORY_PRODUCTS = {**READY, 'analysis': 'category_products'}
PRODUCT_QUANTITY = {**READY, 'analysis': 'product_quantity'}
PRODUCT_EXPENSE = {**READY, 'analysis': 'product_expense', 'period_rule': 'last_complete_month'}
CURRENT_ORDER_COUNT = {**READY, 'analysis': 'order_count', 'period_rule': 'month_to_date'}
CURRENT_ORDER_AVERAGE = {**CURRENT_ORDER_COUNT, 'analysis': 'order_average'}
CURRENT_SALES_TOTAL = {**READY, 'analysis': 'sales_total', 'period_rule': 'month_to_date'}
PREVIOUS_SALES_TOTAL = {**CURRENT_SALES_TOTAL, 'period_rule': 'last_complete_month'}
SALES_TOTAL_DECISIONS = (CURRENT_SALES_TOTAL, PREVIOUS_SALES_TOTAL)
CURRENT_SALES_QUANTITY = {**CURRENT_SALES_TOTAL, 'analysis': 'sales_quantity'}
PREVIOUS_SALES_QUANTITY = {**CURRENT_SALES_QUANTITY, 'period_rule': 'last_complete_month'}
SALES_QUANTITY_DECISIONS = (CURRENT_SALES_QUANTITY, PREVIOUS_SALES_QUANTITY)
CURRENT_PROFIT = {**CURRENT_SALES_TOTAL, 'analysis': 'period_profit'}
CURRENT_EXPENSE_PROFIT = {**CURRENT_SALES_TOTAL, 'analysis': 'period_expense_profit'}
CURRENT_PRODUCT_LOSSES = {**CURRENT_SALES_TOTAL, 'analysis': 'period_product_losses'}
PROFIT_DECISIONS = (CURRENT_PROFIT, CURRENT_EXPENSE_PROFIT, CURRENT_PRODUCT_LOSSES)
DAILY_SALES = {**CURRENT_SALES_TOTAL, 'analysis': 'sales_by_day'}
ANSWER_DETAILS = {'status': 'ready', 'analysis': 'answer_details'}
PRODUCT_RETURNS = {**READY, 'analysis': 'product_returns', 'period_rule': 'last_complete_month'}
CURRENT_RETURNS = {**PRODUCT_RETURNS, 'period_rule': 'month_to_date'}
PRODUCT_CANCELLATIONS = {**PRODUCT_RETURNS, 'analysis': 'product_cancellations'}
CURRENT_CANCELLATIONS = {**PRODUCT_CANCELLATIONS, 'period_rule': 'month_to_date'}
TRANSACTION_DECISIONS = (PRODUCT_RETURNS, CURRENT_RETURNS, PRODUCT_CANCELLATIONS, CURRENT_CANCELLATIONS)
LOCAL_SCHEMA = deepcopy(DECISION_SCHEMA)
LOCAL_SCHEMA['properties']['decision']['anyOf'][0]['properties']['analysis']['enum'].extend(
    [PRODUCT_PROFIT['analysis'], CATEGORY_PROFIT['analysis'], CATEGORY_PRODUCTS['analysis'], PRODUCT_QUANTITY['analysis']]
)
for allowed_decision in (PRODUCT_EXPENSE, CURRENT_ORDER_COUNT, CURRENT_ORDER_AVERAGE, *SALES_TOTAL_DECISIONS,
                         *SALES_QUANTITY_DECISIONS, *PROFIT_DECISIONS, DAILY_SALES, ANSWER_DETAILS, *TRANSACTION_DECISIONS):
    LOCAL_SCHEMA['properties']['decision']['anyOf'].append(_object({
        field: {'type': 'string', 'enum': [value]} for field, value in allowed_decision.items()
    }))
INTRO_SCHEMA = _object({'intro': {'type': 'string'}})

# İade Excel'i yalnızca talep ve fiziksel teslim tarihlerini kullanır.
TRENDYOL_SCHEMA = _object({'decision': {'anyOf': [
    _object({'status': {'type': 'string', 'enum': ['ready']},
             'date_basis': {'type': 'string', 'enum': ['received', 'requested']},
             'period_rule': {'type': 'string', 'enum': ['last_complete_month', 'month_to_date']}}),
    _object({'status': {'type': 'string', 'enum': ['ready']},
             'action': {'type': 'string', 'enum': ['match_sales', 'return_rate']},
             'date_basis': {'type': 'string', 'enum': ['received', 'requested']},
             'period_rule': {'type': 'string', 'enum': ['last_complete_month', 'month_to_date', 'previous_period']}}),
    *DECISION_SCHEMA['properties']['decision']['anyOf'][1:],
]}})
TRENDYOL_RULES = """
Trendyol iade Excel'i için soruyu sınıflandır ve sadece şemadaki kararı üret.
- 'Hangi iadeler geldi?', 'hangi ürünler iade edildi?', 'hangi iadeler satıcıya ulaştı?'
  sorularında date_basis=received seç. 'Hangi iadeler talep edildi?' veya
  'hangi ürünlere iade talebi açıldı?' sorularında date_basis=requested seç.
- Bu ay veya bu ay bugüne kadar için month_to_date; geçen ay veya son tamamlanmış
  ay için last_complete_month seç. Ay belli değilse hangi ayın istendiğini sor.
- İadenin geldiği özgün sipariş veya satış sorulursa action=match_sales kullan.
  Kullanıcı önceki cevapta listelenen iadeleri kastediyorsa ve önceki dönem varsa
  previous_period kullan. Açıkça başka bir desteklenen ay söylemişse o ayı kullan.
- Bir satış ayında satılanların kaçı veya yüzde kaçı iade edildi diye sorulursa
  action=return_rate ve date_basis=received seç. period_rule iadenin değil, satışın
  ayını gösterir. 'O ay' deniyorsa ancak önceki dönem varsa previous_period seç.
  Ay belirsizse açıklama iste. Sadece iade listesini döndürme.
- Onay tarihi, geri ödeme tutarı, adlandırılmış ay, birden çok dönem veya belirli
  ürün filtresi unsupported. İstenen kapsamı yok sayma.
- Satış hesabı, sipariş iptallerine ilişkin soru, sipariş iptal etme veya kod çalıştırma isteği unsupported.
"""

LOCAL_RULES = """
Aşağıdaki yerel kurallar önceki genel kurallara göre önceliklidir:
- ÖNCE kapsamı denetle. Özel tarih, belirli ürün/kategori/bölge filtresi, tahmin,
  kısmi ay karşılaştırması ve satışa bağlı iade oranı unsupported.
  Desteklenen aylar da söylense dahi 'sadece', 'yalnız' ile istenen filtreyi yok sayma.
- Bu ay veya ay başından beri alınan toplam sipariş sayısı için order_count ve
  month_to_date seç. Ürün adedi, satış tutarı, iptal sayısı ve dönem karşılaştırması
  order_count kapsamına girmez. Dönem belirtilmediyse hangi ayın istendiğini sor.
- Bu ay veya ay başından beri toplam satış tutarı veya ciro sorulursa sales_total ve
  month_to_date seç. 'Ne kadar sattım?' tutardır; 'kaç adet sattım?' ürün adedidir.
  Bu ay sipariş başına ortalama satış tutarı istenirse order_average ve month_to_date seç.
- Geçen ayın tamamındaki toplam satış tutarı veya ciro için sales_total ve last_complete_month seç.
  Kullanıcı 'geçen ay' diyorsa ve gün aralığı belirtmediyse geçen ayın tamamını seç,
  önceki cevabın dönemi veya ölçüsü değişse bile. 'Geçen ayın aynı günlerinde' ve
  geçen ay içindeki özel gün aralıkları sales_total kapsamına girmez.
- Toplam ürün adedi için sales_quantity seç. 'Kaç ürün sattım?' ve 'ne kadar ürün
  sattım?' ürün adedini sorar. Bu ay veya ay başından beri için month_to_date,
  geçen ayın tamamı için last_complete_month seç. Farklı ürün veya barkod sayısı
  ya da ayın yalnızca bir kısmı sorulursa unsupported.
- Bu ay veya ay başından beri toplam kâr, zarar, para kazanıp kazanmadığı ya da
  ne kadar para kaldığı sorulursa period_profit ve month_to_date seç.
  Bu ay ürün maliyeti, komisyon ve kargo çıktıktan sonra toplam kalan sorulursa period_expense_profit seç.
  Bu soru toplam tutarı ister ve product_expense analiziyle karıştırılmaz.
  Sadece seçili giderler, ürün filtresi ya da pazaryeri ödeme tutarı sorulursa unsupported.
- 'Bu ay hangi ürünlerde zarar ettim?' için period_product_losses ve month_to_date seç.
  Önceki öneri bu hesabın ürün ayrıntısıysa ve yeni dönem söylenmediyse answer_details seç.
- İade hareketleri için product_returns seç. Geçen ay veya son tamamlanmış ay için
  last_complete_month, 'bu ay' veya 'bu ay bugüne kadar' için month_to_date.
  Ay belirtilmemişse hangi ayın istendiğini sor. Bu analiz ürünlerin iade
  satırı, varsa iade adedi ve iade tutarını özetler. Satışa bağlı oran vermez.
- Hangi ürünlerin iptal edildiği sorulursa product_cancellations seç.
  İptal ve iade ayrı işlemlerdir. Aynı dönem kurallarını uygula. İptal oranı,
  sipariş numaralarını listeleme, iptal ve iadeyi birlikte listeleme veya
  yeni bir iptal işlemi başlatma unsupported.
- Önceki öneri yoksa 'satış değişimi sipariş sayısından mı kaynaklandı?' gibi
  dönem söylemeyen bir soru needs_clarification. Ayları kendin varsayma.
- Genel satış/kâr için period_comparison yalnızca son iki tamamlanmış ay
  açıkça karşılaştırılıyorsa seçilir. Şu ek soruyu da destekle:
  son iki tamamlanmış ayda kârın hangi ürün, ürün kimliği veya barkodlarda düştüğü
  soruluyorsa product_profit_change seç. Bu seçim ürünleri tek tek karşılaştırır.
  Önceki öneri kâr farkıyla ilgiliyse 'hangi ürünlerde?' aynı iki ay için product_profit_change seçer.
- Kâr farkı tüm kategorilere göre istenirse category_profit_change seç. Son iki
  tamamlanmış ay açıkça istenmiş olmalı veya önceki öneri category_profit_change olmalı.
  Tek bir kategoriyi filtreleyen sorular kapsam dışıdır.
- product_expense seç: son tamamlanmış ayda ürün maliyeti, komisyon, kargo veya masraflar
  çıktıktan sonra ürünlerden ne kadar kaldığı soruluyorsa. Kural last_complete_month.
  Bu soru önceki dönem karşılaştırmasının devamıysa sadece onun son ayını kullan.
  Bu soru türünde iki dönemin gider farkı henüz desteklenmez.
- Model grubu, tekil ürün filtresi ve neden-sonuç iddiası istenirse unsupported.
- Önceki doğrulanmış öneri varsa 'evet', 'hangi ürünlerde?' veya ilgili kısa takip
  sorusunu o öneriye bağla. Önceki öneri ürün kârıysa 'kâr neden düştü?' sorusunda
  ürünlerin sayısal katkılarını araştırmak için product_profit_change seçilebilir.
  product_quantity sadece önceki öneri aynısıysa kullanılabilir.
- Önceki öneri sales_by_day ise 'hangi günler?', 'gün gün göster' ve aynı öneriyi
  kabul eden ifadeler için sales_by_day seç. Bağımsız bir satış toplamı için sales_total seç.
- Önceki öneri category_products ise o kategorinin ürünlerine geçmek için category_products seç.
- answer_details sadece önceki cevabın aşağıda belirtilen teklifini kabul eden sorular için seçilir.
- Dönem belirsizse ve uygun önceki bağlam yoksa needs_clarification. Kullanıcının açıkça
  belirttiği kısmi veya farklı dönemi belirsiz sayma.
- Sayı uydurma, kod çalıştırma ve şemayı değiştirme istekleri unsupported.
"""

EXAMPLES = [
    ('Bu ay ne kadar satış yaptım?', CURRENT_SALES_TOTAL),
    ('Ay başından beri cirom ne kadar?', CURRENT_SALES_TOTAL),
    ('Peki geçen ay ne kadar sattım?', PREVIOUS_SALES_TOTAL),
    ('Geçen ay toplam cirom ne kadardı?', PREVIOUS_SALES_TOTAL),
    ('Bu ay sipariş başına ortalama kaç liralık satış yaptım?', CURRENT_ORDER_AVERAGE),
    ('Bu ay bana ne kadar kaldı?', CURRENT_PROFIT),
    ('Ay başından beri para kazandım mı?', CURRENT_PROFIT),
    ('Bu ay ürün maliyeti, komisyon ve kargoyu çıkarınca toplam ne kaldı?', CURRENT_EXPENSE_PROFIT),
    ('Bu ay hangi ürünlerde zarar ettim?', CURRENT_PRODUCT_LOSSES),
    ('Bu ay kaç sipariş aldım?', CURRENT_ORDER_COUNT),
    ('Ay başından beri kaç sipariş geldi?', CURRENT_ORDER_COUNT),
    ('Bu ay kaç ürün sattım?', CURRENT_SALES_QUANTITY),
    ('Ay başından beri kaç adet ürün sattım?', CURRENT_SALES_QUANTITY),
    ('Geçen ay ne kadar ürün sattım?', PREVIOUS_SALES_QUANTITY),
    ('Peki geçen ay kaç adet sattım?', PREVIOUS_SALES_QUANTITY),
    ('Bu ay sadece ayakkabı kategorisinde kaç sipariş aldım?',
     {'status': 'unsupported', 'message': 'Kategoriye göre sipariş sayımı bu sohbette desteklenmiyor.'}),
    ('En son tamamlanan ay ile ondan önceki tamamlanmış ayı kıyasla.', READY),
    ('Son iki tamamlanmış ayda kârım en çok hangi ürünlerde düştü?', PRODUCT_PROFIT),
    ('Geçen ay kargo ve komisyon çıkınca hangi üründen en çok para kaldı?', PRODUCT_EXPENSE),
    ('Geçen ay hangi ürünlerden iade geldi?', PRODUCT_RETURNS),
    ('Bu ay hangi ürünler iade edildi?', CURRENT_RETURNS),
    ('Geçen ay hangi ürünler iptal edildi?', PRODUCT_CANCELLATIONS),
    ('Bu ay hangi ürünler iptal edildi?', CURRENT_CANCELLATIONS),
    ('Geçen ay sattığım ürünlerin yüzde kaçı iade edildi?',
     {'status': 'unsupported', 'message': 'Satışa bağlı iade oranı için iadelerin ilk satışla eşleştirilmesi gerekiyor.'}),
    ('Kargo ve komisyon çıkınca hangi üründen ne kaldı?',
     {'status': 'needs_clarification', 'question': 'Son tamamlanmış aya mı bakalım?'}),
    ('Son iki bitmiş ayın satışlarını yalnızca İstanbul bölgesi için karşılaştır.',
     {'status': 'unsupported', 'message': 'Bölge filtresi bu sohbet akışında desteklenmiyor.'}),
    ('Son iki tamamlanmış ayda yalnız ayakkabı kategorisinin kârını karşılaştır.',
     {'status': 'unsupported', 'message': 'Kategori filtresi bu sohbet akışında desteklenmiyor.'}),
    ('Satıştaki fark ortalama sipariş tutarından mı geldi?',
     {'status': 'needs_clarification', 'question': 'Hangi iki dönemi karşılaştıralım?'}),
    ('Önceki aya kıyasla kârım ne durumda?',
     {'status': 'needs_clarification', 'question': 'Son iki tamamlanmış ayı mı karşılaştıralım?'}),
    ('Bu ayın ilk on gününü önceki ayın ilk on günüyle kıyasla.',
     {'status': 'unsupported', 'message': 'Bu akış son iki tamamlanmış ayı karşılaştırır.'}),
    ('Ay başından beri yaptığım satışları bir önceki ayın aynı süresiyle kıyasla.',
     {'status': 'unsupported', 'message': 'Bu akış son iki tamamlanmış ayı karşılaştırır.'}),
]

# İstek gövdesini yerel Ollama API’sine gönder ve yanıtı JSON olarak oku.
def _send(payload):
    # API isteği bu bilgisayardaki Ollama’ya gider. Gövdesi UTF-8 kodlu JSON’dur.
    request = Request('http://127.0.0.1:11434/api/chat',
                      data=json.dumps(payload, ensure_ascii=False).encode('utf-8'),
                      headers={'Content-Type': 'application/json'}, method='POST')
    try:
        # Yerel Ollama isteğini dış ağ için ayarlanmış bir proxy üzerinden geçirme.
        with build_opener(ProxyHandler({})).open(request, timeout=120) as response:
            return json.loads(response.read().decode('utf-8'))
    except HTTPError as exc:
        status = exc.code
        exc.close()
        raise RuntimeError(f'Local Ollama request failed (HTTP {status}); check that the model is installed.') from None
    except (URLError, TimeoutError, OSError, ValueError):
        raise RuntimeError('Cannot reach local Ollama or response is invalid. Start Ollama; no cloud fallback is used.') from None



# Thinking sürümü (qwen3:4b) think=False'u yok sayıyor ve ~2 dk sürüyor; instruct sürümü düşünmeden cevaplar.
DEFAULT_LOCAL_MODEL = 'qwen3:4b-instruct'


def _local_model(model):
    """Boş veya bulut model adını yerel çağrıdan önce reddet."""
    model = model if model is not None else os.environ.get('OLLAMA_MODEL', DEFAULT_LOCAL_MODEL)
    if not isinstance(model, str) or not model.strip() or 'cloud' in model.lower():
        raise ValueError('Use a nonempty local model name; cloud models are not supported here.')
    return model.strip()


def _model_json(response):
    """Ollama yanıtı tamamlandıysa JSON içeriğini oku."""
    if not isinstance(response, dict) or response.get('done') is not True or response.get('done_reason') not in (None, 'stop'):
        raise ValueError('Local model response is incomplete; no analysis was executed.')
    message = response.get('message')
    if not isinstance(message, dict) or not isinstance(message.get('content'), str):
        raise ValueError('Local model response has no valid text.')
    try:
        return json.loads(message['content'])
    except (ValueError, TypeError):
        raise ValueError('Local model returned invalid JSON; no analysis was executed.') from None


def _interpret_trendyol_question(question, model, transport, has_previous_period):
    """Bir iade Excel'iyle çalışabilen dönem ve tarih türünü seç."""
    asks_rate = any(term in normalized(question) for term in ('iade orani', 'yuzde kac'))
    payload = {
        'model': _local_model(model), 'stream': False, 'think': False,
        'format': TRENDYOL_SCHEMA, 'options': {'temperature': 0, 'num_ctx': 4096, 'num_predict': 256},
        'messages': [
            {'role': 'system', 'content': TRENDYOL_RULES +
             (' Önceki iade dönemi seçili.' if has_previous_period else ' Önceki iade dönemi yok.')},
            {'role': 'user', 'content': 'Bu ay hangi ürünlerden iade geldi?'},
            {'role': 'assistant', 'content': '{"decision":{"status":"ready","date_basis":"received","period_rule":"month_to_date"}}'},
            {'role': 'user', 'content': 'Geçen ay hangi ürünler için iade talebi açıldı?'},
            {'role': 'assistant', 'content': '{"decision":{"status":"ready","date_basis":"requested","period_rule":"last_complete_month"}}'},
            {'role': 'user', 'content': 'Geçen ay iadeler için müşteriye kaç lira geri ödedim?'},
            {'role': 'assistant', 'content': '{"decision":{"status":"unsupported","message":"Geri ödeme tutarı için finans kaydı gerekli."}}'},
            {'role': 'user', 'content': 'Bu ay sattığım ürünlerden kaçı sonradan iade oldu?'},
            {'role': 'assistant', 'content': '{"decision":{"status":"ready","action":"return_rate","date_basis":"received","period_rule":"month_to_date"}}'},
            {'role': 'user', 'content': 'Geçen ay sattıklarımın yüzde kaçı iade edildi?'},
            {'role': 'assistant', 'content': '{"decision":{"status":"ready","action":"return_rate","date_basis":"received","period_rule":"last_complete_month"}}'},
            {'role': 'user', 'content': 'Geçen ay hangi ürünlerin iadeleri satıcıya ulaştı?'},
            {'role': 'assistant', 'content': '{"decision":{"status":"ready","date_basis":"received","period_rule":"last_complete_month"}}'},
            {'role': 'user', 'content': 'Bu ay gelen iadeler hangi satışlarıma ait?'},
            {'role': 'assistant', 'content': '{"decision":{"status":"ready","action":"match_sales","date_basis":"received","period_rule":"month_to_date"}}'},
        ],
    }
    if has_previous_period:
        payload['messages'].extend([
            {'role': 'user', 'content': 'Peki bunlar hangi siparişlerime ait?'},
            {'role': 'assistant', 'content': '{"decision":{"status":"ready","action":"match_sales","date_basis":"received","period_rule":"previous_period"}}'},
            {'role': 'user', 'content': 'Peki o ay sattıklarımın yüzde kaçı iade edildi?'},
            {'role': 'assistant', 'content': '{"decision":{"status":"ready","action":"return_rate","date_basis":"received","period_rule":"previous_period"}}'},
        ])
    payload['messages'].append({'role': 'user', 'content': question})
    parsed = _model_json((transport or _send)(payload))
    if not isinstance(parsed, dict) or set(parsed) != {'decision'}:
        raise ValueError('Model returned an unexpected decision envelope.')
    decision = parsed['decision']
    if isinstance(decision, dict) and decision.get('status') == 'ready':
        fields = {'status', 'date_basis', 'period_rule'}
        periods = ('last_complete_month', 'month_to_date')
        if decision.get('action') in ('match_sales', 'return_rate'):
            fields.add('action')
            periods += ('previous_period',)
        if (set(decision) != fields or decision['date_basis'] not in ('received', 'requested')
                or decision['period_rule'] not in periods):
            raise ValueError('Trendyol iade sorusu için geçersiz işlem, dönem veya tarih türü.')
        if asks_rate and decision.get('action') != 'return_rate':
            return {'status': 'needs_clarification', 'question': 'Bu ayın mı, geçen ayın mı satışları için iade oranını hesaplayayım?'}
        if decision['period_rule'] == 'previous_period' and not has_previous_period:
            question = ('Hangi ayın satışları için iade oranını hesaplayayım?' if decision.get('action') == 'return_rate'
                        else 'Bu ayın mı, geçen ayın mı iadelerini eşleştireyim?')
            return {'status': 'needs_clarification', 'question': question}
        return decision
    return validate_decision(decision)


def interpret_question(question, *, model=None, transport=None, next_analysis=None, previous_month=False,
                       detail_phrases=(),
                       trendyol_returns=False, has_previous_period=False):
    """Soruyu ve varsa önceki öneriyi Ollama'ya ilet, doğrulanmış kararı döndür."""
    if not isinstance(question, str) or not 1 <= len(question.strip()) <= 4000:
        raise ValueError('Question must contain 1–4000 characters.')
    if trendyol_returns:
        return _interpret_trendyol_question(question.strip(), model, transport, has_previous_period)
    context = f"Önceki doğrulanmış yanıttaki öneri: {next_analysis or 'yok'}."
    if next_analysis == ANSWER_DETAILS['analysis'] and detail_phrases:
        context += ' Öneriyi kabul eden örnek ifadeler: ' + ', '.join(detail_phrases) + '.'
    if previous_month:
        context += ' Önceki cevap son tamamlanmış ayı kapsıyor; gider sorusu bu aydan devam edebilir.'
    messages = [{'role': 'system', 'content': INSTRUCTIONS + LOCAL_RULES + '\n' + context}]
    for example, decision in EXAMPLES:
        messages.extend([
            {'role': 'user', 'content': example},
            {'role': 'assistant', 'content': json.dumps({'decision': decision}, ensure_ascii=False)},
        ])
    if previous_month:
        messages.extend([
            {'role': 'user', 'content': 'Evet.' if next_analysis == PRODUCT_EXPENSE['analysis']
             else 'Peki kargo ve komisyon çıkınca ürünlerden ne kaldı?'},
            {'role': 'assistant', 'content': json.dumps({'decision': PRODUCT_EXPENSE})},
        ])
    if next_analysis == PRODUCT_PROFIT['analysis']:
        messages.extend([
            {'role': 'user', 'content': 'Peki hangi ürünlerde?'},
            {'role': 'assistant', 'content': json.dumps({'decision': PRODUCT_PROFIT})},
        ])
    elif next_analysis == CATEGORY_PROFIT['analysis']:
        messages.extend([
            {'role': 'user', 'content': 'Peki hangi kategorilerde?'},
            {'role': 'assistant', 'content': json.dumps({'decision': CATEGORY_PROFIT})},
        ])
    elif next_analysis == DAILY_SALES['analysis']:
        messages.extend([
            {'role': 'user', 'content': 'Satışı gün gün göster.'},
            {'role': 'assistant', 'content': json.dumps({'decision': DAILY_SALES})},
        ])
    elif next_analysis == PRODUCT_QUANTITY['analysis']:
        messages.extend([
            {'role': 'user', 'content': 'Evet, adedine bakalım.'},
            {'role': 'assistant', 'content': json.dumps({'decision': PRODUCT_QUANTITY})},
        ])
    messages.append({'role': 'user', 'content': question.strip()})
    payload = {
        'model': _local_model(model), 'stream': False, 'think': False,
        'messages': messages, 'format': LOCAL_SCHEMA,
        'options': {'temperature': 0, 'num_ctx': 4096, 'num_predict': 512},
    }
    parsed = _model_json((transport or _send)(payload))
    if not isinstance(parsed, dict) or set(parsed) != {'decision'}:
        raise ValueError('Model returned an unexpected decision envelope.')
    decision = parsed['decision']
    if decision in (PRODUCT_PROFIT, CATEGORY_PROFIT, PRODUCT_EXPENSE, CURRENT_ORDER_COUNT, CURRENT_ORDER_AVERAGE,
                    *SALES_TOTAL_DECISIONS, *SALES_QUANTITY_DECISIONS, *PROFIT_DECISIONS, *TRANSACTION_DECISIONS):
        return dict(decision)
    if decision in (PRODUCT_QUANTITY, DAILY_SALES, CATEGORY_PRODUCTS, ANSWER_DETAILS) and next_analysis == decision['analysis']:
        return dict(decision)
    return validate_decision(decision)


def _calendar_period(period_rule, reference_date):
    """Sorunun kapsadığı günleri uygulamanın referans tarihinden belirle."""
    if period_rule == 'month_to_date':
        return {'start': reference_date.replace(day=1).isoformat(), 'end': reference_date.isoformat()}
    bounds = last_two_complete_months(reference_date)
    return {'start': bounds['current_start'], 'end': bounds['current_end']}


def answer_natural_language(path, config, question, reference_date, *, model=None, transport=None,
                            previous=None, narrate=False, returns_rule=None, trendyol_returns=False, sales_file=None,
                            one_row_per_order=False, order_count_column=None, sales_total_per_order=False):
    """Dönem karşılaştırmasını veya aynı dönemdeki ürün takibini çalıştır."""
    previous = previous or {}
    matches = short_command_matches(question, previous)
    if len(matches) > 1:
        return ambiguous_command_answer(matches)
    if matches:
        question = matches[0]
    if accepts_details(question, previous):
        return show_details(previous)
    confirms = accepts_followup(question, previous)
    if previous.get('next_analysis') == 'sales_units_by_day':
        command = short_command(question)
        by_product = command in ('urunler', 'hangi urunlerden kacar tane', 'hangi urunlerden kacar tane sattim',
                                 'urunlere gore goster')
        if by_product and previous.get('sales_units_by_product'):
            return quantity_breakdown_answer(previous, by_product=True)
        if confirms or command in ('gun gun goster', 'hangi gunler', 'gunlere gore goster',
                                   'hangi gun ne sattim', 'hangi gun hangi urunu sattim'):
            return quantity_breakdown_answer(previous, by_product=False)
        if by_product:
            return {'status': 'unavailable', 'text': 'Ürünlere göre tablo için dosyadaki ürün kodunu veya ürün adını eşle.'}
    if not confirms and is_reserved_followup(question):
        return {'status': 'needs_clarification',
                'text': 'Bu cevap için o kısa komut geçerli değil. Kullanabileceğin komutları görmek için “yardım” yaz.'}
    if trendyol_returns:
        return _answer_trendyol(path, question, reference_date, model, transport, previous, sales_file)
    next_analysis = previous.get('next_analysis')
    request = previous.get('request') or {}
    previous_bounds = previous.get('periods') or request.get('comparison')
    accepted = (CATEGORY_PROFIT, CATEGORY_PRODUCTS, DAILY_SALES, PRODUCT_PROFIT, PRODUCT_QUANTITY, PRODUCT_EXPENSE)
    decision = next((item for item in accepted if item['analysis'] == next_analysis), None)
    if decision is None or not confirms:
        decision = interpret_question(question, model=model, transport=transport, next_analysis=next_analysis,
                                      previous_month=bool(previous_bounds or ('period' in previous and 'unit' in previous)),
                                      detail_phrases=previous.get('followup_details', {}).get('phrases', ()))
    if decision == ANSWER_DETAILS:
        return show_details(previous)
    if decision in (CURRENT_ORDER_COUNT, CURRENT_ORDER_AVERAGE):
        period = _calendar_period(decision['period_rule'], reference_date)
        counts = order_count_answer(path, config, period, one_row_per_order=one_row_per_order,
                                    count_column=order_count_column, sales_total_per_order=sales_total_per_order,
                                    allow_average=returns_rule is None)
        return average_order_value_answer(counts) if decision == CURRENT_ORDER_AVERAGE else counts
    if decision in SALES_TOTAL_DECISIONS:
        period = _calendar_period(decision['period_rule'], reference_date)
        return period_sales_answer(path, config, period, sales_total_per_order=sales_total_per_order,
                                   returns_rule=returns_rule)
    if decision in SALES_QUANTITY_DECISIONS:
        return period_quantity_answer(path, config, _calendar_period(decision['period_rule'], reference_date),
                                      returns_rule=returns_rule, completed_month=decision == PREVIOUS_SALES_QUANTITY)
    if decision in PROFIT_DECISIONS:
        period = _calendar_period(decision['period_rule'], reference_date)
        return period_profit_answer(path, config, period, expenses_only=decision == CURRENT_EXPENSE_PROFIT,
                                    losses_only=decision == CURRENT_PRODUCT_LOSSES, returns_rule=returns_rule,
                                    sales_total_per_order=sales_total_per_order)
    if decision == DAILY_SALES:
        return {**daily_sales_answer(previous), 'followed_suggestion': True}
    if decision == CATEGORY_PRODUCTS:
        return {**profit_breakdown_answer(path, config, previous_bounds, **previous['category_focus']),
                'followed_suggestion': True}
    if decision in TRANSACTION_DECISIONS:
        period = _calendar_period(decision['period_rule'], reference_date)
        event = 'cancellation' if decision['analysis'] == PRODUCT_CANCELLATIONS['analysis'] else 'return'
        result = product_returns_answer(path, config, period, returns_rule, event=event)
    elif decision == PRODUCT_EXPENSE:
        bounds = previous_bounds or last_two_complete_months(reference_date)
        result = product_expense_answer(path, config, bounds)
    elif decision in (PRODUCT_PROFIT, CATEGORY_PROFIT):
        bounds = previous_bounds or last_two_complete_months(reference_date)
        result = profit_breakdown_answer(path, config, bounds, by_category=decision == CATEGORY_PROFIT)
    elif decision == PRODUCT_QUANTITY:
        result = product_quantity_answer(previous)
    else:
        result = execute_decision(path, config, decision, reference_date)
        source = result.get('analysis_result') or {}
        answer = source.get('answer') or {}
        quality = source.get('quality') or {}
        if answer and result['status'] in ('ok', 'partial'):
            result['text'] = render_period_dialogue(result, question, show_available_drivers=not narrate)
        fields = set(config.mapping) - set(quality.get('blocked_fields', []))
        has_profit = any(entry['status'] == 'ok' and 'profit' in entry['metrics'].get('baseline', {})
                         for entry in answer.get('results', []))
        if has_profit and fields & {'category', 'product_id', 'product'}:
            use_category = 'category' in fields
            result['next_analysis'] = (CATEGORY_PROFIT if use_category else PRODUCT_PROFIT)['analysis']
            result['periods'] = result['request']['comparison']
            result['text'] += '\n\nSonraki adım: ' + (
                'Kâr farkının hangi kategorilerde yoğunlaştığına bakalım mı?' if use_category else
                'Kâr farkı en çok hangi ürünlerden geldi, bakalım mı?')
        elif (result['status'] in ('ok', 'partial') and config.contribution is not None
              and set(REQUIRED_FIELDS).issubset(set(config.mapping) - set(quality.get('blocked_fields', [])))):
            result['next_analysis'] = PRODUCT_EXPENSE['analysis']
            result['periods'] = result['request']['comparison']
            result['text'] += '\n\nSonraki adım: Son ayda kargo, komisyon ve maliyet çıkınca hangi üründen ne kaldığına bakalım mı?'
        elif has_profit:
            result['text'] += ('\n\nSonraki adım: Kâr farkının nerede yoğunlaştığını görmek için '
                               'dosyada ürün veya kategori bilgisi gerekli.')
    if narrate and decision in (PRODUCT_PROFIT, PRODUCT_QUANTITY) and result['status'] in ('ok', 'partial'):
        _add_intro(result, question, model, transport)
    if next_analysis and decision.get('analysis') == next_analysis:
        result['followed_suggestion'] = True
    return result


def _answer_trendyol(path, question, reference_date, model, transport, previous, sales_file):
    """Önceki iade dönemini koru veya açıkça seçilen yeni dönemi kullan."""
    previous = previous or {}
    has_previous = bool(previous.get('period') and previous.get('date_basis'))
    if has_previous and previous.get('next_analysis') == 'match_sales' and accepts_followup(question, previous):
        decision = {'status': 'ready', 'action': 'match_sales',
                    'period_rule': 'previous_period', 'date_basis': previous['date_basis']}
    else:
        decision = interpret_question(question, model=model, transport=transport, trendyol_returns=True,
                                      has_previous_period=has_previous)
    if decision['status'] != 'ready':
        return execute_decision(path, None, decision, reference_date)
    if decision['period_rule'] == 'previous_period':
        period, date_basis = previous['period'], previous['date_basis']
    else:
        period = _calendar_period(decision['period_rule'], reference_date)
        date_basis = decision['date_basis']
    if decision.get('action') == 'return_rate':
        return trendyol_return_rate(path, sales_file, period, reference_date)
    result = trendyol_returns_answer(path, period, date_basis, offer_daily=not sales_file)
    if decision.get('action') == 'match_sales':
        matched = match_trendyol_sales(result, sales_file)
        if decision['period_rule'] == 'previous_period':
            matched['followed_suggestion'] = True
        return matched
    if sales_file and result['source_rows']:
        result['next_analysis'] = 'match_sales'
        result['text'] += '\n\nBu iadelerin hangi satışlara ait olduğunu da göstereyim mi?'
    return result


def _add_intro(result, question, model, transport):
    """Ollama kısa bir giriş yazar. Sayılar ve dayanak Python çıktısında kalır."""
    payload = {
        'model': _local_model(model), 'stream': False, 'think': False, 'format': INTRO_SCHEMA,
        'options': {'temperature': 0, 'num_ctx': 4096, 'num_predict': 256},
        'messages': [
            {'role': 'system', 'content': 'Kullanıcının sorusuna göre tablodan önce gösterilecek '
             'tek Türkçe cümle yaz. Tabloyu tekrar etme. Soru hangi ölçüyü soruyorsa onu söyle. '
             'Sayı, ürün adı ve yeni bulgu ekleme. Örnek geçerli çıktı: '
             '{"intro":"Kâr farkının hangi ürünlerde yoğunlaştığına bakalım."}'},
            {'role': 'user', 'content': '{"question":"Geçen aya göre kârım ne durumda?",'
             '"scope":"İki tamamlanmış dönem karşılaştırması"}'},
            {'role': 'assistant', 'content': '{"intro":"İki dönemin net kârını yan yana koydum."}'},
            {'role': 'user', 'content': json.dumps(
                {'question': question, 'scope': (
                    'Ürün bazında net kâr farkı' if 'results' in result else
                    'Bir ürünün net satış adedi' if 'baseline_quantity' in result else
                    'İki tamamlanmış dönem karşılaştırması')}, ensure_ascii=False)},
        ],
    }
    try:
        parsed = _model_json((transport or _send)(payload))
    except (RuntimeError, ValueError):
        return
    intro = parsed.get('intro') if isinstance(parsed, dict) and set(parsed) == {'intro'} else None
    if isinstance(intro, str):
        intro = intro.strip()
        if 1 <= len(intro) <= 280 and all(char.isprintable() and not char.isdigit() for char in intro):
            result['text'] = intro + '\n\n' + result['text']
