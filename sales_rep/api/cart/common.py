"""Shared by the cart endpoints. Everything about the cart lives in this folder.

The cart is a draft Quotation (docstatus 0) for one customer, made by the rep, with
`sales_rep_is_cart` = 1 so it stays out of the Quotes tab. One open cart per rep per customer.
It is created when the first item is added and deleted when the last one is removed.

Prices are always ERPNext's: lines are saved with item, unit and quantity only, and the Quotation's
own validation fills the customer's price list rate, applies pricing rules (discounts, free items),
taxes, rounding and totals. A rate the rep typed is kept on top of that (see rates.py).
"""

import json

import frappe
from frappe import _
from frappe.utils import flt, getdate

from sales_rep.api.items.common import customer_price_list, stock_by_item
from sales_rep.api.transactions.transaction_details import _totals, plain_text
from sales_rep.utils.customer import company_currency, default_company, get_customer_or_404
from sales_rep.utils.rep import RepContext

MAX_QTY = 1_000_000
MAX_CHANGES = 100
MAX_NOTE = 500


def find_cart(customer: str, user: str) -> str | None:
	return frappe.db.get_value(
		"Quotation",
		{
			"quotation_to": "Customer",
			"party_name": customer,
			"owner": user,
			"docstatus": 0,
			"sales_rep_is_cart": 1,
		},
		"name",
		order_by="modified desc",
	)


def load_cart(customer: str, user: str):
	name = find_cart(customer, user)
	return frappe.get_doc("Quotation", name) if name else None


def new_cart(customer: str):
	doc = frappe.new_doc("Quotation")
	doc.update(
		{
			"quotation_to": "Customer",
			"party_name": customer,
			"company": default_company(),
			"transaction_date": getdate(),
			"order_type": "Sales",
			"sales_rep_is_cart": 1,
		}
	)
	price_list = customer_price_list(customer)
	if price_list:
		doc.selling_price_list = price_list
	return doc


def save(doc):
	doc.flags.ignore_permissions = True
	if doc.is_new():
		doc.insert()
	else:
		doc.save()


def parse_changes(raw) -> list[dict]:
	"""`changes` as JSON: [{item_code, uom, qty?, rate?, note?}, ...]. Each one sets the line's final
	state (not a difference), so sending the same change twice is harmless."""
	try:
		changes = json.loads(raw) if isinstance(raw, str) else raw
	except ValueError:
		frappe.throw(_("changes must be a JSON list"), frappe.ValidationError)
	if not isinstance(changes, list) or not changes:
		frappe.throw(_("changes must be a non-empty list"), frappe.ValidationError)
	if len(changes) > MAX_CHANGES:
		frappe.throw(_("Send at most {0} changes at a time").format(MAX_CHANGES), frappe.ValidationError)
	clean = []
	for change in changes:
		if not isinstance(change, dict) or not str(change.get("item_code") or "").strip():
			frappe.throw(_("Each change needs an item_code"), frappe.ValidationError)
		row = {
			"item_code": str(change["item_code"]).strip(),
			"uom": (change.get("uom") or "").strip() or None,
		}
		if "qty" in change:
			qty = flt(change["qty"])
			if qty < 0 or qty > MAX_QTY:
				frappe.throw(_("qty must be between 0 and {0}").format(MAX_QTY), frappe.ValidationError)
			row["qty"] = qty
		if "rate" in change:
			rate = None if change["rate"] in (None, "") else flt(change["rate"])
			if rate is not None and rate <= 0:
				frappe.throw(
					_("rate must be more than 0, or empty to use the list price"), frappe.ValidationError
				)
			row["rate"] = rate
		if "note" in change:
			row["note"] = (str(change["note"] or "").strip())[:MAX_NOTE] or None
		clean.append(row)
	return clean


def apply_changes(doc, changes: list[dict]) -> None:
	stock_uoms = dict(
		frappe.db.get_all(
			"Item",
			filters={"name": ["in", list({c["item_code"] for c in changes})]},
			fields=["name", "stock_uom"],
			as_list=True,
		)
	)
	for change in changes:
		code = change["item_code"]
		if code not in stock_uoms:
			frappe.throw(_("Item {0} not found").format(code), frappe.DoesNotExistError)
		uom = change["uom"] or stock_uoms[code]
		row = next(
			(i for i in doc.get("items") if i.item_code == code and i.uom == uom and not i.is_free_item), None
		)
		qty = change.get("qty")
		if qty is not None and qty <= 0:
			if row:
				doc.remove(row)
			continue
		if not row:
			if not qty:
				frappe.throw(_("Give a qty to add {0}").format(code), frappe.ValidationError)
			row = doc.append("items", {"item_code": code, "uom": uom, "qty": qty})
		elif qty is not None and flt(row.qty) != qty:
			row.qty = qty
		if "rate" in change:
			if change["rate"]:
				row.sales_rep_rate = change["rate"]
			elif row.get("sales_rep_rate"):
				# Back to the list price: clear the typed rate so ERPNext prices the line again.
				row.sales_rep_rate = 0
				row.rate = 0
				row.discount_percentage = 0
				row.discount_amount = 0
				row.margin_type = ""
				row.margin_rate_or_amount = 0
		if "note" in change:
			row.additional_notes = change["note"]
	# Free items come back from pricing rules on save; keep only lines someone asked for.
	if not any(not i.is_free_item for i in doc.get("items")):
		doc.set("items", [])


