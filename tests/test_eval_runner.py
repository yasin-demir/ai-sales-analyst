"""eval/__main__.py: geçici bağlantı hatasında yeniden deneme ve birden çok doğru sort_by. Model çağrılmaz."""
import unittest

import json
import tempfile
from pathlib import Path

from eval.__main__ import _describe_spec, _previous_run, _sort_bys, with_retry
from eval.cases import CASES

TIMEOUT = RuntimeError('Cannot reach OpenRouter or the response is invalid; no tool was executed.')


def flaky(*outcomes):
    """Sırayla hata fırlatan veya cevap döndüren sahte send; kaç kez çağrıldığını sayar."""
    calls = []

    def send(payload):
        calls.append(payload)
        outcome = outcomes[len(calls) - 1]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome
    return send, calls


class WithRetryTests(unittest.TestCase):
    def setUp(self):
        self.retries, self.waits = [], []

    def wrap(self, send):
        return with_retry(send, self.retries, sleep=self.waits.append)

    def test_timeout_is_retried_until_an_answer_comes(self):
        send, calls = flaky(TIMEOUT, TIMEOUT, {'ok': 1})
        self.assertEqual(self.wrap(send)({'q': 1}), {'ok': 1})
        self.assertEqual(len(calls), 3)
        self.assertEqual(self.waits, [5, 15])
        self.assertEqual(len(self.retries), 2)

    def test_gives_up_after_the_last_wait(self):
        send, calls = flaky(TIMEOUT, TIMEOUT, TIMEOUT)
        with self.assertRaises(RuntimeError):
            self.wrap(send)({})
        self.assertEqual(len(calls), 3)

    def test_rate_limit_is_retried(self):
        send, calls = flaky(RuntimeError('OpenRouter request failed (HTTP 429): rate limited, try again shortly.'),
                            {'ok': 1})
        self.assertEqual(self.wrap(send)({}), {'ok': 1})
        self.assertEqual(len(calls), 2)

    def test_lasting_errors_are_not_retried(self):
        for error in (RuntimeError('OpenRouter request failed (HTTP 402): account has no credits.'),
                      ValueError('Set OPENROUTER_API_KEY in .env')):
            send, calls = flaky(error)
            with self.assertRaises(type(error)):
                self.wrap(send)({})
            self.assertEqual(len(calls), 1)
        self.assertEqual(self.retries, [])


class SortByChoiceTests(unittest.TestCase):
    def test_how_did_it_change_accepts_value_and_change(self):
        # #69 "nasıl değişti": yeni değere de farka göre sıralamak doğru cevap.
        spec = next(case for case in CASES if case.id == 69).expect[0]
        self.assertEqual(_sort_bys(spec), ('value', 'change'))
        self.assertIn('sort_by=value/change', _describe_spec(spec))

    def test_single_sort_by_stays_strict(self):
        spec = next(case for case in CASES if case.id == 75).expect[0]
        self.assertEqual(_sort_bys(spec), ('change',))




class PreviousRunTests(unittest.TestCase):
    def write(self, folder, name, partial, passed):
        summary = {'partial': True} if partial else {}
        (folder / f'{name}.json').write_text(json.dumps({'summary': summary, 'cases': [{'id': 1, 'passed': passed}]}),
                                             encoding='utf-8')

    def test_partial_runs_are_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            self.write(folder, '2026-01-01_10-00-00', partial=False, passed=True)
            self.write(folder, '2026-01-01_11-00-00', partial=True, passed=False)
            name, previous = _previous_run('2026-01-01_12-00-00', folder)
        self.assertEqual(name, '2026-01-01_10-00-00.json')
        self.assertEqual(previous, {1: True})

    def test_current_run_and_empty_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            self.assertEqual(_previous_run('x', folder), (None, {}))
            self.write(folder, 'x', partial=False, passed=True)
            self.assertEqual(_previous_run('x', folder), (None, {}))

    def test_only_partial_runs_means_no_previous(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            self.write(folder, 'a', partial=True, passed=True)
            self.assertEqual(_previous_run('b', folder), (None, {}))


if __name__ == '__main__':
    unittest.main()
