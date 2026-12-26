"""Integration tests for the cart and checkout (need a site with ERPNext, an item with a selling price
and a customer). They roll back at the end like every IntegrationTestCase.

bench --site <site> run-tests --module sales_rep.tests.test_cart_api
"""

import json

import frappe
from frappe.tests import IntegrationTestCase

from sales_rep.api.cart.cart import clear_cart, get_cart, update_cart
from sales_rep.api.cart.checkout import place_order
from sales_rep.api.cart.my_carts import get_my_carts


def _sample():
	customer = frappe.db.get_value("Customer", {"disabled": 0}, "name")
	price = frappe.db.get_value(
		"Item Price", {"selling": 1, "price_list_rate": [">", 0]}, ["item_code", "uom"], as_dict=True
	)
	return customer, price


class TestCartApi(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.customer, self.price = _sample()
		if not (self.customer and self.price):
			self.skipTest("needs a customer and an item with a selling price")
		clear_cart(customer=self.customer)

	def change(self, **kw):
		return update_cart(
			customer=self.customer, changes=json.dumps([{"item_code": self.price.item_code, **kw}])
		)

	def test_add_change_rate_note_remove(self):
		cart = self.change(qty=2)
		self.assertTrue(cart["cart"])
		self.assertEqual(cart["count"], 1)
		line = cart["lines"][0]
		self.assertEqual(line["qty"], 2)
		self.assertGreater(line["rate"], 0)
		# The cart is hidden from quotes and listed in my carts.
		self.assertEqual(frappe.db.get_value("Quotation", cart["cart"], "sales_rep_is_cart"), 1)
		self.assertIn(cart["cart"], [c["cart"] for c in get_my_carts()["data"]])

		cart = self.change(uom=line["uom"], qty=5, rate=1.5, note="handle with care")
		line = cart["lines"][0]
		self.assertEqual(
			(line["qty"], line["rate"], line["rep_rate"], line["note"]), (5, 1.5, 1.5, "handle with care")
		)

		cart = self.change(uom=line["uom"], rate=None)
		self.assertIsNone(cart["lines"][0]["rep_rate"])

		cart = self.change(uom=line["uom"], qty=0)
		self.assertIsNone(cart["cart"])
		self.assertEqual(cart["lines"], [])

	def test_place_order_makes_draft_sales_order_from_quote(self):
		self.change(qty=1)
		result = place_order(customer=self.customer, place_as="order", note="Deliver before noon")
		self.assertEqual(result["doctype"], "Sales Order")
		order = frappe.get_doc("Sales Order", result["name"])
		self.assertEqual(order.docstatus, 0)
		self.assertEqual(order.items[0].prevdoc_docname, result["quotation"])
		self.assertEqual(frappe.db.get_value("Quotation", result["quotation"], "docstatus"), 1)
		self.assertIsNone(get_cart(customer=self.customer)["cart"])

	def test_place_as_quote(self):
		self.change(qty=1)
		result = place_order(customer=self.customer, place_as="quote")
		doc = frappe.get_doc("Quotation", result["name"])
		self.assertEqual((doc.docstatus, doc.sales_rep_is_cart), (0, 0))

	def test_bad_input(self):
		for changes in ("[]", "nope", json.dumps([{"qty": 1}])):
			with self.assertRaises(frappe.ValidationError):
				update_cart(customer=self.customer, changes=changes)
		with self.assertRaises(frappe.ValidationError):
			place_order(customer=self.customer)  # empty cart
