"""Birlikte deneme sayfası: eval verisiyle (bugün 8 Aralık 2026) gerçek modele soru sor, kullanıcının göreceği cevabı gör.

    .venv/Scripts/python.exe -m tools.test_page        → http://127.0.0.1:8765

Yalnızca yerel deneme içindir: gerçek satıcı dosyası kullanmaz, OpenRouter anahtarını .env'den alır (eval ile aynı).
Cevap eval'in --present --summary ayarıyla üretilir: kullanıcının göreceği metin, düğmeler ve ayrıntı.
"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from eval import data  # noqa: E402
from src.importing import ImportConfig  # noqa: E402
from src.sales_tools import answer_with_tools  # noqa: E402

PORT = 8765
FOLDER = Path(tempfile.mkdtemp(prefix='luma_test_'))
PATH = data.write_dataset(FOLDER / 'eval_data.csv')
MONEY = data.write_money(FOLDER / 'eval_money.csv', data.load(PATH))
CONFIG = ImportConfig(mapping=dict(data.COLUMNS), mapping_reviewed=True, currency='TRY', allow_returns=True)
STATE = {'history': []}

PAGE = (Path(__file__).with_name('test_page.html')).read_text(encoding='utf-8')


class Handler(BaseHTTPRequestHandler):
    def _send(self, body, kind='application/json; charset=utf-8'):
        raw = body.encode('utf-8')
        self.send_response(200)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        self._send(PAGE, 'text/html; charset=utf-8')

    def do_POST(self):
        if self.path == '/reset':
            STATE['history'] = []
            return self._send('{}')
        question = json.loads(self.rfile.read(int(self.headers['Content-Length'])))['question']
        try:
            result = answer_with_tools(question, PATH, CONFIG, data.TODAY, returns_rule=data.RETURN_RULE,
                                       history=STATE['history'], money_path=MONEY, summarize=True, present=True)
            STATE['history'] = result.get('conversation', STATE['history'])
            body = {'text': result.get('text', ''), 'buttons': result.get('buttons') or [],
                    'details': result.get('details'), 'calls': result.get('tool_calls'),
                    'selection': result.get('selection'), 'period_options': result.get('period_options')}
        except Exception as exc:  # deneme sayfası: hatayı göster, sunucu düşmesin
            body = {'text': f'Hata: {type(exc).__name__}: {exc}', 'buttons': [], 'details': None, 'calls': None,
                    'selection': None}
        self._send(json.dumps(body, ensure_ascii=False))

    def log_message(self, *args):
        pass


if __name__ == '__main__':
    print(f'http://127.0.0.1:{PORT}', flush=True)
    ThreadingHTTPServer(('127.0.0.1', PORT), Handler).serve_forever()
