"""Items > All (also the per-category list and search / barcode scan).

    GET /api/method/sales_rep.api.items.all_items.get_all_items
        page, page_size     1-based; 1-50, default 20
        search              name or code contains, or an exact barcode
        item_group          only this group and its sub-groups
        sort                name (default) | price_low | price_high | stock | newest
        in_stock            1 = only items with stock
        with_offer          1 = only items with an active offer
        customer            optional: prices from this customer's price list and offers
        price_list          default: Selling Settings > Default Price List

Response: {data[], pagination, price_list}. Rows are the shared minimal row (see common.py).
"""

import frappe
from frappe.query_builder import Order
from frappe.query_builder.functions import Coalesce

from sales_rep.api.items.common import (
	apply,
	choice,
	enrich,
	flag,
	group_filter,
	item_table,
	list_price,
	list_response,
	offer_item_filter,
	ordered,
	page_of,
	resolve_item_group,
	resolve_price_list,
	search_filter,
	sellable,
	stock_totals,
)
from sales_rep.utils.pagination import parse_page_request
from sales_rep.utils.rep import require_sales_rep
from sales_rep.utils.text import clean_search

SORTS = ("name", "price_low", "price_high", "stock", "newest")


@frappe.whitelist(methods=["GET"])
def get_all_items(
	page=None,
	page_size=None,
	search=None,
	item_group=None,
	sort=None,
	in_stock=None,
	with_offer=None,
	price_list=None,
	customer=None,
) -> dict:
	require_sales_rep()
	try:
		request = parse_page_request(page, page_size)
	except ValueError as error:
		frappe.throw(str(error), frappe.ValidationError)
	sort = choice(sort, SORTS, "sort")
	only_stock, only_offer = flag(in_stock, "in_stock"), flag(with_offer, "with_offer")
	group = resolve_item_group(item_group)
	price_list = resolve_price_list(price_list, customer)
	today = frappe.utils.getdate()

	item = item_table()
	query = frappe.qb.from_(item)
	stock = stock_totals()
	needs_stock = only_stock or sort == "stock"
	if needs_stock:
		query = query.left_join(stock).on(stock.item_code == item.name)
	price = list_price(price_list) if sort in ("price_low", "price_high") else None
	if price is not None:
		query = query.left_join(price).on(price.item_code == item.name)

	query = apply(
		query,
		sellable(item, today),
		group_filter(item, group),
		search_filter(item, clean_search(search)),
		(Coalesce(stock.qty, 0) > 0) if only_stock else None,
		offer_item_filter(item, today) if only_offer else None,
	)
	order = {
		"name": [(item.item_name, Order.asc)],
		"newest": [(item.creation, Order.desc)],
		"stock": [(Coalesce(stock.qty, 0), Order.desc)] if needs_stock else [],
		# Items without a price go last either way.
		"price_low": [(price.rate.isnull(), Order.asc), (price.rate, Order.asc)] if price is not None else [],
		"price_high": [(price.rate.isnull(), Order.asc), (price.rate, Order.desc)]
		if price is not None
		else [],
	}[sort]
	codes, total = page_of(query, item, request, order)
	rows = ordered(enrich(codes, price_list, today, customer), codes)
	return list_response(rows, request, total, price_list)
