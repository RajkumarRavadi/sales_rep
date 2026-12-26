"""Transaction detail page: everything about one order, quote, invoice, delivery, payment or return.

    GET /api/method/sales_rep.api.transactions.transaction_details.get_transaction
        doctype   (required)  Sales Order | Quotation | Sales Invoice | Delivery Note | Payment Entry,
                              or the tab name: orders | quotes | invoices | deliveries | payments | returns
        name      (required)  document number

Response (read only, nothing here changes the document):
    doctype, name, type, noun, docstatus, status (ERPNext), app_status, label, tone, workflow_state,
    date, time, created_on, created_by, modified_on, company, currency,
    customer   {id, name, type, mobile, email, contact, image}
    track      the status steps, from the ERPNext Workflow when there is one (see workflow.py)
    items[]    item_code, item_name, image, qty, uom, rate, price_list_rate, discount_percentage, amount,
               is_free_item, warehouse, delivered_qty (orders), delivery_date (orders)
    totals     total_qty, total, discount, net_total, taxes[{description, rate, amount}], total_taxes,
               rounding, grand_total, amount (what the customer pays), in_words
    info       per tab: dates, references, transport, payment details (keys with no value are left out)
    payment_schedule[]   invoices, orders, quotes: due_date, amount, paid, outstanding
    references[]         payments: the documents the money was set against
    addresses  {billing, shipping} as plain text lines
    terms      terms and conditions as plain text
    links[]    connected transactions (quote -> order -> deliveries, invoices, payments, returns)
               with their own app status
    actions[]  buttons that make sense here: share, call, whatsapp, customer (all read only)
"""

import re

import frappe
from frappe import _
from frappe.utils import get_fullname, strip_html_tags

from sales_rep.api.transactions.common import (
	DOCTYPES,
	KINDS,
	Kind,
	amount_of,
	describe_status,
	kind_of,
	status_case,
	workflow_field,
)
from sales_rep.api.transactions.workflow import track_for
from sales_rep.utils.rep import require_sales_rep

ITEM_FIELDS = ("item_code", "item_name", "image", "qty", "uom", "rate", "price_list_rate", "amount")


@frappe.whitelist(methods=["GET"])
def get_transaction(doctype=None, name=None) -> dict:
	require_sales_rep()
	doctype = (doctype or "").strip()
	if doctype.lower() in KINDS:
		doctype = KINDS[doctype.lower()].doctype
	if doctype not in DOCTYPES:
		frappe.throw(
			_("doctype must be one of: {0}").format(", ".join(sorted(DOCTYPES))), frappe.ValidationError
		)
	name = (name or "").strip()
	if not name or not frappe.db.exists(doctype, name):
		frappe.throw(_("{0} {1} not found").format(doctype, name), frappe.DoesNotExistError)

	doc = frappe.get_doc(doctype, name)
	if doctype == "Payment Entry" and (doc.payment_type != "Receive" or doc.party_type != "Customer"):
		frappe.throw(_("Only payments received from customers are shown here."), frappe.PermissionError)

	kind = kind_of(doctype, doc.get("is_return"))
	today = frappe.utils.getdate()
	app_status = app_status_of(kind, doc.name)
	state_field = workflow_field(doctype)
	customer = _customer(doc, kind)

	return {
		"doctype": doctype,
		"name": doc.name,
		"type": kind.key,
		"noun": kind.noun,
		"docstatus": doc.docstatus,
		"status": doc.get("status"),
		**describe_status(kind, app_status),
		"workflow_state": doc.get(state_field) if state_field else None,
		"date": str(doc.get(kind.date_field)) if doc.get(kind.date_field) else None,
		"time": str(doc.posting_time)[:5] if doc.get("posting_time") else None,
		"created_on": str(doc.creation),
		"created_by": get_fullname(doc.owner),
		"modified_on": str(doc.modified),
		"company": doc.company,
		"currency": _currency(doc),
		"customer": customer,
		"track": track_for(doc, kind, app_status, today),
		"items": _items(doc) if kind.key != "payments" else [],
		"totals": _totals(doc) if kind.key != "payments" else _payment_totals(doc),
		"info": _info(doc, kind),
		"payment_schedule": _schedule(doc),
		"references": _references(doc) if kind.key == "payments" else [],
		"addresses": _addresses(doc),
		"terms": plain_text(doc.get("terms")),
		"links": _links(doc, kind),
		"actions": _actions(customer),
	}


