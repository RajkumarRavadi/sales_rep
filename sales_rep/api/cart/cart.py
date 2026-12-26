"""Cart screen: read the cart, change its lines, empty it.

    GET  /api/method/sales_rep.api.cart.cart.get_cart?customer=
    POST /api/method/sales_rep.api.cart.cart.update_cart     customer, changes (JSON list)
    POST /api/method/sales_rep.api.cart.cart.clear_cart      customer

changes: [{item_code, uom, qty?, rate?, note?}, ...]
    Each change sets one line's final state, keyed by item_code + uom:
    qty   the quantity in that unit; 0 removes the line; a new item_code + uom adds a line
    rate  a price the rep typed for the line; null goes back to the list price and pricing rules
    note  a note for the line (kept in ERPNext's per-line additional notes)
    Send the latest state of every line that changed since the last call; the app batches taps.

All three return the cart:
    cart (Quotation name, or null when empty), customer_id, currency, price_list, count, note,
    updated_on, warnings[{kind: stock|credit, item_code, text}],
    lines[]  line, item_code, item_name, image, uom, qty, conversion_factor, stock_uom,
             price_list_rate, rate, amount, discount_percentage, rep_rate, note, is_free_item,
             offer (pricing rule titles), stock (in stock now, stock UOM), short_by
    totals   total_qty, total, discount, net_total, taxes[], total_taxes, rounding, grand_total,
             amount (what the customer pays), in_words
get_cart also returns `customer`: id, name, image, mobile, address, credit_limit, outstanding,
credit_left, over_credit_by (warnings then include going over the credit limit).

One Quotation save per call, whatever the number of changes. Stock and credit only warn.
"""

import frappe

from sales_rep.api.cart.common import apply_changes, cart_payload, load_cart, new_cart, parse_changes, save
from sales_rep.utils.customer import get_customer_or_404
from sales_rep.utils.rep import require_sales_rep


@frappe.whitelist(methods=["GET"])
def get_cart(customer=None) -> dict:
	context = require_sales_rep()
	row = get_customer_or_404(customer)
	return cart_payload(load_cart(row.name, context.user), row.name, context, with_customer=True)


@frappe.whitelist(methods=["POST"])
def update_cart(customer=None, changes=None) -> dict:
	context = require_sales_rep()
	row = get_customer_or_404(customer)
	parsed = parse_changes(changes)
	doc = load_cart(row.name, context.user) or new_cart(row.name)
	apply_changes(doc, parsed)
	if not doc.get("items"):
		if not doc.is_new():
			frappe.delete_doc("Quotation", doc.name, ignore_permissions=True, force=True)
		return cart_payload(None, row.name, context)
	save(doc)
	return cart_payload(doc, row.name, context)


@frappe.whitelist(methods=["POST"])
def clear_cart(customer=None) -> dict:
	context = require_sales_rep()
	row = get_customer_or_404(customer)
	doc = load_cart(row.name, context.user)
	if doc:
		frappe.delete_doc("Quotation", doc.name, ignore_permissions=True, force=True)
	return cart_payload(None, row.name, context)
