"""eval/__main__.py: geçici bağlantı hatasında yeniden deneme ve birden çok doğru sort_by. Model çağrılmaz."""
import unittest

from eval.__main__ import _describe_spec, _sort_bys, with_retry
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


if __name__ == '__main__':
    unittest.main()
