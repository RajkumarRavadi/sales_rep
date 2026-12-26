"""Item detail page: everything a rep needs about one item.

    GET /api/method/sales_rep.api.items.item_details.get_item_details
        item_code   required
        customer    optional: adds what this customer bought last time, and customer-specific offers/prices
        price_list  optional: which price is "the" price (default: the customer's, or their group's, else Selling Settings)

Response:
    item        code, name, group, brand, description (plain text), image, stock_uom, sales_uom,
                is_stock_item, has_batch_no, has_serial_no, min_order_qty, barcodes[]
    price       {rate, uom, price_list, offer_price, offer} for the chosen price list (null if none)
    prices[]    every valid selling price: price_list, uom, rate, currency, customer, valid_upto
    uoms[]      uom, factor (how many stock units), is_stock_uom, is_sales_uom
    stock       total, reserved, projected, by_warehouse[]: warehouse, actual, reserved, projected, ordered
    incoming[]  open purchase orders: purchase_order, expected_on, qty (stock UOM), late
    offers[]    every active offer for the item (label, kind, numbers, until)
    specs[]     label, value: variant attributes plus brand, weight, warranty, origin, HSN when set
    sales       sold_this_month (qty, company-wide), my_sold_this_month (qty, signed-in rep), last_sold_on
    customer    {last_bought: {date, qty, uom, rate}} when `customer` is given, else null
    similar[]   up to 4 items from the same group, best sellers first (the shared list row)
"""

import re

import frappe
from frappe import _
from frappe.query_builder import Order
from frappe.query_builder.functions import Coalesce, Max, Sum

from sales_rep.api.items.common import (
	enrich,
	item_table,
	offer_label,
	offer_price,
	offers_for,
	pick_price,
	resolve_price_list,
	sellable,
	unit_prices,
)
from sales_rep.utils.dates import month_start
from sales_rep.utils.rep import require_sales_rep

SIMILAR_SHOWN = 4
INCOMING_SHOWN = 5
TAGS = re.compile(r"<[^>]*>")


@frappe.whitelist(methods=["GET"])
def get_item_details(item_code=None, customer=None, price_list=None) -> dict:
	context = require_sales_rep()
	code = (item_code or "").strip()
	if not code:
		frappe.throw(_("item_code is required"), frappe.ValidationError)
	fields = [
		"name",
		"item_name",
		"item_group",
		"brand",
		"description",
		"image",
		"stock_uom",
		"sales_uom",
		"is_stock_item",
		"has_batch_no",
		"has_serial_no",
		"min_order_qty",
		"weight_per_unit",
		"weight_uom",
		"warranty_period",
		"country_of_origin",
		"disabled",
	]
	if frappe.get_meta("Item").has_field("gst_hsn_code"):  # added by India Compliance
		fields.append("gst_hsn_code")
	it = frappe.db.get_value("Item", code, fields, as_dict=True)
	if not it:
		frappe.throw(_("Item {0} not found").format(code), frappe.DoesNotExistError)
	customer = (customer or "").strip() or None
	if customer and not frappe.db.exists("Customer", customer):
		frappe.throw(_("Customer {0} not found").format(customer), frappe.DoesNotExistError)
	price_list = resolve_price_list(price_list, customer)
	today = frappe.utils.getdate()

	prices = _prices(code, customer)
	in_list = [p for p in prices if p["price_list"] == price_list and (p["customer"] in (None, customer))]
	chosen = pick_price([{"uom": p["uom"], "rate": p["rate"]} for p in in_list], it.stock_uom)
	best = offers_for([it], today, customer).get(code)
	uoms = _uoms(it)

	return {
		"item": {
			"item_code": it.name,
			"item_name": it.item_name,
			"item_group": it.item_group,
			"brand": it.brand or None,
			"description": _plain(it.description),
			"image": it.image or None,
			"stock_uom": it.stock_uom,
			"sales_uom": it.sales_uom or None,
			"is_stock_item": bool(it.is_stock_item),
			"has_batch_no": bool(it.has_batch_no),
			"has_serial_no": bool(it.has_serial_no),
			"min_order_qty": float(it.min_order_qty or 0) or None,
			"disabled": bool(it.disabled),
			"barcodes": frappe.db.get_all("Item Barcode", filters={"parent": code}, pluck="barcode"),
		},
		"price": {
			"rate": chosen["rate"],
			"uom": chosen["uom"],
			"price_list": price_list,
			"offer_price": offer_price(chosen["rate"], best) if best else None,
			"offer": offer_label(best) if best else None,
		}
		if chosen
		else None,
		"prices": prices,
		"uoms": uoms,
		"units": unit_prices(
			it,
			[(u["uom"], u["factor"]) for u in uoms],
			# The customer's own price comes last, so it wins over the general one for the same unit.
			sorted(
				[{"uom": p["uom"], "rate": p["rate"], "c": bool(p["customer"])} for p in in_list],
				key=lambda p: p["c"],
			),
		),
		"stock": _stock(code),
		"incoming": _incoming(code, today),
		"offers": _all_offers(it, today, customer),
		"specs": _specs(it),
		"sales": _sales(code, context.sales_person, today),
		"customer": {"customer": customer, "last_bought": _last_bought(code, customer)} if customer else None,
		"similar": _similar(it, price_list, today),
	}


