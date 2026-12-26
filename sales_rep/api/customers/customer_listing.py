"""Customer endpoints for the Sales Rep app.

    GET /api/method/sales_rep.api.customers.customer_listing.get_customers
    (old path sales_rep.api.customer.get_customers still works)
        page, page_size (1-50, default 20), search,
        sort (name | recent | overdue = highest overdue amount first),
        sales_person (optional):
            omitted  -> all customers
            <name>   -> customers whose Sales Team includes that Sales Person
            me       -> customers of the signed-in rep's own Sales Person
        overdue (optional, 1/0): only customers with an overdue Sales Invoice.
            Combines with sales_person, e.g. sales_person=me&overdue=1.

    Each row: customer details plus overdue_amount, overdue_days, last_order_date,
    days_since_last_order and orders_last_30_days (definitions below).

Authenticated with:  Authorization: Bearer <token from sales_rep.api.auth.login>

Figure definitions:
Per-customer sales figures for the list: overdue, last order, recent order count.

Definitions (kept in one place so the app and the tests agree):

* Overdue invoice: submitted Sales Invoice (docstatus 1) with outstanding_amount > 0
  and due_date before today.
  - overdue_amount: sum of those invoices' outstanding_amount.
  - overdue_days:   days since the oldest overdue invoice's due date.
* Order: submitted Sales Order (docstatus 1).
  - last_order_date / days_since_last_order: latest transaction_date.
  - orders_last_30_days: orders with transaction_date on or after today - 30 days.
"""

from datetime import date

import frappe
from frappe import _
from frappe.query_builder import Order
from frappe.query_builder.functions import Coalesce, Count, Max, Min, Sum
from pypika.terms import Case

from sales_rep.utils.dates import days_since, order_window_start, to_date
from sales_rep.utils.pagination import PageRequest, build_pagination, parse_page_request
from sales_rep.utils.rep import RepContext, require_sales_rep
from sales_rep.utils.text import clean_search, like_pattern, parse_flag, short_address

# ---------------------------------------------------------------- endpoint

ME = "me"
SORTS = ("name", "recent", "overdue")


@frappe.whitelist(methods=["GET"])
def get_customers(page=None, page_size=None, search=None, sort=None, sales_person=None, overdue=None) -> dict:
	"""A short, paginated customer list: all customers, or one Sales Person's."""
	context = require_sales_rep()

	try:
		page_request = parse_page_request(page, page_size)
		overdue_only = parse_flag(overdue, "overdue")
	except ValueError as error:
		frappe.throw(_(str(error)), frappe.ValidationError)

	sort = (sort or "name").strip().lower()
	if sort not in SORTS:
		frappe.throw(_("sort must be one of: {0}").format(", ".join(SORTS)), frappe.ValidationError)

	filter_person, warning = _resolve_sales_person(sales_person, context)
	if warning:
		return {
			"data": [],
			"pagination": build_pagination(page_request, 0),
			"filters": {"sales_person": None, "overdue": overdue_only},
			"warning": warning,
		}

	rows, total = list_customers(
		page_request,
		search=clean_search(search),
		sort=sort,
		sales_person=filter_person,
		overdue_only=overdue_only,
	)

	response = {
		"data": rows,
		"pagination": build_pagination(page_request, total),
		"filters": {"sales_person": filter_person, "overdue": overdue_only},
	}
	return response


def _resolve_sales_person(value, context: RepContext) -> tuple[str | None, str | None]:
	"""Return (sales person to filter by or None for all, warning or None)."""
	value = (value or "").strip()
	if not value:
		return None, None

	if value.lower() == ME:
		if not context.is_linked:
			return None, _("Sales Rep is not linked to a Sales Person")
		return context.sales_person, None

	if not frappe.db.exists("Sales Person", value):
		frappe.throw(_("Sales Person {0} does not exist").format(value), frappe.ValidationError)
	return value, None


# ---------------------------------------------------------------- list query


def _base_query(sales_person: str | None, search: str | None, overdue_only: bool, today):
	customer = frappe.qb.DocType("Customer")
	address = frappe.qb.DocType("Address")
	sales_team = frappe.qb.DocType("Sales Team")

	query = (
		frappe.qb.from_(customer)
		.left_join(address)
		.on((address.name == customer.customer_primary_address) & (address.disabled == 0))
		.where(customer.disabled == 0)
	)

	if sales_person:
		assigned = (
			frappe.qb.from_(sales_team)
			.select(sales_team.parent)
			.where((sales_team.parenttype == "Customer") & (sales_team.sales_person == sales_person))
		)
		query = query.where(customer.name.isin(assigned))

	if overdue_only:
		query = query.where(customer.name.isin(overdue_customers_subquery(today)))

	if search:
		pattern = like_pattern(search)
		query = query.where(
			customer.customer_name.like(pattern)
			| customer.name.like(pattern)
			| customer.mobile_no.like(pattern)
		)

	return query, customer, address


