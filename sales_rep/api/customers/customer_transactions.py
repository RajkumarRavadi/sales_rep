"""Customer detail screen: the Transactions tab (orders or invoices), paginated.

    GET /api/method/sales_rep.api.customers.customer_transactions.get_customer_transactions
        customer   (required)  Customer ID
        type       (optional)  orders (default) | invoices
        page       (optional)  1-based, default 1
        page_size  (optional)  1-50, default 20
        status     (optional)  filter on app_status:
                               orders:   placed | partly_delivered | delivered | on_hold | closed
                               invoices: overdue | due | paid | return

Response: {type, summary, data, pagination, currency}. Only submitted documents (docstatus 1),
newest first, name descending as a stable tie-break. The summary covers all of the customer's
documents of that type and is the same on every page.

orders summary    amount_since = sum of base_grand_total from `since` (first day of the month
                  three months back); to_deliver = per_delivered < 100 and not Closed/Completed/On Hold.
invoices summary  overdue and next_due (same as the overview's About tab), outstanding_total.
app_status        see sales_rep/utils/transaction_status.py.
"""

from datetime import date

import frappe
from frappe import _
from frappe.query_builder import Order
from frappe.query_builder.functions import Count, Sum
from pypika.terms import Criterion

from sales_rep.api.customers.customer_details import overdue_and_next_due
from sales_rep.utils.customer import company_currency, default_company, get_customer_or_404
from sales_rep.utils.dates import first_day_months_back, to_date
from sales_rep.utils.pagination import PageRequest, build_pagination, parse_page_request
from sales_rep.utils.rep import require_sales_rep
from sales_rep.utils.transaction_status import (
	INVOICE_STATUSES,
	ORDER_STATUSES,
	invoice_app_status,
	order_app_status,
)

TYPES = ("orders", "invoices")
SUMMARY_MONTHS_BACK = 3
OPEN_ORDER_EXCLUDED = ("Closed", "Completed", "On Hold")

# ---------------------------------------------------------------- endpoint


@frappe.whitelist(methods=["GET"])
def get_customer_transactions(customer=None, type=None, page=None, page_size=None, status=None) -> dict:
	"""One page of a customer's orders or invoices, plus a summary."""
	require_sales_rep()

	kind = (type or "orders").strip().lower()
	if kind not in TYPES:
		frappe.throw(_("type must be one of: {0}").format(", ".join(TYPES)), frappe.ValidationError)

	try:
		page_request = parse_page_request(page, page_size)
	except ValueError as error:
		frappe.throw(_(str(error)), frappe.ValidationError)

	allowed = ORDER_STATUSES if kind == "orders" else INVOICE_STATUSES
	status = (status or "").strip().lower() or None
	if status and status not in allowed:
		frappe.throw(
			_("status for {0} must be one of: {1}").format(kind, ", ".join(allowed)), frappe.ValidationError
		)

	row = get_customer_or_404(customer)
	today = frappe.utils.getdate()

	if kind == "orders":
		summary = _orders_summary(row.name, today)
		data, total = _orders_page(row.name, page_request, status)
	else:
		summary = _invoices_summary(row.name, today)
		data, total = _invoices_page(row.name, page_request, status, today)

	return {
		"type": kind,
		"summary": summary,
		"data": data,
		"pagination": build_pagination(page_request, total),
		"currency": company_currency(default_company()),
	}


def _page(query, table, date_field, page: PageRequest, fields):
	"""(rows, total) for a filtered query: count first, then the newest-first page."""
	total = query.select(Count(table.name)).run()[0][0]
	if not total or page.offset >= total:
		return [], total
	rows = (
		query.select(*fields)
		.orderby(table[date_field], order=Order.desc)
		.orderby(table.name, order=Order.desc)
		.limit(page.page_size)
		.offset(page.offset)
		.run(as_dict=True)
	)
	return rows, total


# ---------------------------------------------------------------- orders


def _orders_summary(customer: str, today: date) -> dict:
	order = frappe.qb.DocType("Sales Order")
	since = first_day_months_back(today, SUMMARY_MONTHS_BACK)
	amount = (
		frappe.qb.from_(order)
		.select(Sum(order.base_grand_total))
		.where((order.customer == customer) & (order.docstatus == 1) & (order.transaction_date >= since))
		.run()[0][0]
	)
	to_deliver = (
		frappe.qb.from_(order)
		.select(Count(order.name))
		.where(
			(order.customer == customer)
			& (order.docstatus == 1)
			& (order.per_delivered < 100)
			& order.status.notin(OPEN_ORDER_EXCLUDED)
		)
		.run()[0][0]
	)
	return {
		"amount_since": round(float(amount or 0), 2),
		"since": str(since),
		"to_deliver": int(to_deliver or 0),
	}