def app_status_of(kind: Kind, name: str) -> str:
	"""The app status of one document, from the same SQL rules the list uses."""
	t = frappe.qb.DocType(kind.doctype)
	row = frappe.qb.from_(t).select(status_case(kind, t, frappe.utils.getdate())).where(t.name == name).run()
	return row[0][0] if row else "draft"


def plain_text(html: str | None) -> str | None:
	if not html:
		return None
	text = re.sub(r"<br\s*/?>|</p>|</div>|</li>", "\n", str(html), flags=re.I)
	lines = [line.strip().strip(",") for line in strip_html_tags(text).replace("&nbsp;", " ").splitlines()]
	return "\n".join(line for line in lines if line) or None


def _num(value, digits=2) -> float:
	return round(float(value or 0), digits)


def _currency(doc) -> str | None:
	if doc.doctype == "Payment Entry":
		return doc.paid_from_account_currency
	return doc.get("currency")


# ---------------------------------------------------------------- customer


def _customer(doc, kind: Kind) -> dict:
	party = doc.get(kind.party_field)
	party_type = "Customer"
	if doc.doctype == "Quotation":
		party_type = doc.quotation_to or "Customer"
	customer = (
		frappe.db.get_value("Customer", party, ["image", "mobile_no", "email_id"], as_dict=True)
		if party_type == "Customer" and party
		else None
	) or frappe._dict()
	return {
		"id": party,
		"name": doc.get(kind.party_name_field) or party,
		"type": party_type,
		"mobile": doc.get("contact_mobile") or customer.mobile_no or None,
		"email": doc.get("contact_email") or customer.email_id or None,
		"contact": doc.get("contact_display") or None,
		"image": customer.image or None,
	}


# ---------------------------------------------------------------- items and money


def _items(doc) -> list[dict]:
	rows = []
	for line in doc.get("items") or []:
		row = {
			"item_code": line.item_code,
			"item_name": line.item_name or line.item_code,
			"image": line.get("image") or None,
			"qty": _num(line.qty, 3),
			"uom": line.uom,
			"rate": _num(line.rate),
			"price_list_rate": _num(line.price_list_rate),
			"discount_percentage": _num(line.discount_percentage),
			"amount": _num(line.amount),
			"is_free_item": bool(line.get("is_free_item")),
			"warehouse": line.get("warehouse") or None,
		}
		if doc.doctype == "Sales Order":
			row["delivered_qty"] = _num(line.delivered_qty, 3)
			row["delivery_date"] = str(line.delivery_date) if line.delivery_date else None
		rows.append(row)
	return rows


def _totals(doc) -> dict:
	taxes = [
		{
			"description": t.description or t.account_head,
			"rate": _num(t.rate),
			"amount": _num(t.get("tax_amount_after_discount_amount") or t.tax_amount),
		}
		for t in doc.get("taxes") or []
		if float(t.get("tax_amount_after_discount_amount") or t.tax_amount or 0)
	]
	return {
		"total_qty": _num(doc.total_qty, 3),
		"total": _num(doc.total),
		"discount": _num(doc.discount_amount),
		"net_total": _num(doc.net_total),
		"taxes": taxes,
		"total_taxes": _num(doc.total_taxes_and_charges),
		"rounding": _num(doc.rounding_adjustment),
		"grand_total": _num(doc.grand_total),
		"amount": amount_of(doc),
		"in_words": doc.get("in_words") or None,
	}


def _payment_totals(doc) -> dict:
	return {
		"total_qty": 0,
		"total": _num(doc.paid_amount),
		"discount": 0,
		"net_total": _num(doc.paid_amount),
		"taxes": [],
		"total_taxes": _num(doc.get("total_taxes_and_charges")),
		"rounding": 0,
		"grand_total": _num(doc.paid_amount),
		"amount": _num(doc.paid_amount),
		"in_words": doc.get("in_words") or None,
	}


