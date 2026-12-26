"""Customer detail screen: the About and Insights tabs in one call.

    GET /api/method/sales_rep.api.customers.customer_details.get_customer_overview
        customer  (required)  Customer ID
        months    (optional)  months of sales history for the chart, 1-12, default 10

Response: {customer, company, currency, about, insights}. Each block below is built by its own
helper with its own query, so a block can be checked on its own in `bench console`, e.g.
    from sales_rep.api.customers import customer_details as d
    d._credit("Raj", "My Company")

Definitions
-----------
about.credit       limit = Customer Credit Limit row for the company (null if none);
                   used = ERPNext get_customer_outstanding (unpaid invoices + unbilled orders/notes).
about.overdue      submitted Sales Invoices, outstanding > 0, due_date < today (same as the list):
                   amount, days since the oldest due date, invoice count.
about.next_due     submitted invoice, outstanding > 0, due_date >= today, earliest due date.
about.sales_team   the customer's Sales Team rows ("Sales rep") plus each one's parent Sales Person
                   ("Manager"), unless that parent is the tree root.
insights.monthly_sales     net invoiced (base_grand_total, returns included) per posting month,
                           `months` entries ending with the current (partial) month.
insights.order_gap_days    average days between submitted Sales Orders in the last 12 months.
insights.next_order_expected   last order date + order gap.
insights.average_order_value   average base_grand_total of Sales Orders in the last 12 months.
insights.average_days_late     fully paid, non-return invoices of the last 12 months: days from
                               due_date to the last payment (Payment Ledger Entry), early = 0.
insights.top_items         top 3 items by base_net_amount over the chart window.
insights.suggestions       up to 3: "stopped" (bought in 2+ months of the last 12, not in the last
                           60 days), then "similar_customers" (top sellers of the last 90 days in
                           the same customer group that this customer never bought).
"""

from datetime import date, timedelta

import frappe
from frappe import _
from frappe.query_builder import Order
from frappe.query_builder.functions import Count, Max, Min, Sum

from sales_rep.api.customers.customer_listing import overdue_invoices
from sales_rep.utils.customer import company_currency, default_company, get_customer_or_404
from sales_rep.utils.dates import (
	average_days_late,
	average_gap_days,
	bucket_by_month,
	first_day_months_back,
	month_keys,
	to_date,
)
from sales_rep.utils.rep import RepContext, require_sales_rep
from sales_rep.utils.text import short_address

DEFAULT_MONTHS = 10
MAX_MONTHS = 12
LOOKBACK_DAYS = 365
STOPPED_AFTER_DAYS = 60
SIMILAR_WINDOW_DAYS = 90
MAX_SUGGESTIONS = 3

# ---------------------------------------------------------------- endpoint


@frappe.whitelist(methods=["GET"])
def get_customer_overview(customer=None, months=None) -> dict:
	"""About + Insights for one customer."""
	context = require_sales_rep()
	months = _parse_months(months)
	row = get_customer_or_404(customer)
	today = frappe.utils.getdate()
	company = default_company()

	return {
		"customer": _header(row),
		"company": company,
		"currency": company_currency(company),
		"about": _about(row, company, context, today),
		"insights": _insights(row, months, today),
	}


def _parse_months(value) -> int:
	if value in (None, ""):
		return DEFAULT_MONTHS
	try:
		months = int(str(value).strip())
	except ValueError:
		months = 0
	if not 1 <= months <= MAX_MONTHS:
		frappe.throw(
			_("months must be a whole number from 1 to {0}").format(MAX_MONTHS), frappe.ValidationError
		)
	return months


# ---------------------------------------------------------------- header


def _header(row) -> dict:
	return {
		"customer": row.name,
		"customer_name": row.customer_name,
		"image": row.image or None,
		"customer_group": row.customer_group or None,
		"territory": row.territory or None,
		"customer_since": _customer_since(row),
		"disabled": bool(row.disabled),
	}


