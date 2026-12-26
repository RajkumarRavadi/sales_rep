"""Integration tests for the customer detail APIs (need a site with ERPNext).

bench --site <site> run-tests --module sales_rep.tests.test_customer_detail_api
"""

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, getdate

from sales_rep.api.customer import get_customers as old_path_get_customers
from sales_rep.api.customers.customer_details import (
	_monthly_sales,
	_sales_team,
	_suggestions,
	_top_items,
	get_customer_overview,
)
from sales_rep.api.customers.customer_transactions import get_customer_transactions
from sales_rep.setup.demo import create_customer, ensure_sales_person
from sales_rep.utils.rep import RepContext

PREFIX = "SR Detail Test"
TODAY = getdate()


def _insert(doc: dict) -> str:
	"""Bare row with only the fields the APIs read (no GL, no validation)."""
	row = frappe.get_doc(doc)
	row.name = row.name or f"{PREFIX}-{frappe.generate_hash(length=10)}"
	row.db_insert()
	return row.name


def invoice(customer, total, days_ago, due_in, outstanding=None, docstatus=1, is_return=0, items=()):
	name = _insert(
		{
			"doctype": "Sales Invoice",
			"customer": customer,
			"posting_date": add_days(TODAY, -days_ago),
			"due_date": add_days(TODAY, due_in),
			"base_grand_total": total,
			"grand_total": total,
			"outstanding_amount": total if outstanding is None else outstanding,
			"is_return": is_return,
			"docstatus": docstatus,
		}
	)
	for idx, (item_code, qty, amount) in enumerate(items, 1):
		_insert(
			{
				"doctype": "Sales Invoice Item",
				"parent": name,
				"parenttype": "Sales Invoice",
				"parentfield": "items",
				"idx": idx,
				"item_code": item_code,
				"item_name": item_code,
				"qty": qty,
				"base_net_amount": amount,
			}
		)
	return name


def order(customer, total, days_ago, per_delivered=0, status="To Deliver and Bill", docstatus=1, lines=1):
	name = _insert(
		{
			"doctype": "Sales Order",
			"customer": customer,
			"transaction_date": add_days(TODAY, -days_ago),
			"delivery_date": add_days(TODAY, -days_ago + 2),
			"base_grand_total": total,
			"grand_total": total,
			"per_delivered": per_delivered,
			"status": status,
			"docstatus": docstatus,
		}
	)
	for idx in range(1, lines + 1):
		_insert(
			{
				"doctype": "Sales Order Item",
				"parent": name,
				"parenttype": "Sales Order",
				"parentfield": "items",
				"idx": idx,
			}
		)
	return name


def payment(against_invoice, days_ago):
	_insert(
		{
			"doctype": "Payment Ledger Entry",
			"posting_date": add_days(TODAY, -days_ago),
			"voucher_type": "Payment Entry",
			"voucher_no": f"{PREFIX}-PE-{frappe.generate_hash(length=6)}",
			"against_voucher_type": "Sales Invoice",
			"against_voucher_no": against_invoice,
			"delinked": 0,
		}
	)


def ensure_item(code):
	if not frappe.db.exists("Item", code):
		frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": code,
				"item_name": code,
				"item_group": frappe.db.get_value("Item Group", {"is_group": 0}, "name")
				or frappe.db.get_value("Item Group", {}, "name"),
				"stock_uom": frappe.db.get_value("UOM", {}, "name"),
				"is_stock_item": 0,
				"is_sales_item": 1,
			}
		).insert(ignore_permissions=True)
	return code


