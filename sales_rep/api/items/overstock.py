"""Items > Overstock: items with more stock than recent sales will use up soon ("offer these first").

    GET /api/method/sales_rep.api.items.overstock.get_overstock
        page, page_size     1-based; 1-50, default 20
        cover_days          an item is overstocked when its stock would last at least this many days
                            at the last 90 days' selling rate (default 90, 30-365). Items with stock and
                            no sales in 90 days always count.
        sort                stock (default, quantity) | cover (days of cover, no-sales items first)
        item_group, search, with_offer, price_list   as in all_items

Response: {data[], pagination, price_list, cover_days}
Extra row fields: sold_90_days (stock UOM), days_of_cover (null when nothing sold in 90 days).
"""

from datetime import timedelta

import frappe
from frappe.query_builder import Order
from frappe.query_builder.functions import Coalesce, Sum

from sales_rep.api.items.common import (
	apply,
	choice,
	enrich,
	flag,
	group_filter,
	item_table,
	list_response,
	offer_item_filter,
	ordered,
	page_of,
	resolve_item_group,
	resolve_price_list,
	search_filter,
	sellable,
	stock_totals,
	whole_number,
)
from sales_rep.utils.pagination import parse_page_request
from sales_rep.utils.rep import require_sales_rep
from sales_rep.utils.text import clean_search

WINDOW_DAYS = 90
SORTS = ("stock", "cover")


def sold_last_days(today, days: int = WINDOW_DAYS):
	"""Subquery: item_code, qty sold (stock UOM) on submitted orders in the last `days` days."""
	line = frappe.qb.DocType("Sales Order Item")
	order = frappe.qb.DocType("Sales Order")
	return (
		frappe.qb.from_(line)
		.join(order)
		.on(order.name == line.parent)
		.select(line.item_code, Sum(line.stock_qty).as_("qty"))
		.where(
			(line.parenttype == "Sales Order")
			& (order.docstatus == 1)
			& (order.transaction_date > today - timedelta(days=days))
			& (order.transaction_date <= today)
		)
		.groupby(line.item_code)
	)


@frappe.whitelist(methods=["GET"])
def get_overstock(
	page=None,
	page_size=None,
	cover_days=None,
	sort=None,
	item_group=None,
	search=None,
	with_offer=None,
	price_list=None,
	customer=None,
) -> dict:
	require_sales_rep()
	try:
		request = parse_page_request(page, page_size)
	except ValueError as error:
		frappe.throw(str(error), frappe.ValidationError)
	cover = whole_number(cover_days, "cover_days", 90, 30, 365)
	sort = choice(sort, SORTS, "sort")
	only_offer = flag(with_offer, "with_offer")
	group = resolve_item_group(item_group)
	price_list = resolve_price_list(price_list, customer)
	today = frappe.utils.getdate()

	item = item_table()
	stock = stock_totals()
	sold = sold_last_days(today)
	qty = Coalesce(stock.qty, 0)
	sold_qty = Coalesce(sold.qty, 0)
	# stock / (sold per day) >= cover  <=>  stock * WINDOW >= cover * sold   (no division by zero)
	overstocked = (qty > 0) & ((sold_qty <= 0) | (qty * WINDOW_DAYS >= sold_qty * cover))
	query = (
		frappe.qb.from_(item)
		.join(stock)
		.on(stock.item_code == item.name)
		.left_join(sold)
		.on(sold.item_code == item.name)
	)
	query = apply(
		query,
		sellable(item, today),
		overstocked,
		group_filter(item, group),
		search_filter(item, clean_search(search)),
		offer_item_filter(item, today) if only_offer else None,
	)
	order = (
		[(qty, Order.desc)]
		if sort == "stock"
		else [(sold_qty > 0, Order.asc), (qty * WINDOW_DAYS / (sold_qty + 0.000001), Order.desc)]
	)
	codes, total = page_of(query, item, request, order)

	extra = {}
	if codes:
		for code, sold_90 in (
			frappe.qb.from_(sold).select(sold.item_code, sold.qty).where(sold.item_code.isin(codes)).run()
		):
			extra[code] = {"sold_90_days": round(float(sold_90 or 0), 3)}
	rows = ordered(enrich(codes, price_list, today, customer), codes)
	for row in rows:
		sold_90 = (extra.get(row["item_code"]) or {}).get("sold_90_days", 0.0)
		row["sold_90_days"] = sold_90
		row["days_of_cover"] = round(row["stock"] * WINDOW_DAYS / sold_90) if sold_90 > 0 else None
	return list_response(rows, request, total, price_list, cover_days=cover)