def _plain(html: str | None) -> str | None:
	text = TAGS.sub(" ", html or "")
	text = re.sub(r"\s+", " ", text).strip()
	return text or None


def _prices(code: str, customer: str | None) -> list[dict]:
	today = frappe.utils.getdate()
	price = frappe.qb.DocType("Item Price")
	price_list = frappe.qb.DocType("Price List")
	rows = (
		frappe.qb.from_(price)
		.join(price_list)
		.on(price_list.name == price.price_list)
		.select(
			price.price_list,
			price.uom,
			price.price_list_rate,
			price.currency,
			price.customer,
			price.valid_upto,
		)
		.where(
			(price.item_code == code)
			& (price_list.selling == 1)
			& (price_list.enabled == 1)
			& (price.valid_from.isnull() | (price.valid_from <= today))
			& (price.valid_upto.isnull() | (price.valid_upto >= today))
			& ((Coalesce(price.customer, "") == "") | (price.customer == (customer or "")))
		)
		.orderby(price.price_list, order=Order.asc)
		.orderby(price.uom, order=Order.asc)
		.run(as_dict=True)
	)
	return [
		{
			"price_list": r.price_list,
			"uom": r.uom or None,
			"rate": float(r.price_list_rate or 0),
			"currency": r.currency,
			"customer": r.customer or None,
			"valid_upto": str(r.valid_upto) if r.valid_upto else None,
		}
		for r in rows
	]


def _uoms(it) -> list[dict]:
	rows = frappe.db.get_all(
		"UOM Conversion Detail",
		filters={"parent": it.name, "parenttype": "Item"},
		fields=["uom", "conversion_factor"],
		order_by="conversion_factor asc",
	)
	uoms = [{"uom": r.uom, "factor": float(r.conversion_factor or 0)} for r in rows]
	if not any(u["uom"] == it.stock_uom for u in uoms):
		uoms.insert(0, {"uom": it.stock_uom, "factor": 1.0})
	for u in uoms:
		u["is_stock_uom"] = u["uom"] == it.stock_uom
		u["is_sales_uom"] = u["uom"] == (it.sales_uom or it.stock_uom)
	return uoms


def _stock(code: str) -> dict:
	bin_ = frappe.qb.DocType("Bin")
	warehouse = frappe.qb.DocType("Warehouse")
	rows = (
		frappe.qb.from_(bin_)
		.left_join(warehouse)
		.on(warehouse.name == bin_.warehouse)
		.select(
			bin_.warehouse,
			warehouse.warehouse_name,
			bin_.actual_qty,
			bin_.reserved_qty,
			bin_.projected_qty,
			bin_.ordered_qty,
		)
		.where(
			(bin_.item_code == code)
			& ((bin_.actual_qty != 0) | (bin_.ordered_qty != 0) | (bin_.reserved_qty != 0))
		)
		.orderby(bin_.actual_qty, order=Order.desc)
		.run(as_dict=True)
	)
	by_warehouse = [
		{
			"warehouse": r.warehouse,
			"warehouse_name": r.warehouse_name or r.warehouse,
			"actual": round(float(r.actual_qty or 0), 3),
			"reserved": round(float(r.reserved_qty or 0), 3),
			"projected": round(float(r.projected_qty or 0), 3),
			"ordered": round(float(r.ordered_qty or 0), 3),
		}
		for r in rows
	]
	return {
		"total": round(sum(w["actual"] for w in by_warehouse), 3),
		"reserved": round(sum(w["reserved"] for w in by_warehouse), 3),
		"projected": round(sum(w["projected"] for w in by_warehouse), 3),
		"by_warehouse": by_warehouse,
	}


def _incoming(code: str, today) -> list[dict]:
	line = frappe.qb.DocType("Purchase Order Item")
	order = frappe.qb.DocType("Purchase Order")
	rows = (
		frappe.qb.from_(line)
		.join(order)
		.on(order.name == line.parent)
		.select(
			order.name,
			line.schedule_date,
			((line.qty - line.received_qty) * line.conversion_factor).as_("qty"),
		)
		.where(
			(line.item_code == code)
			& (line.parenttype == "Purchase Order")
			& (order.docstatus == 1)
			& order.status.notin(("Closed", "On Hold", "Completed", "Cancelled"))
			& (line.received_qty < line.qty)
		)
		.orderby(line.schedule_date, order=Order.asc)
		.limit(INCOMING_SHOWN)
		.run(as_dict=True)
	)
	return [
		{
			"purchase_order": r.name,
			"expected_on": str(r.schedule_date) if r.schedule_date else None,
			"qty": round(float(r.qty or 0), 3),
			"late": bool(r.schedule_date and frappe.utils.getdate(r.schedule_date) < today),
		}
		for r in rows
	]


