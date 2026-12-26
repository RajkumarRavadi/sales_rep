"""Integration tests for the transaction list, detail and workflow endpoints (need a site with ERPNext).

Read only: they use whatever documents the site has, and only check shapes and agreement.

bench --site <site> run-tests --module sales_rep.tests.test_transactions_api
"""

import frappe
from frappe.tests import IntegrationTestCase

from sales_rep.api.transactions.common import KINDS, STATUS
from sales_rep.api.transactions.transaction_details import get_transaction
from sales_rep.api.transactions.transaction_listing import get_transactions
from sales_rep.api.transactions.workflow import get_workflow


class TestTransactionsApi(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")

	def test_every_tab_lists_and_opens(self):
		for key in KINDS:
			for state in ("submitted", "draft", "cancelled"):
				result = get_transactions(type=key, state=state, page_size=3)
				self.assertEqual(result["type"], key)
				self.assertEqual([s["id"] for s in result["statuses"]], list(STATUS[key]))
				for row in result["data"]:
					self.assertIn(row["app_status"], STATUS[key])
					detail = get_transaction(doctype=row["doctype"], name=row["name"])
					# The list and the detail page use the same status rules.
					self.assertEqual(detail["app_status"], row["app_status"])
					self.assertEqual(detail["type"], key)
					self.assertTrue(detail["track"]["steps"])

	def test_filters_and_scope(self):
		self.assertEqual(get_transactions(type="orders", page=999)["data"], [])
		mine = get_transactions(type="orders", scope="mine")
		self.assertLessEqual(
			mine["pagination"]["total"], get_transactions(type="orders")["pagination"]["total"]
		)
		for status in STATUS["invoices"]:
			for row in get_transactions(type="invoices", status=status, page_size=5)["data"]:
				self.assertEqual(row["app_status"], status)

	def test_bad_input(self):
		for kwargs in (
			{"type": "nope"},
			{"type": "orders", "status": "paid"},
			{"type": "orders", "sort": "x"},
		):
			with self.assertRaises(frappe.ValidationError):
				get_transactions(**kwargs)
		with self.assertRaises(frappe.DoesNotExistError):
			get_transaction(doctype="Sales Order", name="No Such Order")

	def test_workflow_shape(self):
		for key in KINDS:
			result = get_workflow(type=key)
			self.assertIn(result["source"], ("workflow", "lifecycle"))
