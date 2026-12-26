"""Items > Low: stock items running out ("check before you promise").

    GET /api/method/sales_rep.api.items.low_stock.get_low_stock
        page, page_size     1-based; 1-50, default 20
        low_qty             used for items with no re-order level (default 20, 1-100000)
        include_out         1 (default) = include items with no stock; 0 = only items with some left
        sort                stock (default, least first) | name
        item_group, search, price_list   as in all_items

An item is low when it is a stock item and its stock (all warehouses) is at or below its re-order
level (Item > Auto re-order, summed over warehouses), or below `low_qty` when it has none.

Response: {data[], pagination, price_list, low_qty}
Extra row fields: reorder_level (null when not set), out_of_stock, incoming_qty (on open purchase orders).
"""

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

SORTS = ("stock", "name")


def reorder_levels():
	"""Subquery: item_code, level (re-order levels summed over warehouses)."""
	reorder = frappe.qb.DocType("Item Reorder")
	return (
		frappe.qb.from_(reorder)
		.select(reorder.parent.as_("item_code"), Sum(reorder.warehouse_reorder_level).as_("level"))
		.where(reorder.parenttype == "Item")
		.groupby(reorder.parent)
	)


@frappe.whitelist(methods=["GET"])
def get_low_stock(
	page=None,
	page_size=None,
	low_qty=None,
	include_out=None,
	sort=None,
	item_group=None,
	search=None,
	price_list=None,
	customer=None,
) -> dict:
	require_sales_rep()
	try:
		request = parse_page_request(page, page_size)
	except ValueError as error:
		frappe.throw(str(error), frappe.ValidationError)
	threshold = whole_number(low_qty, "low_qty", 20, 1, 100000)
	with_out = True if include_out in (None, "") else flag(include_out, "include_out")
	sort = choice(sort, SORTS, "sort")
	group = resolve_item_group(item_group)
	price_list = resolve_price_list(price_list, customer)
	today = frappe.utils.getdate()

	item = item_table()
	stock = stock_totals()
	levels = reorder_levels()
	qty = Coalesce(stock.qty, 0)
	level = Coalesce(levels.level, 0)
	low = ((level > 0) & (qty <= level)) | ((level <= 0) & (qty < threshold))
	query = (
		frappe.qb.from_(item)
		.left_join(stock)
		.on(stock.item_code == item.name)
		.left_join(levels)
		.on(levels.item_code == item.name)
	)
	query = apply(
		query,
		sellable(item, today),
		item.is_stock_item == 1,
		low,
		None if with_out else qty > 0,
		group_filter(item, group),
		search_filter(item, clean_search(search)),
	)
	order = (
		[(qty, Order.asc), (item.item_name, Order.asc)] if sort == "stock" else [(item.item_name, Order.asc)]
	)
	codes, total = page_of(query, item, request, order)

	level_by = dict(
		frappe.qb.from_(levels)
		.select(levels.item_code, levels.level)
		.where(levels.item_code.isin(codes or [""]))
		.run()
	)
	bin_ = frappe.qb.DocType("Bin")
	incoming = dict(
		frappe.qb.from_(bin_)
		.select(bin_.item_code, Sum(bin_.ordered_qty))
		.where(bin_.item_code.isin(codes or [""]))
		.groupby(bin_.item_code)
		.run()
	)
	rows = ordered(enrich(codes, price_list, today, customer), codes)
	for row in rows:
		reorder = float(level_by.get(row["item_code"]) or 0)
		row["reorder_level"] = reorder or None
		row["out_of_stock"] = row["stock"] <= 0
		row["incoming_qty"] = round(float(incoming.get(row["item_code"]) or 0), 3)
	return list_response(rows, request, total, price_list, low_qty=threshold)
