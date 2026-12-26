"""Shared by every item list and the item detail endpoint. Everything about items lives in this folder.

A list endpoint picks *which* items and in what order (one paginated SQL query), then calls
`enrich()` for that page only: prices, stock, pack size and offers come in a few batched queries,
never one per row.

Sellable item: enabled, a sales item, not a variant template, not past its end of life.
Stock:         sum of Bin.actual_qty over all warehouses, in the stock UOM.
Price:         the item's Item Price in the chosen selling price list (default: Selling Settings),
               preferring the stock-UOM price; `price_uom` says which UOM it is for.
Pack:          the item's Sales UOM when it differs from the stock UOM, with its conversion factor
               ("Box of 10").
Offer:         an active selling Pricing Rule for the item, its item group (or a parent group) or its
               brand. Customer-specific rules are left out of lists.
"""

from datetime import date

import frappe
from frappe import _
from frappe.query_builder import Order
from frappe.query_builder.functions import Coalesce, Count, Min, Sum
from pypika import Criterion

from sales_rep.utils.text import like_pattern, parse_flag

# ---------------------------------------------------------------- inputs


def resolve_price_list(price_list=None, customer=None) -> str | None:
	"""The price list prices come from: the one asked for, else the customer's (or their customer
	group's) default, else Selling Settings > Default Price List."""
	name = (price_list or "").strip() or customer_price_list(customer)
	name = name or frappe.db.get_single_value("Selling Settings", "selling_price_list")
	if name and not frappe.db.exists("Price List", name):
		frappe.throw(_("Price List {0} does not exist").format(name), frappe.ValidationError)
	return name or None


def customer_price_list(customer=None) -> str | None:
	"""The customer's default selling price list, or their customer group's. 404 for an unknown customer."""
	customer = (customer or "").strip()
	if not customer:
		return None
	row = frappe.db.get_value("Customer", customer, ["default_price_list", "customer_group"], as_dict=True)
	if not row:
		frappe.throw(_("Customer {0} not found").format(customer), frappe.DoesNotExistError)
	if row.default_price_list:
		return row.default_price_list
	return (
		frappe.db.get_value("Customer Group", row.customer_group, "default_price_list")
		if row.customer_group
		else None
	)


def resolve_item_group(item_group=None) -> tuple[str, int, int] | None:
	"""(name, lft, rgt) of the group, so sub-groups are included; None for all groups."""
	name = (item_group or "").strip()
	if not name:
		return None
	row = frappe.db.get_value("Item Group", name, ["name", "lft", "rgt"])
	if not row:
		frappe.throw(_("Item Group {0} does not exist").format(name), frappe.ValidationError)
	return row


def choice(value, allowed: tuple[str, ...], name: str) -> str:
	text = (value or allowed[0]).strip().lower()
	if text not in allowed:
		frappe.throw(_("{0} must be one of: {1}").format(name, ", ".join(allowed)), frappe.ValidationError)
	return text


def flag(value, name: str) -> bool:
	try:
		return parse_flag(value, name)
	except ValueError as error:
		frappe.throw(_(str(error)), frappe.ValidationError)


def whole_number(value, name: str, default: int, low: int, high: int) -> int:
	if value in (None, ""):
		return default
	try:
		number = int(str(value).strip())
	except ValueError:
		number = low - 1
	if not low <= number <= high:
		frappe.throw(
			_("{0} must be a whole number from {1} to {2}").format(name, low, high), frappe.ValidationError
		)
	return number


# ---------------------------------------------------------------- item query pieces


def item_table():
	return frappe.qb.DocType("Item")


def sellable(item, today: date):
	return (
		(item.disabled == 0)
		& (item.is_sales_item == 1)
		& (item.has_variants == 0)
		& (item.end_of_life.isnull() | (item.end_of_life > today))
	)


def group_filter(item, group: tuple[str, int, int] | None):
	"""Items in the group or any of its sub-groups."""
	if not group:
		return None
	_name, lft, rgt = group
	item_group = frappe.qb.DocType("Item Group")
	inside = (
		frappe.qb.from_(item_group)
		.select(item_group.name)
		.where((item_group.lft >= lft) & (item_group.rgt <= rgt))
	)
	return item.item_group.isin(inside)


def search_filter(item, search: str | None):
	"""Name, code, description start or barcode: what a rep types or scans."""
	if not search:
		return None
	pattern = like_pattern(search)
	barcode = frappe.qb.DocType("Item Barcode")
	scanned = frappe.qb.from_(barcode).select(barcode.parent).where(barcode.barcode == search)
	return item.item_name.like(pattern) | item.name.like(pattern) | item.name.isin(scanned)


def stock_totals():
	"""Subquery: item_code, qty (actual stock over all warehouses)."""
	bin_ = frappe.qb.DocType("Bin")
	return (
		frappe.qb.from_(bin_).select(bin_.item_code, Sum(bin_.actual_qty).as_("qty")).groupby(bin_.item_code)
	)


