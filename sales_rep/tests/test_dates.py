import unittest
from datetime import date, datetime

from sales_rep.utils.dates import days_since, order_window_start, to_date

TODAY = date(2026, 12, 26)


class TestDates(unittest.TestCase):
	def test_to_date_accepts_common_shapes(self):
		self.assertEqual(to_date("2026-12-01"), date(2026, 12, 1))
		self.assertEqual(to_date("2026-12-01 10:30:00"), date(2026, 12, 1))
		self.assertEqual(to_date(datetime(2026, 12, 1, 9)), date(2026, 12, 1))
		self.assertIsNone(to_date(None))
		self.assertIsNone(to_date(""))

	def test_days_since(self):
		self.assertEqual(days_since(date(2026, 12, 20), TODAY), 6)
		self.assertEqual(days_since(TODAY, TODAY), 0)
		self.assertEqual(days_since(date(2027, 1, 5), TODAY), 0)  # future never negative
		self.assertIsNone(days_since(None, TODAY))

	def test_order_window_start(self):
		self.assertEqual(order_window_start(TODAY), date(2026, 11, 26))
