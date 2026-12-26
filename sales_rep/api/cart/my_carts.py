"""Open carts of the signed-in rep, across customers ("You have a cart at Sai Durga").

    GET /api/method/sales_rep.api.cart.my_carts.get_my_carts

Response: {data[]}: cart, customer, customer_name, count (lines), amount, currency, updated_on.
Newest first, at most 50. One query.
"""

import frappe
from frappe.query_builder import Order
from frappe.query_builder.functions import Count

from sales_rep.api.transactions.common import amount_of
from sales_rep.utils.rep import require_sales_rep

LIMIT = 50


@frappe.whitelist(methods=["GET"])
def get_my_carts() -> dict:
	context = require_sales_rep()
	q = frappe.qb.DocType("Quotation")
	line = frappe.qb.DocType("Quotation Item")
	rows = (
		frappe.qb.from_(q)
		.left_join(line)
		.on((line.parent == q.name) & (line.parenttype == "Quotation") & (line.is_free_item == 0))
		.select(
			q.name,
			q.party_name.as_("customer"),
			q.customer_name,
			q.grand_total,
			q.rounded_total,
			q.currency,
			q.modified,
			Count(line.name).as_("count"),
		)
		.where((q.owner == context.user) & (q.docstatus == 0) & (q.sales_rep_is_cart == 1))
		.groupby(q.name)
		.orderby(q.modified, order=Order.desc)
		.limit(LIMIT)
		.run(as_dict=True)
	)
	return {
		"data": [
			{
				"cart": r.name,
				"customer": r.customer,
				"customer_name": r.customer_name or r.customer,
				"count": int(r["count"] or 0),
				"amount": amount_of(r),
				"currency": r.currency,
				"updated_on": str(r.modified),
			}
			for r in rows
		]
	}
