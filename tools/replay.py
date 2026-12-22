"""Eval sorusunu modelsiz yeniden çalıştır: son tam eval raporundaki model çağrısını eval verisinde çalıştırır.

    .venv/Scripts/python.exe -m tools.replay 51 56 73      → her soru için kullanıcının göreceği metin ve düğmeler

Yalnızca yerel deneme içindir: cevap kalıbını değiştirirken LLM'e gitmeden sonucu görmek için.
"""
import glob
import json
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from eval import data  # noqa: E402
from src.importing import ImportConfig  # noqa: E402
from src.sales_tools import answer_with_tools  # noqa: E402


def _full_report():
    for path in sorted(glob.glob('eval/reports/*.json'), reverse=True):
        report = json.loads(Path(path).read_text(encoding='utf-8'))
        if not report['summary'].get('partial'):
            return report
    raise SystemExit('Tam eval raporu yok.')


def _reply(call):
    return {'choices': [{'finish_reason': 'tool_calls', 'message': {'content': '', 'tool_calls': [
        {'id': 'c1', 'type': 'function', 'function': {'name': 'query', 'arguments': call}}]}}]}


def main(ids):
    folder = Path(tempfile.mkdtemp(prefix='luma_replay_'))
    path = data.write_dataset(folder / 'eval_data.csv')
    money = data.write_money(folder / 'eval_money.csv', data.load(path))
    config = ImportConfig(mapping=dict(data.COLUMNS), mapping_reviewed=True, currency='TRY', allow_returns=True)
    cases = {case['id']: case for case in _full_report()['cases']}
    for case_id in ids:
        case = cases[case_id]
        print(f"== {case_id} {case['question']}")
        if not case['model_call'] or not case['model_call'].startswith('{'):
            print('   (model araç çağırmadı)')
            continue
        result = answer_with_tools(case['question'], path, config, data.TODAY, returns_rule=data.RETURN_RULE,
                                   transport=lambda payload, call=case['model_call']: _reply(call),
                                   money_path=money, present=True)
        print(('   yeni kalıp' if result.get('selection') else '   ESKİ YOL'))
        print('   ' + result.get('text', '').replace('\n', '\n   '))
        print('   düğmeler:', result.get('buttons'))


if __name__ == '__main__':
    main([int(arg) for arg in sys.argv[1:]])