def list_customers(
	page: PageRequest,
	search: str | None = None,
	sort: str = "name",
	sales_person: str | None = None,
	overdue_only: bool = False,
	today=None,
) -> tuple[list[dict], int]:
	"""Return (rows, total) for one page of customers.

	Filters combine (AND): all enabled customers by default; `sales_person` keeps
	those whose Sales Team includes that Sales Person; `overdue_only` keeps those
	with at least one overdue Sales Invoice.
	"""
	if sort not in SORTS:
		raise ValueError(f"sort must be one of: {', '.join(SORTS)}")
	today = to_date(today) or frappe.utils.getdate()

	query, customer, address = _base_query(sales_person, search, overdue_only, today)

	total = query.select(Count(customer.name)).run()[0][0]
	if not total or page.offset >= total:
		return [], total

	if sort == "recent":
		query = query.orderby(customer.modified, order=Order.desc)
	elif sort == "overdue":
		totals = overdue_totals_subquery(today)
		query = query.left_join(totals).on(totals.customer == customer.name)
		query = query.orderby(Coalesce(totals.overdue_amount, 0), order=Order.desc)
	else:
		query = query.orderby(customer.customer_name, order=Order.asc)

	records = (
		query.select(
			customer.name.as_("customer"),
			customer.customer_name,
			customer.mobile_no,
			customer.territory,
			customer.image,
			address.address_line1,
			address.address_line2,
			address.city,
			address.pincode,
		)
		.orderby(customer.name, order=Order.asc)  # stable tie-break: pages never repeat rows
		.limit(page.page_size)
		.offset(page.offset)
		.run(as_dict=True)
	)

	_fill_missing_addresses(records)
	stats = fetch_stats([r["customer"] for r in records], today)
	return [_to_row(record, stats.get(record["customer"], {}), today) for record in records], total


def _fill_missing_addresses(records: list[dict]) -> None:
	"""For customers without a primary address, use their first linked active Address."""
	missing = [r["customer"] for r in records if not r.get("address_line1")]
	if not missing:
		return

	address = frappe.qb.DocType("Address")
	link = frappe.qb.DocType("Dynamic Link")
	linked = (
		frappe.qb.from_(link)
		.join(address)
		.on(address.name == link.parent)
		.select(
			link.link_name.as_("customer"),
			address.address_line1,
			address.address_line2,
			address.city,
			address.pincode,
		)
		.where(
			(link.parenttype == "Address")
			& (link.link_doctype == "Customer")
			& (link.link_name.isin(missing))
			& (address.disabled == 0)
		)
		.orderby(address.creation, order=Order.asc)
		.run(as_dict=True)
	)

	first_by_customer: dict[str, dict] = {}
	for row in linked:
		first_by_customer.setdefault(row["customer"], row)

	for record in records:
		fallback = first_by_customer.get(record["customer"])
		if fallback and not record.get("address_line1"):
			for key in ("address_line1", "address_line2", "city", "pincode"):
				record[key] = fallback.get(key)


def _to_row(record: dict, stats: dict, today) -> dict:
	"""The exact list-row shape: customer details plus sales figures, nothing else."""
	last_order = to_date(stats.get("last_order_date"))
	return {
		"customer": record["customer"],
		"customer_name": record.get("customer_name"),
		"mobile_no": record.get("mobile_no") or None,
		"territory": record.get("territory") or None,
		"address": short_address(record.get("address_line1"), record.get("address_line2")),
		"city": record.get("city") or None,
		"pincode": record.get("pincode") or None,
		"image": record.get("image") or None,
		"overdue_amount": round(float(stats.get("overdue_amount") or 0), 2),
		"overdue_days": days_since(stats.get("oldest_due_date"), today) or 0,
		"last_order_date": last_order.isoformat() if last_order else None,
		"days_since_last_order": days_since(last_order, today),
		"orders_last_30_days": stats.get("orders_last_30_days", 0),
	}


# ---------------------------------------------------------------- figures (overdue, orders)


def overdue_invoices(today: date):
	"""Base query over overdue Sales Invoices (no SELECT yet)."""
	invoice = frappe.qb.DocType("Sales Invoice")
	query = frappe.qb.from_(invoice).where(
		(invoice.docstatus == 1) & (invoice.outstanding_amount > 0) & (invoice.due_date < today)
	)
	return query, invoice


def overdue_customers_subquery(today: date):
	"""SELECT customer FROM overdue invoices: used for the `overdue=1` filter."""
	query, invoice = overdue_invoices(today)
	return query.select(invoice.customer).distinct()


def overdue_totals_subquery(today: date):
	"""customer, overdue_amount per customer: joined in for `sort=overdue`."""
	query, invoice = overdue_invoices(today)
	return query.select(invoice.customer, Sum(invoice.outstanding_amount).as_("overdue_amount")).groupby(
		invoice.customer
	)


def fetch_stats(customers: list[str], today: date) -> dict[str, dict]:
	"""Figures for one page of customers, in two grouped queries.

	Returns {customer: {overdue_amount, oldest_due_date, last_order_date, orders_last_30_days}}.
	Customers with no invoices or orders are simply absent.
	"""
	if not customers:
		return {}

	stats: dict[str, dict] = {}

	query, invoice = overdue_invoices(today)
	for row in (
		query.select(
			invoice.customer,
			Sum(invoice.outstanding_amount).as_("overdue_amount"),
			Min(invoice.due_date).as_("oldest_due_date"),
		)
		.where(invoice.customer.isin(customers))
		.groupby(invoice.customer)
		.run(as_dict=True)
	):
		stats.setdefault(row["customer"], {}).update(
			overdue_amount=row["overdue_amount"], oldest_due_date=row["oldest_due_date"]
		)

	order = frappe.qb.DocType("Sales Order")
	window_start = order_window_start(today)
	recent = Sum(Case().when(order.transaction_date >= window_start, 1).else_(0))
	for row in (
		frappe.qb.from_(order)
		.select(
			order.customer,
			Max(order.transaction_date).as_("last_order_date"),
			recent.as_("orders_last_30_days"),
		)
		.where((order.docstatus == 1) & (order.customer.isin(customers)))
		.groupby(order.customer)
		.run(as_dict=True)
	):
		stats.setdefault(row["customer"], {}).update(
			last_order_date=row["last_order_date"],
			orders_last_30_days=int(row["orders_last_30_days"] or 0),
		)

	return stats
