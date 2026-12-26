"""Order preview: place the cart as a Sales Order (for review) or keep it as a Quotation.

    POST /api/method/sales_rep.api.cart.checkout.place_order
        customer       (required)
        place_as       order (default) | quote
        delivery_date  YYYY-MM-DD, orders only; default tomorrow; not in the past
        note           optional note for the office / warehouse (max 500 characters)

order  The cart Quotation is submitted and a draft Sales Order (docstatus 0, the review state) is
       made from it with ERPNext's own Quotation -> Sales Order mapping, so the order says which
       quote it came from and the quote is marked Ordered once the order is submitted. Rates the
       rep typed carry over. If the order has no Sales Team, the rep's Sales Person gets 100%.
quote  The cart becomes a normal draft Quotation (it shows in the Quotes tab).

Response: {doctype, name, quotation, amount}: open it with transaction_details.get_transaction.
Everything happens in one database transaction: if the order cannot be made, the quote is not
submitted either. Stock and credit limit only warn (see the cart); they never block.
"""

import frappe
from frappe import _
from frappe.utils import add_days, getdate

from sales_rep.api.cart.common import MAX_NOTE, load_cart, save
from sales_rep.api.items.common import choice
from sales_rep.api.transactions.common import amount_of
from sales_rep.utils.customer import get_customer_or_404
from sales_rep.utils.dates import parse_iso_date
from sales_rep.utils.rep import require_sales_rep


@frappe.whitelist(methods=["POST"])
def place_order(customer=None, place_as=None, delivery_date=None, note=None) -> dict:
	context = require_sales_rep()
	row = get_customer_or_404(customer)
	place_as = choice(place_as, ("order", "quote"), "place_as")
	try:
		delivery = parse_iso_date(delivery_date, "delivery_date") or add_days(getdate(), 1)
	except ValueError as error:
		frappe.throw(_(str(error)), frappe.ValidationError)
	if place_as == "order" and getdate(delivery) < getdate():
		frappe.throw(_("delivery_date cannot be in the past"), frappe.ValidationError)

	doc = load_cart(row.name, context.user)
	if not doc or not doc.get("items"):
		frappe.throw(_("The cart is empty"), frappe.ValidationError)

	doc.sales_rep_is_cart = 0
	doc.sales_rep_order_note = (note or "").strip()[:MAX_NOTE] or None

	if place_as == "quote":
		save(doc)
		return {"doctype": "Quotation", "name": doc.name, "quotation": doc.name, "amount": amount_of(doc)}

	doc.flags.ignore_permissions = True
	doc.submit()

	from erpnext.selling.doctype.quotation.quotation import _make_sales_order

	order = _make_sales_order(doc.name, ignore_permissions=True)
	order.delivery_date = delivery
	for item in order.items:
		item.delivery_date = delivery
	order.sales_rep_order_note = doc.sales_rep_order_note
	if context.sales_person and not order.get("sales_team"):
		order.append("sales_team", {"sales_person": context.sales_person, "allocated_percentage": 100})
	order.flags.ignore_permissions = True
	order.insert()
	return {"doctype": "Sales Order", "name": order.name, "quotation": doc.name, "amount": amount_of(order)}
