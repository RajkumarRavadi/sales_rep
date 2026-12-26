"""Per-customer sales figures for the list: overdue, last order, recent order count.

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
from frappe.query_builder.functions import Max, Min, Sum
from pypika.terms import Case

from sales_rep.utils.dates import order_window_start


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
