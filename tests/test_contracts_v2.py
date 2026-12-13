"""v2 sözleşmesi, 1. adım: QueryRequest. Girdi esnek (_query_call toparlar), çıktı katı (QueryRequest doğrular)."""
from datetime import date
import json
import typing
import unittest

from pydantic import ValidationError

from src import contracts_v2 as v2
from src import sales_tools as tools
from src.period_resolver import PERIOD_TYPES, PeriodError, resolve_period_spec
from src.query_breakdown import MAX_BREAKDOWN
from src.query_filters import FILTER_FIELDS
from src.query_rank import SIGNS

MONTH = {'type': 'month', 'month': 11}
VALID_CALLS = [
    {'metric': 'sales', 'period': MONTH},
    {'metric': 'profit', 'period': {'type': 'relative_month', 'months_ago': 0},
     'compare_to': {'type': 'same_days_last_month'}},
    {'metric': 'sales', 'period': MONTH, 'group_by': 'product', 'order': 'desc', 'limit': 10},
    {'metric': 'sales', 'period': {'type': 'relative_month', 'months_ago': 0},
     'compare_to': {'type': 'relative_month', 'months_ago': 1}, 'group_by': 'category', 'order': 'asc', 'limit': 5,
     'only': 'negative', 'sort_by': 'change'},
    {'metric': 'margin', 'period': {'type': 'year', 'year': 2026}, 'group_by': 'month'},
    {'metric': 'units', 'period': {'type': 'last_n', 'n': 3, 'unit': 'month'}, 'group_by': 'month',
     'breakdown': 'product', 'order': 'desc', 'limit': 5},
    {'metric': 'orders', 'period': {'type': 'range', 'start': {'month': 10, 'day': 1}, 'end': {'month': 10, 'day': 15}},
     'filters': {'region': ['Ankara', 'İzmir'], 'product': ['Vazo']}},
    {'metric': 'sales', 'period': {'type': 'unspecified'}},  # dönem sorusu çözümleyicide sorulur
]


def literal(alias):
    return set(typing.get_args(alias))


class ListsMatchTheToolTests(unittest.TestCase):
    """v2 sales_tools'tan içe aktarmıyor (döngü olmasın); listeler burada eşitlenir."""

    def test_enums_match_sales_tools(self):
        self.assertEqual(literal(v2.QueryMetric), set(tools.METRICS))
        self.assertEqual(literal(v2.PeriodType), set(PERIOD_TYPES))
        self.assertEqual(literal(v2.GroupBy), set(tools.GROUP_BY))
        self.assertEqual(literal(v2.Breakdown), set(tools.BREAKDOWNS))
        self.assertEqual(literal(v2.FilterField), set(FILTER_FIELDS))
        only =typing.get_args(typing.get_args(v2.QueryRequest.model_fields['only'].annotation)[0])
        self.assertEqual(set(only), set(SIGNS))
        self.assertEqual((v2.MAX_LIMIT, v2.MAX_BREAKDOWN), (tools.MAX_LIMIT, MAX_BREAKDOWN))
        self.assertEqual(set(v2.QueryRequest.model_fields), tools.QUERY_FIELDS)


class RoundTripTests(unittest.TestCase):
    def test_valid_calls_come_back_unchanged(self):
        for call in VALID_CALLS:
            with self.subTest(call=call):
                self.assertEqual(v2.parse_query_call(call), call)
                self.assertEqual(v2.parse_query_call(json.loads(json.dumps(call))), call)

    def test_tool_output_equals_contract_output(self):
        for call in VALID_CALLS:
            with self.subTest(call=call):
                self.assertEqual(tools._query_call(call), call)

    def test_period_fields_pass_through_and_resolver_still_asks(self):
        # Anlamsız ay sözleşmede reddedilmez: çözümleyici kullanıcıya sorar (davranış v1 ile aynı).
        call = v2.parse_query_call({'metric': 'sales', 'period': {'type': 'month', 'month': 13}})
        self.assertEqual(call['period'], {'type': 'month', 'month': 13})
        with self.assertRaises(PeriodError):
            resolve_period_spec(call['period'], date(2026, 12, 8))