def _customer_since(row) -> str:
	"""Year of the first submitted order or invoice, else of the customer record."""
	order = frappe.qb.DocType("Sales Order")
	invoice = frappe.qb.DocType("Sales Invoice")
	firsts = [
		frappe.qb.from_(order)
		.select(Min(order.transaction_date))
		.where((order.customer == row.name) & (order.docstatus == 1))
		.run()[0][0],
		frappe.qb.from_(invoice)
		.select(Min(invoice.posting_date))
		.where((invoice.customer == row.name) & (invoice.docstatus == 1))
		.run()[0][0],
	]
	days = [to_date(d) for d in firsts if d]
	first = min(days) if days else to_date(row.creation)
	return str(first.year) if first else None


# ---------------------------------------------------------------- about


def _about(row, company, context: RepContext, today: date) -> dict:
	overdue, next_due = overdue_and_next_due(row.name, today)
	return {
		"credit": _credit(row.name, company),
		"overdue": overdue,
		"next_due": next_due,
		"contact": _contact(row),
		"address": _address(row),
		"best_time_to_visit": row.get("sales_rep_best_visit_time") or None,
		"tax_id": row.get("gstin") or row.tax_id or None,
		"price_list": row.default_price_list
		or frappe.db.get_single_value("Selling Settings", "selling_price_list")
		or None,
		"payment_terms": _payment_terms(row.payment_terms),
		"sales_team": _sales_team(row.name, context),
	}


def _credit(customer: str, company: str | None) -> dict:
	limit = None
	if company:
		limit = frappe.db.get_value(
			"Customer Credit Limit",
			{"parent": customer, "parenttype": "Customer", "company": company},
			"credit_limit",
		)
	limit = float(limit) if limit else None

	used = 0.0
	if company:
		from erpnext.selling.doctype.customer.customer import get_customer_outstanding

		used = float(get_customer_outstanding(customer, company) or 0)

	return {
		"limit": limit,
		"used": round(used, 2),
		"available": round(limit - used, 2) if limit else None,
		"used_percent": min(round(used / limit * 100), 999) if limit else None,
	}


def overdue_and_next_due(customer: str, today: date) -> tuple[dict, dict | None]:
	"""({amount, days, invoices}, {amount, due_date} or None). Shared with the transactions API."""
	query, invoice = overdue_invoices(today)
	amount, oldest, count = (
		query.select(Sum(invoice.outstanding_amount), Min(invoice.due_date), Count(invoice.name))
		.where(invoice.customer == customer)
		.run()[0]
	)
	overdue = {
		"amount": round(float(amount or 0), 2),
		"days": (today - to_date(oldest)).days if oldest else 0,
		"invoices": int(count or 0),
	}

	upcoming = (
		frappe.qb.from_(invoice)
		.select(invoice.outstanding_amount, invoice.due_date)
		.where(
			(invoice.customer == customer)
			& (invoice.docstatus == 1)
			& (invoice.outstanding_amount > 0)
			& (invoice.due_date >= today)
		)
		.orderby(invoice.due_date, order=Order.asc)
		.orderby(invoice.name, order=Order.asc)
		.limit(1)
		.run(as_dict=True)
	)
	next_due = (
		{
			"amount": round(float(upcoming[0].outstanding_amount), 2),
			"due_date": str(to_date(upcoming[0].due_date)),
		}
		if upcoming
		else None
	)
	return overdue, next_due


def _contact(row) -> dict | None:
	name = row.customer_primary_contact
	if not name:
		name = frappe.db.get_value(
			"Dynamic Link",
			{"parenttype": "Contact", "link_doctype": "Customer", "link_name": row.name},
			"parent",
			order_by="creation asc",
		)
	if not name:
		return None
	contact = frappe.db.get_value(
		"Contact",
		name,
		["first_name", "last_name", "designation", "mobile_no", "phone", "email_id"],
		as_dict=True,
	)
	if not contact:
		return None
	return {
		"name": " ".join(p for p in (contact.first_name, contact.last_name) if p) or None,
		"designation": contact.designation or None,
		"mobile_no": contact.mobile_no or row.mobile_no or None,
		"phone": contact.phone or None,
		"email": contact.email_id or row.email_id or None,
	}


