"""Hand-calculated pilot expenses and product changes through the local report."""

from dataclasses import replace
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import pandas as pd

from src.contracts import ImportSettings
from src.contribution import prepare_contribution
from src.general_reports import build_analysis, render_html
from src.importing import ImportConfig, prepare, read_input


EXAMPLES = Path(__file__).resolve().parents[1] / 'examples'
SOURCE = EXAMPLES / 'pilot_profitability.csv'
COMPARE = json.loads((EXAMPLES / 'pilot_profitability_periods.json').read_text())


class PilotContributionTests(unittest.TestCase):
    def setUp(self):
        self.config = ImportConfig.load(EXAMPLES / 'pilot_profitability_mapping.json')
        self.raw = read_input(SOURCE, self.config)
        self.charts = patch('src.general_reports.make_charts', return_value=[])
        self.charts.start()
        self.addCleanup(self.charts.stop)

    def prepared(self, raw=None, config=None):
        config = self.config if config is None else config
        data = prepare(self.raw if raw is None else raw, config)
        frame, issue = prepare_contribution(data['frame'], config, data)
        self.assertIsNone(issue)
        return frame

    def report(self, source=SOURCE, config=None, **kwargs):
        return build_analysis(source, config or self.config, comparison=COMPARE, **kwargs)

    def test_panel_totals_and_product_change_reconcile(self):
        frame = self.prepared()
        orders = frame.groupby('order_id')[['allocated_commission', 'allocated_shipping_cost']].sum()
        self.assertEqual(orders.loc['SYN-100'].tolist(), [4500, 3000])
        self.assertEqual(orders.loc['SYN-200'].tolist(), [5400, 5520])
        result = self.report()
        bridge = result['partitions'][0]['product_contribution']
        a, b = bridge['products']
        self.assertEqual((a['product'], b['product']), ('SKU-A', 'SKU-B'))
        self.assertEqual(a['baseline']['result'], 4000)
        self.assertEqual(a['current']['result'], 2400)
        self.assertEqual(a['effects'], {'volume': 600, 'list_price': 0, 'discount': 0,
                                        'product_cost': -1320, 'commission': 0, 'shipping_cost': -880})
        self.assertEqual(bridge['change'], -1260)
        self.assertEqual(bridge['baseline']['net_unit_price'], 200)
        self.assertEqual(bridge['current']['net_unit_price'], 200)
        self.assertEqual(a['current']['net_unit_price'], 200)
        self.assertEqual(sum(row['change'] for row in bridge['products']), bridge['change'])
        for row in bridge['products']:
            self.assertAlmostEqual(sum(row['effects'].values()), row['change'])
            self.assertAlmostEqual(sum(row['components'].values()), row['change'])
        self.assertEqual(a['scenario']['target'], 4000)
        self.assertEqual(a['orders'][1]['allocated_shipping_cost'], 2760)
        html = render_html(result)
        self.assertIn('Müdahale senaryosu', html)
        self.assertIn('Gerçekleşen birim satış tutarı = toplam net satış', html)
        self.assertIn('Kâr marjı (%) = toplam katkı ÷ net satış', html)
        self.assertIn('<th>Güncel katkı</th>', html)
        for label in ('Satış adedi', 'Komisyon ücreti', 'Kargo ücreti', 'Toplam katkı'):
            self.assertIn(f'<td>{label}</td>', html)
        json.dumps(result, allow_nan=False)

    def test_product_filter_preserves_full_order_allocation(self):
        result = self.report(filters={'segments': {'product_id': ['SKU-A']}})
        bridge = result['partitions'][0]['product_contribution']
        self.assertEqual(bridge['current']['shipping_cost'], 2760)
        self.assertEqual(bridge['change'], -1600)

    def test_fee_modes_distinguish_equal_line_fees_and_single_order_amount(self):
        raw = self.raw.copy()
        raw['Commission Amount'] = ['30', '30', '20', '25']
        raw['Shipping Cost'] = ['50.01', '', '65', '']
        config = replace(self.config, contribution={**self.config.contribution, 'shipping_cost': 'order_single'})
        frame = self.prepared(raw, config)
        self.assertEqual(frame.allocated_commission.iloc[:2].tolist(), [30, 30])
        self.assertEqual(frame.allocated_shipping_cost.tolist(), [25.01, 25.0, 32.5, 32.5])

    def test_zero_expense_and_unverified_expenses_are_distinct(self):
        raw = self.raw.copy()
        raw['Shipping Cost'] = ['0', '0', '5', '6']
        raw.loc[0, 'Commission Amount'] = ''
        frame = self.prepared(raw)
        self.assertEqual(frame.allocated_shipping_cost.iloc[:2].tolist(), [0, 0])
        self.assertTrue(pd.isna(frame.contribution.iloc[0]))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'invalid.csv'
            raw.to_csv(path, index=False)
            bridge = self.report(path)['partitions'][0]['product_contribution']
            self.assertEqual(bridge['status'], 'unavailable')
            self.assertIn('SYN-200', bridge['message'])
            self.assertNotIn('products', bridge)

    def test_signed_returns_do_not_get_a_unit_effect(self):
        raw = self.raw.copy()
        raw.loc[2, ['Quantity', 'Net Sales', 'Commission Amount', 'Shipping Cost']] = ['-10', '-2000', '-250', '-150']
        config = replace(self.config, allow_returns=True,
                         contribution={**self.config.contribution, 'shipping_cost': 'line'})
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'returns.csv'
            raw.to_csv(path, index=False)
            bridge = self.report(path, config)['partitions'][0]['product_contribution']
        a = next(row for row in bridge['products'] if row['product'] == 'SKU-A')
        self.assertEqual(a['status'], 'unseparated')
        self.assertEqual(a['current']['result'], -280)
        self.assertIsNone(a['current']['net_unit_price'])
        self.assertNotIn('scenario', a)

    def test_xlsx_and_reported_profit_reconciliation(self):
        raw = self.raw.copy()
        raw['Reported Profit'] = [4000, 6500, 2399, 6840]
        config = replace(self.config, mapping={**self.config.mapping, 'profit': 'Reported Profit'},
                         contribution={**self.config.contribution, 'compare_reported_profit': True})
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'pilot.xlsx'
            raw.to_excel(path, index=False)
            result = self.report(path, config)
            self.assertIn('Hesaplanan katkı − dosyadaki kâr', render_html(result))
        bridge = result['partitions'][0]['product_contribution']
        self.assertEqual(bridge['baseline']['profit_difference'], 0)
        self.assertEqual(bridge['current']['profit_difference'], 1)
        self.assertEqual(ImportSettings.model_validate(config.payload()).model_dump(), config.payload())
        legacy = ImportConfig(mapping={'sales': 'Sales'}, mapping_reviewed=True).payload()
        self.assertEqual(ImportSettings.model_validate(legacy).model_dump(), legacy)

    def test_supplied_profit_is_compared_without_fabricated_expenses(self):
        raw = pd.DataFrame({
            'date': ['2026-01-01', '2026-02-01'], 'sales': [10, 10], 'profit': [4, 2],
            'product_id': ['A', 'B'], 'order_id': ['one', 'two']
        })
        config = ImportConfig(mapping={column: column for column in raw}, mapping_reviewed=True)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'legacy.csv'
            raw.to_csv(path, index=False)
            report = self.report(path, config)
            bridge = report['partitions'][0]['product_contribution']
        self.assertEqual(bridge['basis'], 'supplied_profit')
        self.assertEqual(bridge['change'], -2)
        self.assertEqual([row['status'] for row in bridge['products']], ['absent', 'new'])
        self.assertNotIn('components', bridge['products'][0])
        self.assertIn('<td>Toplam kâr</td>', render_html(report))