class LenientInputTests(unittest.TestCase):
    """Modellerin dağınık girdisini _query_call toparlar; sonuç yine sözleşmeye uyar."""

    def test_messy_arguments_are_normalised(self):
        call = tools._query_call({'metric': 'sales', 'period': json.dumps(MONTH), 'compare_to': {'type': 'unspecified'},
                                  'group_by': 'product', 'limit': '5', 'order': '', 'only': '', 'sort_by': None,
                                  'breakdown': 'region', 'filters': {'region': ' Ankara ', 'product': []}})
        self.assertEqual(call, {'metric': 'sales', 'period': MONTH, 'group_by': 'product', 'order': 'desc',
                                'limit': 5, 'filters': {'region': ['Ankara']}})

    def test_breakdown_limit_is_capped(self):
        call = tools._query_call({'metric': 'sales', 'period': MONTH, 'group_by': 'month', 'breakdown': 'product',
                                  'limit': 40})
        self.assertEqual(call['limit'], MAX_BREAKDOWN)


class StrictOutputTests(unittest.TestCase):
    BAD = [
        ({'metric': 'sales'}, 'dönem yok'),
        ({'metric': 'revenue', 'period': MONTH}, 'bilinmeyen ölçü'),
        ({'metric': 'sales', 'period': {'month': 11}}, 'dönem türü yok'),
        ({'metric': 'sales', 'period': {'type': 'week'}}, 'bilinmeyen dönem türü'),
        ({'metric': 'sales', 'period': MONTH, 'extra': 1}, 'bilinmeyen alan'),
        ({'metric': 'sales', 'period': MONTH, 'compare_to': {'type': 'unspecified'}}, 'boş karşılaştırma'),
        ({'metric': 'sales', 'period': MONTH, 'breakdown': 'product'}, 'aylık olmayan kırılım'),
        ({'metric': 'sales', 'period': MONTH, 'group_by': 'product', 'order': 'desc'}, 'limit yok'),
        ({'metric': 'sales', 'period': MONTH, 'group_by': 'product'}, 'sıralamada order/limit yok'),
        ({'metric': 'sales', 'period': MONTH, 'order': 'desc', 'limit': 3}, 'sıralama değil'),
        ({'metric': 'sales', 'period': MONTH, 'group_by': 'month', 'breakdown': 'product', 'order': 'desc',
          'limit': 11}, 'kırılım sınırı'),
        ({'metric': 'sales', 'period': MONTH, 'group_by': 'month', 'only': 'negative'}, 'ayda only'),
        ({'metric': 'sales', 'period': MONTH, 'group_by': 'product', 'order': 'desc', 'limit': 5,
          'sort_by': 'change'}, 'karşılaştırmasız fark'),
        ({'metric': 'sales', 'period': MONTH, 'group_by': 'product', 'order': 'desc', 'limit': 5,
          'sort_by': 'value'}, 'varsayılan sort_by yazılmaz'),
        ({'metric': 'sales', 'period': MONTH, 'group_by': 'product', 'order': 'desc', 'limit': 0}, 'limit 0'),
        ({'metric': 'sales', 'period': MONTH, 'group_by': 'product', 'order': 'desc', 'limit': 51}, 'limit 51'),
        ({'metric': 'sales', 'period': MONTH, 'group_by': 'product', 'order': 'desc', 'limit': True}, 'limit bool'),
        ({'metric': 'sales', 'period': MONTH, 'group_by': 'product', 'order': 'desc', 'limit': '5'}, 'limit metin'),
        ({'metric': 'sales', 'period': MONTH, 'filters': {}}, 'boş filtre'),
        ({'metric': 'sales', 'period': MONTH, 'filters': {'region': []}}, 'boş liste'),
        ({'metric': 'sales', 'period': MONTH, 'filters': {'city': ['Ankara']}}, 'bilinmeyen filtre'),
        ({'metric': 'sales', 'period': MONTH, 'filters': {'region': ['Ankara', 'Ankara']}}, 'tekrar'),
        ({'metric': 'sales', 'period': MONTH, 'filters': {'region': [' Ankara']}}, 'kırpılmamış'),
    ]

    def test_contract_rejects_calls_the_tool_never_produces(self):
        for call, why in self.BAD:
            with self.subTest(why=why), self.assertRaises(ValidationError):
                v2.parse_query_call(call)

    def test_validation_error_is_a_value_error(self):
        # _query_call ValueError yakalayıp "invalid query arguments" der; pydantic hatası da ValueError.
        self.assertTrue(issubclass(ValidationError, ValueError))

    def test_model_call_violating_contract_runs_nothing(self):
        with self.assertRaises(ValueError):
            tools._query_call({'metric': 'sales', 'period': MONTH, 'group_by': 'product', 'limit': 0})


if __name__ == '__main__':
    unittest.main()
