"""Target splitting (needs frappe importable, so runs with bench run-tests)."""

import unittest

from sales_rep.utils.targets import combine, month_share


class TestTargetMaths(unittest.TestCase):
	def test_month_share(self):
		self.assertAlmostEqual(month_share(None, 5), 1 / 12)
		self.assertEqual(month_share({"December": 12.0}, 12), 0.12)
		self.assertEqual(month_share({"December": 12.0}, 1), 0)

	def test_combine_groups_and_total(self):
		dist = {"D1": {"December": 12.0}}
		rows = [
			{"item_group": "Lighting", "target_amount": 2400000, "distribution_id": "D1"},
			{"item_group": "Wires", "target_amount": 1200000, "distribution_id": None},
		]
		self.assertEqual(
			combine(rows, 12, dist), {"total": 388000.0, "groups": {"Lighting": 288000.0, "Wires": 100000.0}}
		)
		with_total = [*rows, {"item_group": None, "target_amount": 9600000, "distribution_id": None}]
		self.assertEqual(combine(with_total, 12, dist)["total"], 800000.0)
		self.assertEqual(combine([], 12, dist), {"total": None, "groups": {}})
