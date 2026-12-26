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


class TestMonthPeriods(unittest.TestCase):
	def test_month_bounds_and_add(self):
		from sales_rep.utils.dates import add_months, month_end, month_start

		self.assertEqual(month_start(TODAY), date(2026, 12, 1))
		self.assertEqual(month_end(date(2028, 2, 10)), date(2028, 2, 29))
		self.assertEqual(add_months(date(2026, 3, 31), -1), date(2026, 2, 28))
		self.assertEqual(add_months(date(2026, 1, 15), -2), date(2025, 11, 15))
		self.assertEqual(add_months(date(2026, 12, 5), 1), date(2027, 1, 5))

	def test_same_days_last_month(self):
		from sales_rep.utils.dates import same_days_last_month

		self.assertEqual(same_days_last_month(TODAY), (date(2026, 11, 1), date(2026, 11, 26)))
		self.assertEqual(same_days_last_month(date(2026, 3, 30)), (date(2026, 2, 1), date(2026, 2, 28)))
		self.assertEqual(same_days_last_month(date(2026, 1, 10)), (date(2025, 12, 1), date(2025, 12, 10)))

	def test_parse_month(self):
		from sales_rep.utils.dates import parse_month

		self.assertEqual(parse_month(None, TODAY), date(2026, 12, 1))
		self.assertEqual(parse_month("2026-07", TODAY), date(2026, 7, 1))
		for bad in ("2026-13", "26-07", "2026/07", "abc"):
			with self.assertRaises(ValueError):
				parse_month(bad, TODAY)

	def test_progress_working_days_and_change(self):
		from sales_rep.utils.dates import month_progress, percent_change, recent_working_days

		self.assertEqual(month_progress(TODAY), {"days_in_month": 31, "days_gone": 26, "days_left": 5})
		days = recent_working_days(date(2026, 12, 28))  # a Monday
		self.assertEqual(len(days), 6)
		self.assertNotIn(date(2026, 12, 27), days)  # Sunday skipped
		self.assertEqual(days[-1], date(2026, 12, 28))
		self.assertEqual(percent_change(77, 100), -23)
		self.assertIsNone(percent_change(50, 0))