def _address(row) -> dict | None:
	fields = ["address_line1", "address_line2", "city", "state", "pincode", "country"]
	address = None
	if row.customer_primary_address:
		address = frappe.db.get_value(
			"Address", {"name": row.customer_primary_address, "disabled": 0}, fields, as_dict=True
		)
	if not address:
		table = frappe.qb.DocType("Address")
		link = frappe.qb.DocType("Dynamic Link")
		found = (
			frappe.qb.from_(link)
			.join(table)
			.on(table.name == link.parent)
			.select(*[table[f] for f in fields])
			.where(
				(link.parenttype == "Address")
				& (link.link_doctype == "Customer")
				& (link.link_name == row.name)
				& (table.disabled == 0)
			)
			.orderby(table.creation, order=Order.asc)
			.limit(1)
			.run(as_dict=True)
		)
		address = found[0] if found else None
	if not address:
		return None

	street = short_address(address.address_line1, address.address_line2)
	place = " ".join(p for p in (address.city, address.pincode) if p)
	return {
		**{f: address.get(f) or None for f in fields},
		"one_line": ", ".join(p for p in (street, place) if p) or None,
	}


def _payment_terms(template: str | None) -> dict | None:
	if not template:
		return None
	days = frappe.db.get_all(
		"Payment Terms Template Detail",
		filters={"parent": template, "parenttype": "Payment Terms Template"},
		pluck="credit_days",
	)
	return {"template": template, "credit_days": max((int(d or 0) for d in days), default=None)}


def _sales_team(customer: str, context: RepContext) -> list[dict]:
	rows = frappe.db.get_all(
		"Sales Team",
		filters={"parent": customer, "parenttype": "Customer"},
		fields=["sales_person", "allocated_percentage"],
		order_by="idx asc",
	)
	names = [r.sales_person for r in rows if r.sales_person]
	if not names:
		return []

	people = {
		p.name: p
		for p in frappe.db.get_all(
			"Sales Person",
			filters={"name": ["in", names]},
			fields=["name", "employee", "parent_sales_person"],
		)
	}
	parents = {p.parent_sales_person for p in people.values() if p.parent_sales_person} - set(names)
	parent_rows = {
		p.name: p
		for p in frappe.db.get_all(
			"Sales Person",
			filters={"name": ["in", list(parents) or [""]]},
			fields=["name", "employee", "parent_sales_person"],
		)
	}
	managers = [n for n in sorted(parents) if parent_rows.get(n) and parent_rows[n].parent_sales_person]

	employees = [p.employee for p in (*people.values(), *parent_rows.values()) if p.employee]
	phones = dict(
		frappe.db.get_all(
			"Employee",
			filters={"name": ["in", employees or [""]]},
			fields=["name", "cell_number"],
			as_list=True,
		)
	)

	def entry(name, person, role, allocated):
		employee = person.employee if person else None
		return {
			"sales_person": name,
			"employee": employee,
			"mobile_no": phones.get(employee) or None,
			"role": role,
			"is_you": bool(context.sales_person) and name == context.sales_person,
			"allocated_percentage": float(allocated) if allocated is not None else None,
		}

	team = [
		entry(r.sales_person, people.get(r.sales_person), "Sales rep", r.allocated_percentage)
		for r in rows
		if r.sales_person
	]
	team += [entry(n, parent_rows[n], "Manager", None) for n in managers]
	return team


# ---------------------------------------------------------------- insights


def _insights(row, months: int, today: date) -> dict:
	monthly = _monthly_sales(row.name, months, today)
	gap, next_order, average_order = _order_rhythm(row.name, today)
	return {
		"monthly_sales": monthly,
		"sales_total": round(sum(m["amount"] for m in monthly), 2),
		"order_gap_days": gap,
		"next_order_expected": next_order,
		"average_order_value": average_order,
		"average_days_late": _average_days_late(row.name, today),
		"top_items": _top_items(row.name, first_day_months_back(today, months - 1)),
		"suggestions": _suggestions(row, today),
	}