class TestCustomerDetail(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")

		# Sales Person tree: a manager group under the root, a rep under it
		cls.manager = f"{PREFIX} Manager"
		if not frappe.db.exists("Sales Person", cls.manager):
			ensure_sales_person(cls.manager)
			frappe.db.set_value("Sales Person", cls.manager, "is_group", 1)
		cls.rep = ensure_sales_person(f"{PREFIX} Rep")
		frappe.db.set_value("Sales Person", cls.rep, "parent_sales_person", cls.manager)

		cls.customer = create_customer(
			f"{PREFIX} - Main",
			cls.rep,
			mobile_no="9000000099",
			address={"address_line1": "12 Eluru Road", "city": "Vijayawada", "pincode": "520010"},
		)
		cls.peer = create_customer(f"{PREFIX} - Peer", None)
		cls.empty = create_customer(f"{PREFIX} - Empty", None)
		frappe.db.set_value(
			"Customer",
			cls.peer,
			"customer_group",
			frappe.db.get_value("Customer", cls.customer, "customer_group"),
		)

		for code in ("SRD-WIRE", "SRD-BULB", "SRD-FAN", "SRD-MCB"):
			ensure_item(code)

		c = cls.customer
		# invoices: one overdue (part paid), one due soon, one paid late, one paid early, a return, a draft
		cls.inv_overdue = invoice(c, 24800, 50, -19, outstanding=12400, items=[("SRD-WIRE", 10, 20000)])
		cls.inv_due = invoice(c, 30250, 25, 2, items=[("SRD-BULB", 50, 30000)])
		cls.inv_late = invoice(c, 21350, 80, -50, outstanding=0, items=[("SRD-FAN", 2, 5000)])
		cls.inv_early = invoice(c, 18700, 120, -90, outstanding=0, items=[("SRD-FAN", 1, 2500)])
		invoice(c, -500, 10, 0, outstanding=0, is_return=1)
		invoice(c, 7777, 5, 30, docstatus=0)
		payment(cls.inv_late, 40)  # 10 days late
		payment(cls.inv_early, 95)  # 5 days early -> counts 0
		# peer bought MCB recently; the customer never did
		invoice(cls.peer, 9000, 20, 10, items=[("SRD-MCB", 5, 9000)])

		# orders: 3 submitted (gap 20 days), one delivered, one partly, one placed; plus a draft
		cls.so_old = order(c, 20000, 40, per_delivered=100, status="Completed", lines=2)
		cls.so_mid = order(c, 30000, 20, per_delivered=50, status="To Deliver and Bill", lines=3)
		cls.so_new = order(c, 10000, 0, lines=1)
		order(c, 99999, 1, docstatus=0)

	def tearDown(self):
		frappe.set_user("Administrator")

	# ------------------------------------------------------------ overview

	def test_overview_shape_and_about(self):
		data = get_customer_overview(customer=self.customer, months="5")
		self.assertEqual(set(data), {"customer", "company", "currency", "about", "insights"})
		about = data["about"]
		self.assertEqual(about["overdue"], {"amount": 12400.0, "days": 19, "invoices": 1})
		self.assertEqual(about["next_due"], {"amount": 30250.0, "due_date": str(add_days(TODAY, 2))})
		self.assertEqual(about["address"]["city"], "Vijayawada")
		self.assertIn("520010", about["address"]["one_line"])
		self.assertIsNone(about["credit"]["limit"])
		self.assertIsNone(about["credit"]["used_percent"])
		self.assertEqual(data["customer"]["customer_since"], str(add_days(TODAY, -120).year))

	def test_sales_team_marks_you_and_manager(self):
		me = RepContext(user="x", employee=None, sales_person=self.rep, is_manager=False)
		team = _sales_team(self.customer, me)
		self.assertEqual(
			[(t["sales_person"], t["role"], t["is_you"]) for t in team],
			[(self.rep, "Sales rep", True), (self.manager, "Manager", False)],
		)

	def test_insights(self):
		insights = get_customer_overview(customer=self.customer, months="12")["insights"]
		self.assertEqual(len(insights["monthly_sales"]), 12)
		self.assertTrue(insights["monthly_sales"][-1]["partial"])
		self.assertEqual(insights["order_gap_days"], 20)
		self.assertEqual(insights["next_order_expected"], str(add_days(TODAY, 20)))
		self.assertEqual(insights["average_order_value"], 20000.0)
		self.assertEqual(insights["average_days_late"], 5)  # (10 + 0) / 2

	def test_monthly_sales_counts_returns_and_skips_drafts(self):
		months = _monthly_sales(self.customer, 12, TODAY)
		expected = 24800 + 30250 + 21350 + 18700 - 500  # draft 7777 excluded
		self.assertEqual(round(sum(m["amount"] for m in months), 2), expected)

	def test_top_items_and_suggestions(self):
		top = _top_items(self.customer, add_days(TODAY, -365))
		self.assertEqual([t["item_code"] for t in top], ["SRD-BULB", "SRD-WIRE", "SRD-FAN"])
		row = frappe.db.get_value("Customer", self.customer, ["name", "customer_group"], as_dict=True)
		suggestions = _suggestions(row, TODAY)
		self.assertIn(("SRD-FAN", "stopped"), [(s["item_code"], s["reason"]) for s in suggestions])
		self.assertIn(("SRD-MCB", "similar_customers"), [(s["item_code"], s["reason"]) for s in suggestions])

	def test_customer_without_history(self):
		insights = get_customer_overview(customer=self.empty)["insights"]
		self.assertEqual(len(insights["monthly_sales"]), 10)
		self.assertIsNone(insights["order_gap_days"])
		self.assertIsNone(insights["average_days_late"])
		self.assertEqual(insights["top_items"], [])

	def test_overview_errors(self):
		with self.assertRaises(frappe.DoesNotExistError):
			get_customer_overview(customer="No Such Customer 404")
		with self.assertRaises(frappe.ValidationError):
			get_customer_overview(customer=self.customer, months="13")
		with self.assertRaises(frappe.ValidationError):
			get_customer_overview()

	# -------------------------------------------------------- transactions

	def test_orders(self):
		data = get_customer_transactions(customer=self.customer, type="orders")
		self.assertEqual([r["name"] for r in data["data"]], [self.so_new, self.so_mid, self.so_old])
		self.assertEqual([r["app_status"] for r in data["data"]], ["placed", "partly_delivered", "delivered"])
		self.assertEqual([r["items_count"] for r in data["data"]], [1, 3, 2])
		self.assertEqual(data["summary"]["to_deliver"], 2)
		self.assertEqual(data["pagination"]["total"], 3)

	def test_invoices(self):
		data = get_customer_transactions(customer=self.customer, type="invoices", page_size="50")
		by_name = {r["name"]: r for r in data["data"]}
		self.assertEqual(data["pagination"]["total"], 5)  # draft excluded, return included
		self.assertEqual(
			(by_name[self.inv_overdue]["app_status"], by_name[self.inv_overdue]["days_late"]), ("overdue", 19)
		)
		self.assertEqual(by_name[self.inv_due]["app_status"], "due")
		self.assertEqual(by_name[self.inv_late]["app_status"], "paid")
		self.assertEqual(data["summary"]["overdue"]["amount"], 12400.0)
		self.assertEqual(data["summary"]["outstanding_total"], 42650.0)

	def test_pagination_and_summary_stable(self):
		first = get_customer_transactions(customer=self.customer, type="invoices", page="1", page_size="2")
		second = get_customer_transactions(customer=self.customer, type="invoices", page="2", page_size="2")
		third = get_customer_transactions(customer=self.customer, type="invoices", page="3", page_size="2")
		names = [r["name"] for p in (first, second, third) for r in p["data"]]
		self.assertEqual(len(names), 5)
		self.assertEqual(len(set(names)), 5)
		self.assertEqual(first["summary"], second["summary"])

	def test_status_filter(self):
		data = get_customer_transactions(customer=self.customer, type="invoices", status="overdue")
		self.assertEqual([r["name"] for r in data["data"]], [self.inv_overdue])
		data = get_customer_transactions(customer=self.customer, type="orders", status="placed")
		self.assertEqual([r["name"] for r in data["data"]], [self.so_new])

	def test_transaction_errors(self):
		with self.assertRaises(frappe.ValidationError):
			get_customer_transactions(customer=self.customer, type="quotes")
		with self.assertRaises(frappe.ValidationError):
			get_customer_transactions(customer=self.customer, type="orders", status="paid")
		with self.assertRaises(frappe.DoesNotExistError):
			get_customer_transactions(customer="No Such Customer 404")

	# ----------------------------------------------------- listing regression

	def test_old_listing_path_still_works(self):
		data = old_path_get_customers(search=PREFIX, page_size="50")
		self.assertIn(self.customer, [r["customer"] for r in data["data"]])
