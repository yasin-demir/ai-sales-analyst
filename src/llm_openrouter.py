"""OpenRouter bağlantısı. Araç seçiminde modele soru metni ve araç tanımları gider. Özet açıksa (summary.py)
ikinci istekte hesaplanmış sonuç da gider; dosyanın satırları hiçbir istekte gitmez.

OpenRouter OpenAI formatında /chat/completions uç noktası sunar. Cevap çevrilmeden döner; doğrulamayı
sales_tools.parse_tool_calls yapar. OpenAI formatı standart olduğu için başka bir sağlayıcıya geçmek
(Ollama'nın /v1 uç noktası dahil) yalnızca API_URL ve anahtar değişikliğidir.
"""
import json
import os
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

API_URL = 'https://openrouter.ai/api/v1/chat/completions'
# Türkçe değerlendirmeden önceki aday: τ²-Bench'te iyi, 1000 soru ≈ $0.23.
DEFAULT_OPENROUTER_MODEL = 'deepseek/deepseek-v4-flash'
ENV_FILE = Path(__file__).resolve().parent.parent / '.env'


def load_env_file(path=ENV_FILE):
    """.env içindeki ANAHTAR=değer satırlarını ortama yükle. Ortamda zaten olan değeri ezme."""
    path = Path(path)
    if not path.is_file():
        return
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        name, value = (part.strip() for part in line.split('=', 1))
        value = value.strip('"').strip("'").strip()
        if name and value and not os.environ.get(name):
            os.environ[name] = value


def openrouter_model(model=None):
    model = model if model is not None else os.environ.get('OPENROUTER_MODEL', DEFAULT_OPENROUTER_MODEL)
    if not isinstance(model, str) or not model.strip():
        raise ValueError('Use a nonempty OpenRouter model name, e.g. deepseek/deepseek-v4-flash.')
    return model.strip()


def build_payload(system_prompt, question, tools, model=None, history=()):
    """history: system ile yeni soru arasına girecek önceki sohbet mesajları (OpenAI formatında).
    tools=None: araçsız metin isteği (P3b özeti); 'tools' ve 'tool_choice' alanları hiç yazılmaz."""
    payload = {
        'model': openrouter_model(model),
        'messages': [{'role': 'system', 'content': system_prompt}, *history,
                     {'role': 'user', 'content': question.strip()}],
        # max_tokens düşünme (reasoning) token'larını da kapsar. DeepSeek V4 Flash araç çağırmadan önce düşünür;
        # 512 sınırında 8 denemenin 2'si düşünürken kesildi (finish_reason=length). Ücret kullanılan token kadar
        # olduğundan tavanı yükseltmek normal soruyu pahalılaştırmaz; takılan bir soru en fazla ~$0.0004 tutar.
        'temperature': 0, 'max_tokens': 2048,
        # data_collection: soruyu eğitimde kullanan sağlayıcılara gönderme.
        # sort: aynı modeli çalıştıran sağlayıcılardan önce en ucuzunu dene; o yoksa bir sonraki en ucuza geç.
        # Düz 'price' yazımı 8 Aralık 2026 denemesinde istekleri yine 9 sağlayıcıya dağıttı; nesne biçimi
        # 3/3 en ucuza (Relace) gitti. Yedeğe geçiş (allow_fallbacks) varsayılan olarak açık kalır.
        # quantizations: yalnızca fp8/bf16 çalıştıran sağlayıcılar. En ucuz sağlayıcılar modeli fp4'e sıkıştırıyor;
        # 8 Aralık 2026 değerlendirmesinde (python -m eval, 62 soru) fp4 ile 58/62, fp8 ile 62/62 çıktı. fp4'te
        # model filtreyle birlikte group_by yazmayı unutuyordu ve temperature=0 iken cevaplar değişiyordu.
        # zdr: yalnızca isteği hiç saklamayan (Zero Data Retention) uç noktalar. only: bunlardan en ucuz ikisi.
        # 11 Aralık 2026, 83 soru: Cohere 81/83 (~$0.0102), DeepInfra 82/83 (~$0.0093); önceki Baidu ZDR'siz.
        # Pahalı ZDR sağlayıcıları (Featherless, Parasail ~2x, Azure ~4x) bilerek dışarıda: ikisi birden
        # çökerse istek başarısız olur ve kullanıcı bağlantı hatası görür.
        'provider': {'data_collection': 'deny', 'zdr': True, 'only': ['cohere', 'deepinfra'],
                     'sort': {'by': 'price', 'partition': 'none'}, 'quantizations': ['fp8', 'bf16']},
    }
    if tools is not None:
        payload.update(tools=tools, tool_choice='auto')
    return payload


TIMEOUT = 25  # saniye; normal cevap 4–9 sn. 18 Aralık 2026: 6 istekten biri sağlayıcıda 60 sn asılı kaldı.
ATTEMPTS = 2   # asılı kalan ya da kopan istek bir kez yeniden gönderilir (okuma isteği, tekrarı zararsız)


def send(payload, *, api_key=None, timeout=TIMEOUT):
    """Yükü OpenRouter'a gönder ve OpenAI formatındaki cevabı olduğu gibi döndür. Hata gövdesi ekrana yazılmaz.
    Bağlantı koparsa ya da cevap timeout içinde gelmezse bir kez daha dener."""
    load_env_file()
    api_key = (api_key or os.environ.get('OPENROUTER_API_KEY', '')).strip()
    if not api_key:
        raise ValueError('Set OPENROUTER_API_KEY in .env or the environment; do not put keys in the question.')
    data = json.dumps(payload, ensure_ascii=False).encode('utf-8')
    for attempt in range(ATTEMPTS):
        request = Request(API_URL, data=data,
                          headers={'Authorization': f'Bearer {api_key}', 'Content-Type': 'application/json'},
                          method='POST')
        try:
            with urlopen(request, timeout=timeout) as response:
                return json.loads(response.read().decode('utf-8'))
        except HTTPError as exc:
            status = exc.code
            exc.close()
            hints = {401: 'API key is invalid', 402: 'account has no credits', 404: 'model or provider not found',
                     429: 'rate limited, try again shortly'}
            raise RuntimeError(f'OpenRouter request failed (HTTP {status}): {hints.get(status, "see openrouter.ai/activity")}.') from None
        except (URLError, TimeoutError, OSError, ValueError):
            if attempt + 1 == ATTEMPTS:
                raise RuntimeError('Cannot reach OpenRouter or the response is invalid; no tool was executed.') from None
