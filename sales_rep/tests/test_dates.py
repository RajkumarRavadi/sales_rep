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


class TestMonthsAndRhythm(unittest.TestCase):
	def test_month_keys_cross_year(self):
		from sales_rep.utils.dates import month_keys

		self.assertEqual(month_keys(date(2027, 2, 10), 4), ["2026-11", "2026-12", "2027-01", "2027-02"])
		self.assertEqual(month_keys(TODAY, 1), ["2026-12"])

	def test_first_day_months_back(self):
		from sales_rep.utils.dates import first_day_months_back

		self.assertEqual(first_day_months_back(TODAY, 3), date(2026, 9, 1))
		self.assertEqual(first_day_months_back(date(2027, 2, 10), 3), date(2026, 11, 1))
		self.assertEqual(first_day_months_back(TODAY, 0), date(2026, 12, 1))
		self.assertEqual(first_day_months_back(TODAY, 12), date(2025, 12, 1))

	def test_bucket_fills_empty_months(self):
		from sales_rep.utils.dates import bucket_by_month

		keys = ["2026-10", "2026-11", "2026-12"]
		rows = [
			(date(2026, 11, 3), 100),
			("2026-11-20", 50.5),
			(date(2026, 12, 1), -20),
			(date(2026, 1, 1), 999),
		]
		self.assertEqual(bucket_by_month(rows, keys), {"2026-10": 0.0, "2026-11": 150.5, "2026-12": -20.0})

	def test_average_gap(self):
		from sales_rep.utils.dates import average_gap_days

		self.assertIsNone(average_gap_days([]))
		self.assertIsNone(average_gap_days([date(2026, 12, 1)]))
		self.assertEqual(average_gap_days([date(2026, 12, 21), date(2026, 12, 1), date(2026, 12, 11)]), 10)

	def test_average_days_late(self):
		from sales_rep.utils.dates import average_days_late

		self.assertIsNone(average_days_late([]))
		self.assertIsNone(average_days_late([(date(2026, 12, 1), None)]))
		pairs = [(date(2026, 12, 1), date(2026, 12, 11)), (date(2026, 12, 1), date(2026, 11, 20))]
		self.assertEqual(average_days_late(pairs), 5)  # 10 late + early counts 0