def list_price(price_list: str | None):
	"""Subquery: item_code, rate (stock-UOM or UOM-less price in the price list), for sorting by price."""
	price = frappe.qb.DocType("Item Price")
	item = frappe.qb.DocType("Item").as_("price_item")
	return (
		frappe.qb.from_(price)
		.join(item)
		.on(item.name == price.item_code)
		.select(price.item_code, Min(price.price_list_rate).as_("rate"))
		.where(
			(price.price_list == (price_list or ""))
			& (price.uom.isnull() | (price.uom == "") | (price.uom == item.stock_uom))
		)
		.groupby(price.item_code)
	)


def apply(query, *conditions):
	real = [c for c in conditions if c is not None]
	return query.where(Criterion.all(real)) if real else query


def page_of(query, item, page, order_terms: list[tuple]) -> tuple[list[str], int]:
	"""Count, then one page of item codes in order. `order_terms` = [(term, Order), ...]."""
	total = query.select(Count(item.name)).run()[0][0] or 0
	if not total or page.offset >= total:
		return [], int(total)
	for term, direction in order_terms:
		query = query.orderby(term, order=direction)
	codes = [
		r[0]
		for r in query.select(item.name)
		.orderby(item.name, order=Order.asc)
		.limit(page.page_size)
		.offset(page.offset)
		.run()
	]
	return codes, int(total)


# ---------------------------------------------------------------- page enrichment


def enrich(
	codes: list[str], price_list: str | None, today: date, customer: str | None = None
) -> dict[str, dict]:
	"""Minimal list row for each item code, keyed by code. Six queries whatever the page size.

	`units` lists every UOM the item can be sold in with its price in the price list, so the app
	can let the rep pick a unit and type a quantity in it.
	"""
	if not codes:
		return {}
	items = frappe.db.get_all(
		"Item",
		filters={"name": ["in", codes]},
		fields=["name", "item_name", "item_group", "brand", "image", "stock_uom", "sales_uom"],
	)
	stock = stock_by_item(codes)
	prices = prices_by_item(codes, price_list)
	packs = pack_sizes(items)
	offers = offers_for(items, today, customer)
	conversions = conversions_by_item(codes)

	rows = {}
	for it in items:
		price = pick_price(prices.get(it.name, []), it.stock_uom)
		offer = offers.get(it.name)
		rows[it.name] = {
			"item_code": it.name,
			"item_name": it.item_name,
			"item_group": it.item_group,
			"image": it.image or None,
			"uom": it.stock_uom,
			"pack": packs.get(it.name),
			"price": price["rate"] if price else None,
			"price_uom": price["uom"] if price else None,
			"offer_price": offer_price(price["rate"], offer) if price and offer else None,
			"offer": offer_label(offer) if offer else None,
			"stock": round(stock.get(it.name, 0.0), 3),
			"units": unit_prices(it, conversions.get(it.name, []), prices.get(it.name, [])),
		}
	return rows


def conversions_by_item(codes: list[str]) -> dict[str, list[tuple[str, float]]]:
	"""{item_code: [(uom, factor), ...]} from the items' UOM conversion tables."""
	detail = frappe.qb.DocType("UOM Conversion Detail")
	rows = (
		frappe.qb.from_(detail)
		.select(detail.parent, detail.uom, detail.conversion_factor)
		.where(detail.parent.isin(codes) & (detail.parenttype == "Item"))
		.orderby(detail.conversion_factor)
		.run()
	)
	found: dict[str, list[tuple[str, float]]] = {}
	for parent, uom, factor in rows:
		found.setdefault(parent, []).append((uom, float(factor or 1)))
	return found


def unit_prices(it, conversions: list[tuple[str, float]], prices: list[dict]) -> list[dict]:
	"""Each UOM with its factor and price: the UOM's own Item Price, else the stock price x factor.

	`default` marks the unit the app starts with: the Sales UOM, else the stock UOM.
	"""
	units = [(it.stock_uom, 1.0)] + [(u, f) for u, f in conversions if u != it.stock_uom]
	own = {p["uom"]: p["rate"] for p in prices if p["uom"]}
	base = own.get(it.stock_uom)
	if base is None:
		base = next((p["rate"] for p in prices if not p["uom"]), None)
	start = it.sales_uom if it.sales_uom in {u for u, _f in units} else it.stock_uom
	return [
		{
			"uom": uom,
			"factor": factor,
			"rate": own.get(uom) if uom in own else (round(base * factor, 2) if base is not None else None),
			"default": uom == start,
		}
		for uom, factor in units
	]


