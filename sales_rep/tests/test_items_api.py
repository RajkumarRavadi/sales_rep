"""Integration tests for the item lists and item details (need a site with ERPNext).

bench --site <site> run-tests --module sales_rep.tests.test_items_api
"""

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, getdate

from sales_rep.api.items.all_items import get_all_items
from sales_rep.api.items.coming_soon import get_coming_soon
from sales_rep.api.items.item_details import get_item_details
from sales_rep.api.items.low_stock import get_low_stock
from sales_rep.api.items.overstock import get_overstock
from sales_rep.api.items.top_selling import get_top_selling

PREFIX = "SRIT"
TODAY = getdate()


def _insert(doc: dict) -> str:
	row = frappe.get_doc(doc)
	row.name = row.name or f"{PREFIX}-{frappe.generate_hash(length=10)}"
	row.db_insert()
	return row.name


def make_item(code, name, stock=0.0, price=None, group=None, reorder=None):
	if not frappe.db.exists("Item", code):
		frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": code,
				"item_name": name,
				"item_group": group,
				"stock_uom": frappe.db.get_value("UOM", {}, "name"),
				"is_stock_item": 1,
				"is_sales_item": 1,
				"reorder_levels": [
					{
						"warehouse": frappe.db.get_value("Warehouse", {"is_group": 0}, "name"),
						"warehouse_reorder_level": reorder,
						"warehouse_reorder_qty": reorder,
						"material_request_type": "Purchase",
					}
				]
				if reorder
				else [],
			}
		).insert(ignore_permissions=True)
	if stock:
		_insert(
			{
				"doctype": "Bin",
				"item_code": code,
				"warehouse": frappe.db.get_value("Warehouse", {"is_group": 0}, "name"),
				"actual_qty": stock,
			}
		)
	if price is not None:
		_insert(
			{
				"doctype": "Item Price",
				"item_code": code,
				"price_list": PRICE_LIST,
				"price_list_rate": price,
				"selling": 1,
			}
		)
	return code


def sold(code, qty, days_ago=1):
	order = _insert(
		{
			"doctype": "Sales Order",
			"customer": "x",
			"transaction_date": add_days(TODAY, -days_ago),
			"docstatus": 1,
		}
	)
	_insert(
		{
			"doctype": "Sales Order Item",
			"parent": order,
			"parenttype": "Sales Order",
			"parentfield": "items",
			"item_code": code,
			"qty": qty,
			"stock_qty": qty,
			"base_net_amount": qty * 10,
			"docstatus": 1,
		}
	)


def incoming(code, qty, days_ahead):
	order = _insert(
		{"doctype": "Purchase Order", "supplier": "x", "status": "To Receive and Bill", "docstatus": 1}
	)
	_insert(
		{
			"doctype": "Purchase Order Item",
			"parent": order,
			"parenttype": "Purchase Order",
			"parentfield": "items",
			"item_code": code,
			"qty": qty,
			"received_qty": 0,
			"conversion_factor": 1,
			"schedule_date": add_days(TODAY, days_ahead),
			"docstatus": 1,
		}
	)


PRICE_LIST = "SRIT Selling"


class TestItemLists(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		if not frappe.db.exists("Price List", PRICE_LIST):
			frappe.get_doc(
				{"doctype": "Price List", "price_list_name": PRICE_LIST, "selling": 1, "currency": "INR"}
			).insert()
		group = frappe.db.get_value("Item Group", {"is_group": 0}, "name")
		cls.bulb = make_item(f"{PREFIX}-BULB", "SRIT LED bulb", stock=240, price=65, group=group)
		cls.fan = make_item(f"{PREFIX}-FAN", "SRIT Ceiling fan", stock=6, price=1690, group=group)
		cls.mcb = make_item(f"{PREFIX}-MCB", "SRIT MCB", stock=14, price=145, group=group, reorder=50)
		cls.board = make_item(f"{PREFIX}-BOARD", "SRIT Extension board", stock=540, price=288, group=group)
		cls.plug = make_item(f"{PREFIX}-PLUG", "SRIT Smart plug", price=890, group=group)
		sold(cls.bulb, 410)
		sold(cls.mcb, 520)
		sold(cls.board, 6, days_ago=60)
		incoming(cls.plug, 100, 10)

	def _codes(self, response):
		return [r["item_code"] for r in response["data"]]

	def test_all_items_search_and_price_sort(self):
		rows = get_all_items(search="SRIT", sort="price_low", price_list=PRICE_LIST, page_size="50")
		self.assertEqual(self._codes(rows)[:3], [self.bulb, self.mcb, self.board])
		bulb = rows["data"][0]
		self.assertEqual((bulb["price"], bulb["stock"]), (65.0, 240.0))

	def test_top_selling_by_qty(self):
		rows = get_top_selling(search="SRIT", period="30", page_size="50")
		self.assertEqual(self._codes(rows)[:2], [self.mcb, self.bulb])
		self.assertEqual(rows["data"][0]["sold_qty"], 520.0)

	def test_low_stock_uses_reorder_level_or_threshold(self):
		codes = self._codes(get_low_stock(search="SRIT", page_size="50"))
		self.assertIn(self.fan, codes)  # 6 < 20
		self.assertIn(self.mcb, codes)  # 14 <= reorder level 50
		self.assertIn(self.plug, codes)  # out of stock
		self.assertNotIn(self.bulb, codes)
		self.assertNotIn(
			self.plug, self._codes(get_low_stock(search="SRIT", include_out="0", page_size="50"))
		)

	def test_overstock(self):
		codes = self._codes(get_overstock(search="SRIT", page_size="50"))
		self.assertIn(self.board, codes)  # 540 in stock, 6 sold in 90 days
		self.assertNotIn(self.mcb, codes)

	def test_coming_soon(self):
		rows = get_coming_soon(search="SRIT", page_size="50")
		self.assertEqual(self._codes(rows), [self.plug])
		self.assertEqual(rows["data"][0]["incoming_qty"], 100.0)
		self.assertEqual(rows["data"][0]["arriving_on"], str(add_days(TODAY, 10)))

	def test_details(self):
		details = get_item_details(item_code=self.mcb, price_list=PRICE_LIST)
		self.assertEqual(details["price"]["rate"], 145.0)
		self.assertEqual(details["stock"]["total"], 14.0)
		self.assertEqual(details["sales"]["sold_this_month"] >= 0, True)
		with self.assertRaises(frappe.DoesNotExistError):
			get_item_details(item_code="NO-SUCH-ITEM")

	def test_validation(self):
		with self.assertRaises(frappe.ValidationError):
			get_all_items(sort="random")
		with self.assertRaises(frappe.ValidationError):
			get_overstock(cover_days="5")