def _monthly_sales(customer: str, months: int, today: date) -> list[dict]:
	keys = month_keys(today, months)
	start = first_day_months_back(today, months - 1)
	invoice = frappe.qb.DocType("Sales Invoice")
	rows = (
		frappe.qb.from_(invoice)
		.select(invoice.posting_date, Sum(invoice.base_grand_total))
		.where(
			(invoice.customer == customer)
			& (invoice.docstatus == 1)
			& (invoice.posting_date >= start)
			& (invoice.posting_date <= today)
		)
		.groupby(invoice.posting_date)
		.run()
	)
	totals = bucket_by_month(rows, keys)
	current = keys[-1]
	return [{"month": k, "amount": round(totals[k], 2), "partial": k == current} for k in keys]


def _order_rhythm(customer: str, today: date) -> tuple[int | None, str | None, float | None]:
	"""(order_gap_days, next_order_expected, average_order_value) over the last 12 months."""
	order = frappe.qb.DocType("Sales Order")
	rows = (
		frappe.qb.from_(order)
		.select(order.transaction_date, order.base_grand_total)
		.where(
			(order.customer == customer)
			& (order.docstatus == 1)
			& (order.transaction_date >= today - timedelta(days=LOOKBACK_DAYS))
		)
		.run()
	)
	if not rows:
		return None, None, None
	gap = average_gap_days(d for d, _ in rows)
	last = max(to_date(d) for d, _ in rows)
	next_order = str(last + timedelta(days=gap)) if gap is not None else None
	average = round(sum(float(t or 0) for _, t in rows) / len(rows), 2)
	return gap, next_order, average


def _average_days_late(customer: str, today: date) -> int | None:
	invoice = frappe.qb.DocType("Sales Invoice")
	paid = (
		frappe.qb.from_(invoice)
		.select(invoice.name, invoice.due_date)
		.where(
			(invoice.customer == customer)
			& (invoice.docstatus == 1)
			& (invoice.is_return == 0)
			& (invoice.outstanding_amount == 0)
			& (invoice.posting_date >= today - timedelta(days=LOOKBACK_DAYS))
		)
		.run()
	)
	if not paid:
		return None

	ple = frappe.qb.DocType("Payment Ledger Entry")
	last_paid = dict(
		frappe.qb.from_(ple)
		.select(ple.against_voucher_no, Max(ple.posting_date))
		.where(
			(ple.against_voucher_type == "Sales Invoice")
			& (ple.against_voucher_no.isin([name for name, _ in paid]))
			& (ple.voucher_no != ple.against_voucher_no)
			& (ple.delinked == 0)
		)
		.groupby(ple.against_voucher_no)
		.run()
	)
	return average_days_late((due, last_paid.get(name)) for name, due in paid)


def _top_items(customer: str, start: date) -> list[dict]:
	invoice = frappe.qb.DocType("Sales Invoice")
	line = frappe.qb.DocType("Sales Invoice Item")
	rows = (
		frappe.qb.from_(line)
		.join(invoice)
		.on(invoice.name == line.parent)
		.select(
			line.item_code,
			Max(line.item_name).as_("item_name"),
			Sum(line.qty).as_("qty"),
			Sum(line.base_net_amount).as_("amount"),
		)
		.where(
			(invoice.customer == customer)
			& (invoice.docstatus == 1)
			& (invoice.is_return == 0)
			& (invoice.posting_date >= start)
			& (line.parenttype == "Sales Invoice")
		)
		.groupby(line.item_code)
		.orderby(Sum(line.base_net_amount), order=Order.desc)
		.limit(3)
		.run(as_dict=True)
	)
	images = _item_images([r.item_code for r in rows])
	return [
		{
			"item_code": r.item_code,
			"item_name": r.item_name,
			"image": images.get(r.item_code),
			"qty": round(float(r.qty or 0), 3),
			"amount": round(float(r.amount or 0), 2),
		}
		for r in rows
	]