def ordered(rows: dict[str, dict], codes: list[str], extra: dict[str, dict] | None = None) -> list[dict]:
	"""Rows in the page's order, each with its list-specific fields added."""
	return [{**rows[c], **((extra or {}).get(c) or {})} for c in codes if c in rows]


def stock_by_item(codes: list[str]) -> dict[str, float]:
	bin_ = frappe.qb.DocType("Bin")
	rows = (
		frappe.qb.from_(bin_)
		.select(bin_.item_code, Sum(bin_.actual_qty))
		.where(bin_.item_code.isin(codes))
		.groupby(bin_.item_code)
		.run()
	)
	return {code: float(qty or 0) for code, qty in rows}


def prices_by_item(codes: list[str], price_list: str | None) -> dict[str, list[dict]]:
	if not price_list:
		return {}
	today = frappe.utils.getdate()
	price = frappe.qb.DocType("Item Price")
	rows = (
		frappe.qb.from_(price)
		.select(price.item_code, price.uom, price.price_list_rate)
		.where(
			price.item_code.isin(codes)
			& (price.price_list == price_list)
			& (price.valid_from.isnull() | (price.valid_from <= today))
			& (price.valid_upto.isnull() | (price.valid_upto >= today))
			& (Coalesce(price.customer, "") == "")
		)
		.run(as_dict=True)
	)
	found: dict[str, list[dict]] = {}
	for r in rows:
		found.setdefault(r.item_code, []).append(
			{"uom": r.uom or None, "rate": float(r.price_list_rate or 0)}
		)
	return found


def pick_price(prices: list[dict], stock_uom: str) -> dict | None:
	"""Stock-UOM price first, then a price without UOM, then any."""
	if not prices:
		return None
	for wanted in (stock_uom, None):
		for p in prices:
			if p["uom"] == wanted:
				return {"rate": p["rate"], "uom": p["uom"] or stock_uom}
	return {"rate": prices[0]["rate"], "uom": prices[0]["uom"] or stock_uom}


def pack_sizes(items) -> dict[str, dict]:
	"""Sales UOM and how many stock units it holds, when it differs from the stock UOM."""
	wanted = [it for it in items if it.sales_uom and it.sales_uom != it.stock_uom]
	if not wanted:
		return {}
	detail = frappe.qb.DocType("UOM Conversion Detail")
	rows = (
		frappe.qb.from_(detail)
		.select(detail.parent, detail.uom, detail.conversion_factor)
		.where(detail.parent.isin([it.name for it in wanted]) & (detail.parenttype == "Item"))
		.run()
	)
	factors = {(parent, uom): float(factor or 0) for parent, uom, factor in rows}
	packs = {}
	for it in wanted:
		factor = factors.get((it.name, it.sales_uom))
		if factor:
			packs[it.name] = {"uom": it.sales_uom, "factor": factor}
	return packs


# ---------------------------------------------------------------- offers (Pricing Rules)


def active_rules(today: date, customer: str | None = None) -> list[dict]:
	"""Selling Pricing Rules in force today, with the items, groups and brands they apply to."""
	rule = frappe.qb.DocType("Pricing Rule")
	who = Coalesce(rule.applicable_for, "") == ""
	if customer:
		who = who | ((rule.applicable_for == "Customer") & (rule.customer == customer))
	rules = (
		frappe.qb.from_(rule)
		.select(
			rule.name,
			rule.title,
			rule.apply_on,
			rule.price_or_product_discount,
			rule.rate_or_discount,
			rule.discount_percentage,
			rule.discount_amount,
			rule.rate,
			rule.min_qty,
			rule.free_qty,
			rule.free_item,
			rule.same_item,
			rule.valid_upto,
			rule.priority,
		)
		.where(
			(rule.selling == 1)
			& (rule.disable == 0)
			& (rule.apply_on != "Transaction")
			& (rule.valid_from.isnull() | (rule.valid_from <= today))
			& (rule.valid_upto.isnull() | (rule.valid_upto >= today))
			& who
		)
		.run(as_dict=True)
	)
	if not rules:
		return []
	names = [r.name for r in rules]
	targets: dict[str, dict[str, set]] = {
		n: {"items": set(), "groups": set(), "brands": set()} for n in names
	}
	for doctype, field, key in (
		("Pricing Rule Item Code", "item_code", "items"),
		("Pricing Rule Item Group", "item_group", "groups"),
		("Pricing Rule Brand", "brand", "brands"),
	):
		for parent, value in frappe.db.get_all(
			doctype,
			filters={"parent": ["in", names], "parenttype": "Pricing Rule"},
			fields=["parent", field],
			as_list=True,
		):
			if value:
				targets[parent][key].add(value)
	return [frappe._dict({**r, **targets[r.name]}) for r in rules]


