"""Items > Top: most sold items, company-wide, by quantity on submitted Sales Orders.

    GET /api/method/sales_rep.api.items.top_selling.get_top_selling
        page, page_size     1-based; 1-50, default 20
        period              month (default: this month so far) | 30 | 90 (last N days)
        sort                qty (default, stock-UOM quantity) | amount (net sales value)
        item_group, search, in_stock, price_list   as in all_items

Response: {data[], pagination, price_list, period: {from, to}}
Extra row fields: sold_qty (stock UOM), sold_amount (net, company currency), orders.
"""

from datetime import timedelta

import frappe
from frappe.query_builder import Order
from frappe.query_builder.functions import Coalesce, Count, Sum

from sales_rep.api.items.common import (
	apply,
	choice,
	enrich,
	flag,
	group_filter,
	item_table,
	list_response,
	ordered,
	page_of,
	resolve_item_group,
	resolve_price_list,
	search_filter,
	sellable,
	stock_totals,
)
from sales_rep.utils.dates import month_start
from sales_rep.utils.pagination import parse_page_request
from sales_rep.utils.rep import require_sales_rep
from sales_rep.utils.text import clean_search

PERIODS = ("month", "30", "90")
SORTS = ("qty", "amount")


def sold_in(start, end):
	"""Subquery: item_code, qty (stock UOM), amount (net), orders, for submitted orders in the period."""
	line = frappe.qb.DocType("Sales Order Item")
	order = frappe.qb.DocType("Sales Order")
	return (
		frappe.qb.from_(line)
		.join(order)
		.on(order.name == line.parent)
		.select(
			line.item_code,
			Sum(line.stock_qty).as_("qty"),
			Sum(line.base_net_amount).as_("amount"),
			Count(order.name).distinct().as_("orders"),
		)
		.where(
			(line.parenttype == "Sales Order")
			& (order.docstatus == 1)
			& (order.transaction_date >= start)
			& (order.transaction_date <= end)
		)
		.groupby(line.item_code)
	)


@frappe.whitelist(methods=["GET"])
def get_top_selling(
	page=None,
	page_size=None,
	period=None,
	sort=None,
	item_group=None,
	search=None,
	in_stock=None,
	price_list=None,
	customer=None,
) -> dict:
	require_sales_rep()
	try:
		request = parse_page_request(page, page_size)
	except ValueError as error:
		frappe.throw(str(error), frappe.ValidationError)
	period = choice(period, PERIODS, "period")
	sort = choice(sort, SORTS, "sort")
	only_stock = flag(in_stock, "in_stock")
	group = resolve_item_group(item_group)
	price_list = resolve_price_list(price_list, customer)
	today = frappe.utils.getdate()
	start = month_start(today) if period == "month" else today - timedelta(days=int(period) - 1)

	item = item_table()
	sold = sold_in(start, today)
	query = frappe.qb.from_(item).join(sold).on(sold.item_code == item.name)
	stock = stock_totals()
	if only_stock:
		query = query.left_join(stock).on(stock.item_code == item.name)
	query = apply(
		query,
		sellable(item, today),
		group_filter(item, group),
		search_filter(item, clean_search(search)),
		(Coalesce(stock.qty, 0) > 0) if only_stock else None,
	)
	main = sold.qty if sort == "qty" else sold.amount
	codes, total = page_of(query, item, request, [(main, Order.desc)])

	extra = {}
	if codes:
		for code, qty, amount, orders in (
			frappe.qb.from_(sold)
			.select(sold.item_code, sold.qty, sold.amount, sold.orders)
			.where(sold.item_code.isin(codes))
			.run()
		):
			extra[code] = {
				"sold_qty": round(float(qty or 0), 3),
				"sold_amount": round(float(amount or 0), 2),
				"orders": int(orders or 0),
			}
	rows = ordered(enrich(codes, price_list, today, customer), codes, extra)
	return list_response(rows, request, total, price_list, period={"from": str(start), "to": str(today)})