def _suggestions(row, today: date) -> list[dict]:
	invoice = frappe.qb.DocType("Sales Invoice")
	line = frappe.qb.DocType("Sales Invoice Item")
	item = frappe.qb.DocType("Item")

	def bought(where):
		return (
			frappe.qb.from_(line)
			.join(invoice)
			.on(invoice.name == line.parent)
			.join(item)
			.on(item.name == line.item_code)
			.where(
				(invoice.docstatus == 1)
				& (invoice.is_return == 0)
				& (line.parenttype == "Sales Invoice")
				& (item.disabled == 0)
				& (item.is_sales_item == 1)
				& where
			)
		)

	# Stopped: bought in 2+ different months of the last year, nothing in the last 60 days.
	rows = (
		bought(
			(invoice.customer == row.name) & (invoice.posting_date >= today - timedelta(days=LOOKBACK_DAYS))
		)
		.select(line.item_code, Max(line.item_name).as_("item_name"), invoice.posting_date)
		.groupby(line.item_code, invoice.posting_date)
		.run(as_dict=True)
	)
	by_item: dict[str, dict] = {}
	for r in rows:
		entry = by_item.setdefault(r.item_code, {"item_name": r.item_name, "months": set(), "last": None})
		day = to_date(r.posting_date)
		entry["months"].add(day.strftime("%Y-%m"))
		entry["last"] = max(entry["last"] or day, day)
	cutoff = today - timedelta(days=STOPPED_AFTER_DAYS)
	stopped = sorted(
		(
			{"item_code": code, "item_name": e["item_name"], "reason": "stopped", "last_bought": e["last"]}
			for code, e in by_item.items()
			if len(e["months"]) >= 2 and e["last"] < cutoff
		),
		key=lambda s: s["last_bought"],
		reverse=True,
	)[:MAX_SUGGESTIONS]

	suggestions = stopped
	if len(suggestions) < MAX_SUGGESTIONS and row.customer_group:
		own_line = frappe.qb.DocType("Sales Invoice Item").as_("own_line")
		own_invoice = frappe.qb.DocType("Sales Invoice").as_("own_invoice")
		ever_bought = (
			frappe.qb.from_(own_line)
			.join(own_invoice)
			.on(own_invoice.name == own_line.parent)
			.select(own_line.item_code)
			.where(
				(own_invoice.customer == row.name)
				& (own_invoice.docstatus == 1)
				& (own_line.parenttype == "Sales Invoice")
				& own_line.item_code.isnotnull()
			)
			.distinct()
		)
		customer = frappe.qb.DocType("Customer")
		peers = (
			frappe.qb.from_(customer)
			.select(customer.name)
			.where(
				(customer.customer_group == row.customer_group)
				& (customer.disabled == 0)
				& (customer.name != row.name)
			)
		)
		similar = (
			bought(
				invoice.customer.isin(peers)
				& (invoice.posting_date >= today - timedelta(days=SIMILAR_WINDOW_DAYS))
				& line.item_code.notin(ever_bought)
			)
			.select(line.item_code, Max(line.item_name).as_("item_name"))
			.groupby(line.item_code)
			.orderby(Sum(line.base_net_amount), order=Order.desc)
			.limit(MAX_SUGGESTIONS - len(suggestions))
			.run(as_dict=True)
		)
		suggestions += [
			{
				"item_code": r.item_code,
				"item_name": r.item_name,
				"reason": "similar_customers",
				"last_bought": None,
			}
			for r in similar
		]

	images = _item_images([s["item_code"] for s in suggestions])
	return [
		{
			"item_code": s["item_code"],
			"item_name": s["item_name"],
			"image": images.get(s["item_code"]),
			"reason": s["reason"],
			"last_bought": str(s["last_bought"]) if s["last_bought"] else None,
		}
		for s in suggestions
	]


def _item_images(codes: list[str]) -> dict[str, str | None]:
	if not codes:
		return {}
	return {
		name: image or None
		for name, image in frappe.db.get_all(
			"Item", filters={"name": ["in", codes]}, fields=["name", "image"], as_list=True
		)
	}