# ---------------------------------------------------------------- what the app gets


def cart_payload(doc, customer: str, context: RepContext, with_customer: bool = False) -> dict:
	lines = [] if doc is None else doc.get("items")
	codes = list({line.item_code for line in lines})
	stock = stock_by_item(codes) if codes else {}
	wanted: dict[str, float] = {}
	for line in lines:
		wanted[line.item_code] = wanted.get(line.item_code, 0.0) + flt(
			line.stock_qty or flt(line.qty) * flt(line.conversion_factor or 1)
		)
	offers = _rule_titles(lines)

	rows = []
	warnings = []
	for line in lines:
		available = round(stock.get(line.item_code, 0.0), 3)
		short = max(0.0, round(wanted[line.item_code] - available, 3))
		rows.append(
			{
				"line": line.name,
				"item_code": line.item_code,
				"item_name": line.item_name or line.item_code,
				"image": line.get("image") or None,
				"uom": line.uom,
				"qty": flt(line.qty, 3),
				"conversion_factor": flt(line.conversion_factor or 1, 6),
				"stock_uom": line.stock_uom,
				"price_list_rate": flt(line.price_list_rate, 2),
				"rate": flt(line.rate, 2),
				"amount": flt(line.amount, 2),
				"discount_percentage": flt(line.discount_percentage, 2),
				"rep_rate": flt(line.get("sales_rep_rate"), 2) or None,
				"note": line.get("additional_notes") or None,
				"is_free_item": bool(line.is_free_item),
				"offer": offers.get(line.name),
				"stock": available,
				"short_by": short,
			}
		)
	for code, need in wanted.items():
		available = round(stock.get(code, 0.0), 3)
		if need > available:
			first = next(r for r in rows if r["item_code"] == code)
			name, unit = first["item_name"], first["stock_uom"] or ""
			warnings.append(
				{
					"kind": "stock",
					"item_code": code,
					"text": _("{0}: only {1} {3} in stock, {2} {3} in the cart").format(
						name, _num(available), _num(need), unit
					),
				}
			)

	payload = {
		"cart": doc.name if doc is not None else None,
		"customer_id": customer,
		"currency": doc.currency if doc is not None else company_currency(default_company()),
		"price_list": doc.selling_price_list if doc is not None else customer_price_list(customer),
		"lines": rows,
		"count": sum(1 for r in rows if not r["is_free_item"]),
		"totals": _totals(doc) if doc is not None else _empty_totals(),
		"warnings": warnings,
		"note": doc.get("sales_rep_order_note") if doc is not None else None,
		"updated_on": str(doc.modified) if doc is not None else None,
	}
	if with_customer:
		payload["customer"] = customer_block(customer, payload["totals"]["amount"])
		if payload["customer"]["over_credit_by"]:
			payload["warnings"].append(
				{
					"kind": "credit",
					"item_code": None,
					"text": _("This order goes {0} over the customer's credit limit").format(
						_money(payload["customer"]["over_credit_by"])
					),
				}
			)
	return payload


def customer_block(customer: str, cart_amount: float) -> dict:
	"""Who the order is for, where it goes, and how it sits against their credit limit."""
	from erpnext.selling.doctype.customer.customer import get_credit_limit, get_customer_outstanding

	row = get_customer_or_404(customer)
	company = default_company()
	limit = flt(get_credit_limit(row.name, company)) if company else 0.0
	outstanding = flt(get_customer_outstanding(row.name, company)) if company else 0.0
	address = None
	if row.customer_primary_address:
		from frappe.contacts.doctype.address.address import get_address_display

		address = plain_text(get_address_display(row.customer_primary_address))
	over = round(outstanding + flt(cart_amount) - limit, 2) if limit else 0.0
	return {
		"id": row.name,
		"name": row.customer_name,
		"image": row.image or None,
		"mobile": row.mobile_no or None,
		"address": address,
		"credit_limit": limit or None,
		"outstanding": round(outstanding, 2),
		"credit_left": round(limit - outstanding, 2) if limit else None,
		"over_credit_by": over if over > 0 else 0.0,
	}


def _rule_titles(lines) -> dict[str, str]:
	"""{line name: offer title} for lines a pricing rule applied to."""
	names: dict[str, list[str]] = {}
	for line in lines:
		raw = line.get("pricing_rules")
		if not raw:
			continue
		try:
			rules = json.loads(raw) if raw.strip().startswith("[") else [r.strip() for r in raw.split(",")]
		except ValueError:
			continue
		if rules:
			names[line.name] = [r for r in rules if r]
	wanted = {r for rules in names.values() for r in rules}
	if not wanted:
		return {}
	titles = dict(
		frappe.db.get_all(
			"Pricing Rule", filters={"name": ["in", list(wanted)]}, fields=["name", "title"], as_list=True
		)
	)
	return {line: ", ".join(titles.get(r) or r for r in rules) for line, rules in names.items()}


def _empty_totals() -> dict:
	return {
		"total_qty": 0,
		"total": 0,
		"discount": 0,
		"net_total": 0,
		"taxes": [],
		"total_taxes": 0,
		"rounding": 0,
		"grand_total": 0,
		"amount": 0,
		"in_words": None,
	}


def _num(value: float) -> str:
	return f"{value:g}"


def _money(value: float) -> str:
	return f"₹{value:,.0f}"