def _order_status_filter(order, status: str):
	"""SQL condition matching order_app_status(status, per_delivered) == status."""
	delivered = (order.per_delivered >= 100) | (order.status == "Completed")
	not_delivered = (order.per_delivered < 100) & (order.status != "Completed")
	return {
		"delivered": delivered,
		"on_hold": not_delivered & (order.status == "On Hold"),
		"closed": not_delivered & (order.status == "Closed"),
		"partly_delivered": not_delivered
		& order.status.notin(("On Hold", "Closed"))
		& (order.per_delivered > 0),
		"placed": not_delivered & order.status.notin(("On Hold", "Closed")) & (order.per_delivered <= 0),
	}[status]


def _orders_page(customer: str, page: PageRequest, status: str | None) -> tuple[list[dict], int]:
	order = frappe.qb.DocType("Sales Order")
	conditions = [order.customer == customer, order.docstatus == 1]
	if status:
		conditions.append(_order_status_filter(order, status))
	query = frappe.qb.from_(order).where(Criterion.all(conditions))
	rows, total = _page(
		query,
		order,
		"transaction_date",
		page,
		[
			order.name,
			order.transaction_date,
			order.delivery_date,
			order.base_grand_total,
			order.per_delivered,
			order.per_billed,
			order.status,
		],
	)
	counts = _line_counts("Sales Order Item", [r.name for r in rows])
	return [_order_row(r, counts.get(r.name, 0)) for r in rows], total


def _order_row(r, items_count: int) -> dict:
	return {
		"name": r.name,
		"transaction_date": str(to_date(r.transaction_date)) if r.transaction_date else None,
		"delivery_date": str(to_date(r.delivery_date)) if r.delivery_date else None,
		"grand_total": round(float(r.base_grand_total or 0), 2),
		"items_count": items_count,
		"per_delivered": round(float(r.per_delivered or 0), 2),
		"per_billed": round(float(r.per_billed or 0), 2),
		"status": r.status,
		"app_status": order_app_status(r.status, r.per_delivered),
	}


# ---------------------------------------------------------------- invoices


def _invoices_summary(customer: str, today: date) -> dict:
	overdue, next_due = overdue_and_next_due(customer, today)
	invoice = frappe.qb.DocType("Sales Invoice")
	outstanding = (
		frappe.qb.from_(invoice)
		.select(Sum(invoice.outstanding_amount))
		.where((invoice.customer == customer) & (invoice.docstatus == 1))
		.run()[0][0]
	)
	return {
		"overdue": overdue,
		"next_due": next_due,
		"outstanding_total": round(float(outstanding or 0), 2),
	}


def _invoice_status_filter(invoice, status: str, today: date):
	"""SQL condition matching invoice_app_status(...) == status."""
	normal = invoice.is_return == 0
	return {
		"return": invoice.is_return == 1,
		"paid": normal & (invoice.outstanding_amount <= 0),
		"overdue": normal & (invoice.outstanding_amount > 0) & (invoice.due_date < today),
		"due": normal
		& (invoice.outstanding_amount > 0)
		& ((invoice.due_date >= today) | invoice.due_date.isnull()),
	}[status]


def _invoices_page(
	customer: str, page: PageRequest, status: str | None, today: date
) -> tuple[list[dict], int]:
	invoice = frappe.qb.DocType("Sales Invoice")
	conditions = [invoice.customer == customer, invoice.docstatus == 1]
	if status:
		conditions.append(_invoice_status_filter(invoice, status, today))
	query = frappe.qb.from_(invoice).where(Criterion.all(conditions))
	rows, total = _page(
		query,
		invoice,
		"posting_date",
		page,
		[
			invoice.name,
			invoice.posting_date,
			invoice.due_date,
			invoice.base_grand_total,
			invoice.outstanding_amount,
			invoice.is_return,
			invoice.status,
		],
	)
	return [_invoice_row(r, today) for r in rows], total


def _invoice_row(r, today: date) -> dict:
	app_status, days_late = invoice_app_status(r.is_return, r.outstanding_amount, r.due_date, today)
	return {
		"name": r.name,
		"posting_date": str(to_date(r.posting_date)) if r.posting_date else None,
		"due_date": str(to_date(r.due_date)) if r.due_date else None,
		"grand_total": round(float(r.base_grand_total or 0), 2),
		"outstanding_amount": round(float(r.outstanding_amount or 0), 2),
		"is_return": bool(r.is_return),
		"status": r.status,
		"app_status": app_status,
		"days_late": days_late,
	}


# ---------------------------------------------------------------- shared


def _line_counts(child_doctype: str, parents: list[str]) -> dict[str, int]:
	"""Number of item rows per parent document, in one grouped query."""
	if not parents:
		return {}
	line = frappe.qb.DocType(child_doctype)
	return dict(
		frappe.qb.from_(line)
		.select(line.parent, Count(line.name))
		.where(line.parent.isin(parents))
		.groupby(line.parent)
		.run()
	)
