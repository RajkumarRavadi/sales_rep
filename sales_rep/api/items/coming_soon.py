"""Items > Soon: items on their way, from submitted Purchase Orders not yet fully received.

    GET /api/method/sales_rep.api.items.coming_soon.get_coming_soon
        page, page_size     1-based; 1-50, default 20
        sort                arrival (default, soonest first) | name
        item_group, search, price_list   as in all_items

Counts Purchase Order lines that are submitted, not Closed / On Hold / Completed, and still have
quantity to receive. Late lines (expected date passed) are included and marked.

Response: {data[], pagination, price_list}
Extra row fields: arriving_on (earliest expected date of the pending lines), incoming_qty
(pending quantity in stock UOM), late (expected date already passed).
"""

import frappe
from frappe.query_builder import Order
from frappe.query_builder.functions import Min, Sum

from sales_rep.api.items.common import (
	apply,
	choice,
	enrich,
	group_filter,
	item_table,
	list_response,
	ordered,
	page_of,
	resolve_item_group,
	resolve_price_list,
	search_filter,
	sellable,
)
from sales_rep.utils.pagination import parse_page_request
from sales_rep.utils.rep import require_sales_rep
from sales_rep.utils.text import clean_search

SORTS = ("arrival", "name")
CLOSED_STATUSES = ("Closed", "On Hold", "Completed", "Cancelled")


def pending_receipts():
	"""Subquery: item_code, arriving_on, incoming_qty (stock UOM) from open purchase order lines."""
	line = frappe.qb.DocType("Purchase Order Item")
	order = frappe.qb.DocType("Purchase Order")
	pending = (line.qty - line.received_qty) * line.conversion_factor
	return (
		frappe.qb.from_(line)
		.join(order)
		.on(order.name == line.parent)
		.select(line.item_code, Min(line.schedule_date).as_("arriving_on"), Sum(pending).as_("incoming_qty"))
		.where(
			(line.parenttype == "Purchase Order")
			& (order.docstatus == 1)
			& order.status.notin(CLOSED_STATUSES)
			& (line.received_qty < line.qty)
		)
		.groupby(line.item_code)
	)


@frappe.whitelist(methods=["GET"])
def get_coming_soon(
	page=None, page_size=None, sort=None, item_group=None, search=None, price_list=None, customer=None
) -> dict:
	require_sales_rep()
	try:
		request = parse_page_request(page, page_size)
	except ValueError as error:
		frappe.throw(str(error), frappe.ValidationError)
	sort = choice(sort, SORTS, "sort")
	group = resolve_item_group(item_group)
	price_list = resolve_price_list(price_list, customer)
	today = frappe.utils.getdate()

	item = item_table()
	pending = pending_receipts()
	query = frappe.qb.from_(item).join(pending).on(pending.item_code == item.name)
	query = apply(
		query, sellable(item, today), group_filter(item, group), search_filter(item, clean_search(search))
	)
	order = [(pending.arriving_on, Order.asc)] if sort == "arrival" else [(item.item_name, Order.asc)]
	codes, total = page_of(query, item, request, order)

	extra = {}
	if codes:
		for code, arriving, incoming in (
			frappe.qb.from_(pending)
			.select(pending.item_code, pending.arriving_on, pending.incoming_qty)
			.where(pending.item_code.isin(codes))
			.run()
		):
			day = frappe.utils.getdate(arriving) if arriving else None
			extra[code] = {
				"arriving_on": str(day) if day else None,
				"incoming_qty": round(float(incoming or 0), 3),
				"late": bool(day and day < today),
			}
	rows = ordered(enrich(codes, price_list, today, customer), codes, extra)
	return list_response(rows, request, total, price_list)
