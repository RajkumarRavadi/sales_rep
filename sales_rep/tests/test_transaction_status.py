"""Pure unit tests for order and invoice app_status mapping: no site needed."""

import unittest
from datetime import date

from sales_rep.utils.transaction_status import invoice_app_status, order_app_status

TODAY = date(2026, 12, 26)


class TestOrderStatus(unittest.TestCase):
	def test_mapping(self):
		cases = [
			("To Deliver and Bill", 0, "placed"),
			("To Deliver", None, "placed"),
			("To Deliver and Bill", 40, "partly_delivered"),
			("To Bill", 100, "delivered"),
			("Completed", 100, "delivered"),
			("Completed", 0, "delivered"),
			("On Hold", 0, "on_hold"),
			("On Hold", 50, "on_hold"),
			("Closed", 30, "closed"),
			("Closed", 100, "delivered"),
			("To Deliver and Bill", 99.99, "partly_delivered"),
		]
		for status, delivered, expected in cases:
			with self.subTest(status=status, delivered=delivered):
				self.assertEqual(order_app_status(status, delivered), expected)


class TestInvoiceStatus(unittest.TestCase):
	def test_mapping(self):
		cases = [
			(1, -500, date(2026, 11, 1), ("return", None)),
			(0, 0, date(2026, 11, 1), ("paid", None)),
			(0, -1, date(2026, 11, 1), ("paid", None)),
			(0, 100, date(2026, 12, 7), ("overdue", 19)),
			(0, 100, TODAY, ("due", None)),
			(0, 100, date(2027, 1, 5), ("due", None)),
			(0, 100, None, ("due", None)),
			(0, 100, "2026-12-25", ("overdue", 1)),
		]
		for is_return, outstanding, due, expected in cases:
			with self.subTest(is_return=is_return, outstanding=outstanding, due=due):
				self.assertEqual(invoice_app_status(is_return, outstanding, due, TODAY), expected)
