"""Integration tests for the sales and target helpers behind Home and Results (need a site).

bench --site <site> run-tests --module sales_rep.tests.test_home_results_api
"""

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, getdate

from sales_rep.setup.demo import create_customer, ensure_sales_person
from sales_rep.utils.dates import month_start
from sales_rep.utils.sales import (
	order_stats,
	receivables,
	roll_up,
	sold_by_customer,
	sold_by_item,
	sold_by_item_group,
	sold_by_person,
)
from sales_rep.utils.targets import monthly_target

PREFIX = "SR Home Test"
TODAY = getdate()
START = month_start(TODAY)


def _insert(doc: dict) -> str:
	row = frappe.get_doc(doc)
	row.name = row.name or f"{PREFIX}-{frappe.generate_hash(length=10)}"
	row.db_insert()
	return row.name


def credited_order(
	customer, people: dict[str, float], lines: list[tuple[str, str, float]], day=None, docstatus=1
):
	"""Bare submitted Sales Order with Sales Team rows {person: percent} and lines (item, group, amount)."""
	day = day or TODAY
	total = sum(amount for _i, _g, amount in lines)
	name = _insert(
		{
			"doctype": "Sales Order",
			"customer": customer,
			"customer_name": customer,
			"transaction_date": day,
			"base_net_total": total,
			"docstatus": docstatus,
		}
	)
	for idx, (person, percent) in enumerate(people.items(), 1):
		_insert(
			{
				"doctype": "Sales Team",
				"parent": name,
				"parenttype": "Sales Order",
				"parentfield": "sales_team",
				"idx": idx,
				"sales_person": person,
				"allocated_percentage": percent,
				"allocated_amount": total * percent / 100,
			}
		)
	for idx, (item, group, amount) in enumerate(lines, 1):
		_insert(
			{
				"doctype": "Sales Order Item",
				"parent": name,
				"parenttype": "Sales Order",
				"parentfield": "items",
				"idx": idx,
				"item_code": item,
				"item_name": item,
				"item_group": group,
				"base_net_amount": amount,
			}
		)
	return name


def ensure_item_group(name, parent=None):
	if not frappe.db.exists("Item Group", name):
		frappe.get_doc(
			{
				"doctype": "Item Group",
				"item_group_name": name,
				"parent_item_group": parent
				or frappe.db.get_value(
					"Item Group", {"is_group": 1, "parent_item_group": ("is", "not set")}, "name"
				),
				"is_group": 1 if parent is None else 0,
			}
		).insert(ignore_permissions=True)
	return name


class TestHomeResultsHelpers(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		cls.rep = ensure_sales_person(f"{PREFIX} Rep")
		cls.other = ensure_sales_person(f"{PREFIX} Other")
		cls.lighting = ensure_item_group(f"{PREFIX} Lighting")
		cls.led = ensure_item_group(f"{PREFIX} LED", parent=cls.lighting)
		cls.wires = ensure_item_group(f"{PREFIX} Wires", parent=cls.lighting)
		cls.customer = create_customer(f"{PREFIX} - Shop", cls.rep)

		# shared order: rep 60%, other 40%; a draft and last month's order are not counted this month
		credited_order(
			cls.customer, {cls.rep: 60, cls.other: 40}, [("LED-9", cls.led, 1000), ("WIRE", cls.wires, 500)]
		)
		credited_order(cls.customer, {cls.rep: 100}, [("LED-9", cls.led, 2000)])
		credited_order(cls.customer, {cls.rep: 100}, [("LED-9", cls.led, 99999)], docstatus=0)
		credited_order(cls.customer, {cls.rep: 100}, [("WIRE", cls.wires, 700)], day=add_days(START, -5))

		_insert(
			{
				"doctype": "Sales Invoice",
				"customer": cls.customer,
				"posting_date": add_days(TODAY, -40),
				"due_date": add_days(TODAY, -10),
				"outstanding_amount": 300,
				"docstatus": 1,
			}
		)
		_insert(
			{
				"doctype": "Sales Invoice",
				"customer": cls.customer,
				"posting_date": TODAY,
				"due_date": add_days(TODAY, 20),
				"outstanding_amount": 200,
				"docstatus": 1,
			}
		)

	def test_sold_and_orders_credit_each_person_their_share(self):
		self.assertEqual(order_stats(self.rep, START, TODAY), (2, 900 + 2000))
		sold = sold_by_person([self.rep, self.other], START, TODAY)
		self.assertEqual(sold[self.rep], 2900)
		self.assertEqual(sold[self.other], 600)

	def test_items_groups_and_roll_up(self):
		items = {i["item_code"]: i["amount"] for i in sold_by_item(self.rep, START, TODAY)}
		self.assertEqual(items, {"LED-9": 600 + 2000, "WIRE": 300})
		groups = sold_by_item_group(self.rep, START, TODAY)
		self.assertEqual(groups[self.led], 2600)
		rolled = roll_up(groups, [self.lighting])
		self.assertEqual(rolled[self.lighting], 2900)

	def test_customers_and_receivables(self):
		rows = sold_by_customer(self.rep, START, TODAY)
		self.assertEqual(
			(rows[0]["customer"], rows[0]["amount"], rows[0]["orders"]), (self.customer, 2900, 2)
		)
		self.assertEqual(receivables(self.rep, TODAY), {"total": 500.0, "overdue": 300.0, "not_due": 200.0})

	def test_monthly_target_without_rows_is_none(self):
		self.assertEqual(monthly_target(self.rep, START), {"total": None, "groups": {}})