def _schedule(doc) -> list[dict]:
	return [
		{
			"due_date": str(s.due_date) if s.due_date else None,
			"amount": _num(s.payment_amount),
			"paid": _num(s.get("paid_amount")),
			"outstanding": _num(s.get("outstanding")),
		}
		for s in doc.get("payment_schedule") or []
	]


def _references(doc) -> list[dict]:
	return [
		{
			"doctype": r.reference_doctype,
			"name": r.reference_name,
			"due_date": str(r.due_date) if r.get("due_date") else None,
			"total": _num(r.total_amount),
			"outstanding": _num(r.outstanding_amount),
			"allocated": _num(r.allocated_amount),
		}
		for r in doc.get("references") or []
	]


# ---------------------------------------------------------------- per tab facts


def _info(doc, kind: Kind) -> dict:
	date = lambda v: str(v) if v else None  # noqa: E731
	if kind.key == "orders":
		info = {
			"delivery_date": date(doc.delivery_date),
			"po_no": doc.po_no,
			"order_type": doc.order_type,
			"per_delivered": _num(doc.per_delivered),
			"per_billed": _num(doc.per_billed),
			"warehouse": doc.set_warehouse,
			"price_list": doc.selling_price_list,
		}
	elif kind.key == "quotes":
		info = {
			"valid_till": date(doc.valid_till),
			"order_type": doc.order_type,
			"lost_reason": ", ".join(r.lost_reason for r in doc.get("lost_reasons") or [] if r.lost_reason)
			or doc.get("order_lost_reason"),
			"price_list": doc.selling_price_list,
		}
	elif kind.key in ("invoices", "returns"):
		amount = amount_of(doc)
		outstanding = _num(doc.outstanding_amount)
		info = {
			"due_date": date(doc.due_date),
			"outstanding": outstanding,
			"paid": _num(amount - outstanding) if kind.key == "invoices" else None,
			"po_no": doc.po_no,
			"return_against": doc.return_against,
			"write_off": _num(doc.write_off_amount) or None,
			"price_list": doc.selling_price_list,
		}
	elif kind.key == "deliveries":
		info = {
			"per_billed": _num(doc.per_billed),
			"transporter": doc.transporter_name,
			"driver": doc.driver_name,
			"vehicle_no": doc.vehicle_no,
			"lr_no": doc.lr_no,
			"lr_date": date(doc.lr_date),
			"po_no": doc.po_no,
			"warehouse": doc.set_warehouse,
		}
	else:
		info = {
			"mode_of_payment": doc.mode_of_payment,
			"reference_no": doc.reference_no,
			"reference_date": date(doc.reference_date),
			"received_into": doc.paid_to,
			"allocated": _num(doc.total_allocated_amount),
			"unallocated": _num(doc.unallocated_amount),
			"remarks": plain_text(doc.get("remarks")),
		}
	return {key: value for key, value in info.items() if value not in (None, "")}


def _addresses(doc) -> dict:
	billing = plain_text(doc.get("address_display"))
	shipping = plain_text(doc.get("shipping_address"))
	return {"billing": billing, "shipping": shipping if shipping != billing else None}


# ---------------------------------------------------------------- connected transactions