def group_ancestors(groups: set[str]) -> dict[str, set[str]]:
	"""Each item group with all of its parent groups (a rule on "Lighting" covers "LED bulbs")."""
	if not groups:
		return {}
	ig = frappe.qb.DocType("Item Group")
	parent = frappe.qb.DocType("Item Group").as_("parent_group")
	rows = (
		frappe.qb.from_(ig)
		.join(parent)
		.on((parent.lft <= ig.lft) & (parent.rgt >= ig.rgt))
		.select(ig.name, parent.name)
		.where(ig.name.isin(list(groups)))
		.run()
	)
	result: dict[str, set[str]] = {}
	for child, ancestor in rows:
		result.setdefault(child, set()).add(ancestor)
	return result


def offers_for(items, today: date, customer: str | None = None) -> dict[str, dict]:
	"""The best (highest priority, then biggest discount) rule for each item."""
	rules = active_rules(today, customer)
	if not rules:
		return {}
	ancestors = group_ancestors({it.item_group for it in items if it.item_group})
	best: dict[str, dict] = {}
	for it in items:
		groups = ancestors.get(it.item_group, {it.item_group})
		matching = [
			r
			for r in rules
			if (r.apply_on == "Item Code" and it.name in r["items"])
			or (r.apply_on == "Item Group" and groups & r["groups"])
			or (r.apply_on == "Brand" and it.get("brand") and it.brand in r["brands"])
		]
		if matching:
			best[it.name] = max(
				matching, key=lambda r: (int(r.priority or 0), float(r.discount_percentage or 0))
			)
	return best


def offer_label(rule: dict) -> dict:
	"""What the app shows: a short label and the numbers behind it."""
	min_qty = float(rule.min_qty or 0)
	if rule.price_or_product_discount == "Product":
		free = float(rule.free_qty or 0) or 1
		label = f"Buy {min_qty:g}, get {free:g} free" if min_qty else f"{free:g} free"
		return {
			"kind": "free_item",
			"label": label,
			"min_qty": min_qty,
			"free_qty": free,
			"title": rule.title,
			"until": _day(rule.valid_upto),
		}
	if rule.rate_or_discount == "Discount Percentage":
		label = f"{float(rule.discount_percentage or 0):g}% off"
	elif rule.rate_or_discount == "Discount Amount":
		label = f"₹{float(rule.discount_amount or 0):g} off"
	else:
		label = "Special price"
	if min_qty > 1:
		label += f" on {min_qty:g}+"
	return {
		"kind": "discount",
		"label": label,
		"discount_percentage": float(rule.discount_percentage or 0) or None,
		"discount_amount": float(rule.discount_amount or 0) or None,
		"rate": float(rule.rate or 0) or None,
		"min_qty": min_qty,
		"title": rule.title,
		"until": _day(rule.valid_upto),
	}


def offer_price(rate: float, rule: dict) -> float | None:
	"""Price after a plain discount that needs no minimum quantity; None for other offers."""
	if rule.price_or_product_discount != "Price" or float(rule.min_qty or 0) > 1:
		return None
	if rule.rate_or_discount == "Discount Percentage" and rule.discount_percentage:
		return round(rate * (1 - float(rule.discount_percentage) / 100), 2)
	if rule.rate_or_discount == "Discount Amount" and rule.discount_amount:
		return round(max(rate - float(rule.discount_amount), 0), 2)
	if rule.rate_or_discount == "Rate" and rule.rate:
		return round(float(rule.rate), 2)
	return None


def offer_item_filter(item, today: date):
	"""Condition: the item has an active offer (by code, group incl. sub-groups, or brand)."""
	rules = active_rules(today)
	codes = set().union(*(r["items"] for r in rules if r.apply_on == "Item Code")) if rules else set()
	groups = set().union(*(r["groups"] for r in rules if r.apply_on == "Item Group")) if rules else set()
	brands = set().union(*(r["brands"] for r in rules if r.apply_on == "Brand")) if rules else set()
	conditions = [item.name.isin(list(codes))] if codes else []
	if groups:
		ig = frappe.qb.DocType("Item Group")
		parent = frappe.qb.DocType("Item Group").as_("offer_parent")
		inside = (
			frappe.qb.from_(ig)
			.join(parent)
			.on((ig.lft >= parent.lft) & (ig.rgt <= parent.rgt))
			.select(ig.name)
			.where(parent.name.isin(list(groups)))
		)
		conditions.append(item.item_group.isin(inside))
	if brands:
		conditions.append(item.brand.isin(list(brands)))
	return Criterion.any(conditions) if conditions else (item.name == "")  # nothing matches


def _day(value) -> str | None:
	return str(frappe.utils.getdate(value)) if value else None


def list_response(rows: list[dict], page, total: int, price_list: str | None, **extra) -> dict:
	from sales_rep.utils.pagination import build_pagination

	return {"data": rows, "pagination": build_pagination(page, total), "price_list": price_list, **extra}