def _all_offers(it, today, customer: str | None) -> list[dict]:
	"""Every active rule for the item, not only the best one."""
	from sales_rep.api.items.common import active_rules, group_ancestors

	groups = group_ancestors({it.item_group}).get(it.item_group, {it.item_group})
	rules = [
		r
		for r in active_rules(today, customer)
		if (r.apply_on == "Item Code" and it.name in r["items"])
		or (r.apply_on == "Item Group" and groups & r["groups"])
		or (r.apply_on == "Brand" and it.brand and it.brand in r["brands"])
	]
	rules.sort(key=lambda r: (-int(r.priority or 0), -float(r.discount_percentage or 0)))
	return [offer_label(r) for r in rules]


def _specs(it) -> list[dict]:
	specs = [
		{"label": a.attribute, "value": a.attribute_value}
		for a in frappe.db.get_all(
			"Item Variant Attribute",
			filters={"parent": it.name, "parenttype": "Item"},
			fields=["attribute", "attribute_value"],
			order_by="idx asc",
		)
		if a.attribute_value
	]
	if it.brand:
		specs.append({"label": "Brand", "value": it.brand})
	if it.weight_per_unit:
		specs.append(
			{"label": "Weight", "value": f"{float(it.weight_per_unit):g} {it.weight_uom or ''}".strip()}
		)
	if it.warranty_period:
		specs.append({"label": "Warranty", "value": f"{it.warranty_period} days"})
	if it.country_of_origin:
		specs.append({"label": "Made in", "value": it.country_of_origin})
	if it.get("gst_hsn_code"):
		specs.append({"label": "HSN code", "value": it.gst_hsn_code})
	return specs


def _sales(code: str, sales_person: str | None, today) -> dict:
	line = frappe.qb.DocType("Sales Order Item")
	order = frappe.qb.DocType("Sales Order")
	base = (
		frappe.qb.from_(line)
		.join(order)
		.on(order.name == line.parent)
		.where((line.item_code == code) & (line.parenttype == "Sales Order") & (order.docstatus == 1))
	)
	this_month = (order.transaction_date >= month_start(today)) & (order.transaction_date <= today)
	month_qty = base.select(Sum(line.stock_qty)).where(this_month).run()[0][0]
	last = base.select(Max(order.transaction_date)).run()[0][0]
	mine = 0.0
	if sales_person:
		team = frappe.qb.DocType("Sales Team")
		mine = (
			base.join(team)
			.on((team.parent == order.name) & (team.parenttype == "Sales Order"))
			.select(Sum(line.stock_qty * team.allocated_percentage / 100))
			.where(this_month & (team.sales_person == sales_person))
			.run()[0][0]
		)
	return {
		"sold_this_month": round(float(month_qty or 0), 3),
		"my_sold_this_month": round(float(mine or 0), 3),
		"last_sold_on": str(last) if last else None,
	}


def _last_bought(code: str, customer: str) -> dict | None:
	line = frappe.qb.DocType("Sales Order Item")
	order = frappe.qb.DocType("Sales Order")
	rows = (
		frappe.qb.from_(line)
		.join(order)
		.on(order.name == line.parent)
		.select(order.transaction_date, line.qty, line.uom, line.rate)
		.where(
			(line.item_code == code)
			& (line.parenttype == "Sales Order")
			& (order.docstatus == 1)
			& (order.customer == customer)
		)
		.orderby(order.transaction_date, order=Order.desc)
		.orderby(order.name, order=Order.desc)
		.limit(1)
		.run(as_dict=True)
	)
	if not rows:
		return None
	r = rows[0]
	return {
		"date": str(r.transaction_date),
		"qty": float(r.qty or 0),
		"uom": r.uom,
		"rate": float(r.rate or 0),
	}


def _similar(it, price_list: str | None, today) -> list[dict]:
	item = item_table()
	line = frappe.qb.DocType("Sales Order Item")
	same_group = frappe.qb.DocType("Item").as_("same_group")
	sold = (
		frappe.qb.from_(line)
		.join(same_group)
		.on(same_group.name == line.item_code)
		.select(line.item_code, Sum(line.stock_qty).as_("qty"))
		.where(
			(line.parenttype == "Sales Order")
			& (line.docstatus == 1)
			& (same_group.item_group == it.item_group)
		)
		.groupby(line.item_code)
	)
	codes = [
		r[0]
		for r in frappe.qb.from_(item)
		.left_join(sold)
		.on(sold.item_code == item.name)
		.select(item.name)
		.where(sellable(item, today) & (item.item_group == it.item_group) & (item.name != it.name))
		.orderby(Coalesce(sold.qty, 0), order=Order.desc)
		.orderby(item.item_name, order=Order.asc)
		.limit(SIMILAR_SHOWN)
		.run()
	]
	rows = enrich(codes, price_list, today, None)
	return [rows[c] for c in codes if c in rows]