def _links(doc, kind: Kind) -> list[dict]:
	"""{kind key: names} of connected documents, then one status query per kind."""
	found: dict[str, set[str]] = {}

	def add(key, names):
		names = {n for n in names if n and n != doc.name}
		if names:
			found.setdefault(key, set()).update(names)

	def child_parents(child, field, value, parent_doctype, extra=None):
		c = frappe.qb.DocType(child)
		p = frappe.qb.DocType(parent_doctype)
		query = (
			frappe.qb.from_(c)
			.join(p)
			.on(p.name == c.parent)
			.select(c.parent)
			.distinct()
			.where((c[field] == value) & (c.parenttype == parent_doctype) & (p.docstatus < 2))
		)
		if extra is not None:
			query = query.where(extra(p, c))
		return [r[0] for r in query.run()]

	def payments_against():
		return child_parents(
			"Payment Entry Reference",
			"reference_name",
			doc.name,
			"Payment Entry",
			lambda p, c: (p.payment_type == "Receive") & (c.reference_doctype == doc.doctype),
		)

	items = doc.get("items") or []
	if doc.doctype == "Quotation":
		add("orders", child_parents("Sales Order Item", "prevdoc_docname", doc.name, "Sales Order"))
	elif doc.doctype == "Sales Order":
		add("quotes", [i.prevdoc_docname for i in items if i.get("prevdoc_docname")])
		add(
			"deliveries",
			child_parents(
				"Delivery Note Item",
				"against_sales_order",
				doc.name,
				"Delivery Note",
				lambda p, c: p.is_return == 0,
			),
		)
		add(
			"invoices",
			child_parents(
				"Sales Invoice Item", "sales_order", doc.name, "Sales Invoice", lambda p, c: p.is_return == 0
			),
		)
		add("payments", payments_against())
	elif doc.doctype == "Sales Invoice":
		add("orders", [i.sales_order for i in items if i.get("sales_order")])
		add("deliveries", [i.delivery_note for i in items if i.get("delivery_note")])
		if doc.is_return:
			add("invoices", [doc.return_against])
		else:
			add("payments", payments_against())
			add(
				"returns",
				frappe.get_all(
					"Sales Invoice", {"return_against": doc.name, "docstatus": ("<", 2)}, pluck="name"
				),
			)
	elif doc.doctype == "Delivery Note":
		add("orders", [i.against_sales_order for i in items if i.get("against_sales_order")])
		add(
			"invoices",
			child_parents(
				"Sales Invoice Item",
				"delivery_note",
				doc.name,
				"Sales Invoice",
				lambda p, c: p.is_return == 0,
			),
		)
	elif doc.doctype == "Payment Entry":
		for ref in doc.get("references") or []:
			if ref.reference_doctype == "Sales Order":
				add("orders", [ref.reference_name])
			elif ref.reference_doctype == "Sales Invoice":
				add("invoices", [ref.reference_name])

	today = frappe.utils.getdate()
	links = []
	for key in ("quotes", "orders", "deliveries", "invoices", "payments", "returns"):
		names = found.get(key)
		if not names:
			continue
		linked = KINDS[key]
		if linked.doctype == "Sales Invoice":
			# An invoice reference may be a return and the other way round: let each land in its own tab.
			names_by_kind = {}
			for n, is_return in frappe.get_all(
				"Sales Invoice", {"name": ("in", list(names))}, ["name", "is_return"], as_list=True
			):
				names_by_kind.setdefault("returns" if is_return else "invoices", []).append(n)
			if key not in names_by_kind:
				continue
			names = names_by_kind[key]
		links += _summaries(linked, list(names), today)
	return links


def _summaries(kind: Kind, names: list[str], today) -> list[dict]:
	t = frappe.qb.DocType(kind.doctype)
	amount_fields = [t.paid_amount] if kind.key == "payments" else [t.grand_total, t.rounded_total]
	rows = (
		frappe.qb.from_(t)
		.select(
			t.name,
			t[kind.date_field].as_("date"),
			status_case(kind, t, today).as_("app_status"),
			*amount_fields,
		)
		.where(t.name.isin(names))
		.orderby(t[kind.date_field])
		.run(as_dict=True)
	)
	return [
		{
			"doctype": kind.doctype,
			"type": kind.key,
			"noun": kind.noun,
			"name": r.name,
			"date": str(r.date) if r.date else None,
			"amount": amount_of(r),
			**describe_status(kind, r.app_status),
		}
		for r in rows
	]


# ---------------------------------------------------------------- buttons


def _actions(customer: dict) -> list[dict]:
	"""Read-only buttons; editing buttons come later with their own endpoints."""
	actions = [{"id": "share", "label": _("Share")}]
	if customer["mobile"]:
		actions += [{"id": "whatsapp", "label": _("WhatsApp")}, {"id": "call", "label": _("Call")}]
	if customer["type"] == "Customer" and customer["id"]:
		actions.append({"id": "customer", "label": _("Customer")})
	return actions
