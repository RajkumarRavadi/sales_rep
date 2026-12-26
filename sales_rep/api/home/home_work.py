"""Home > My work tab.

    GET /api/method/sales_rep.api.home.home_work.get_my_work

Response: {header, period, visits_by_day[], visit_conversion, average_order, customers, open_leads,
           receivables, days_worked, started_at, currency, warning?}

visits_by_day     checked-in visits on each of the last 6 days (Sundays skipped), oldest first.
visit_conversion  % of this month's visits where the rep also has an order for that customer that day.
average_order     this month's credited sales / number of orders.
customers         distinct customers visited this month / customers assigned to the rep.
open_leads        Leads owned by the user that are not Converted, Do Not Contact or Lost Quotation.
receivables       unpaid invoices of the rep's customers: total, overdue, not_due.
days_worked       days with an HRMS check-in (if HRMS is installed and used) or a visit check-in.
started_at        today's first HRMS check-in, or first visit check-in; null if none yet.
"""

import frappe

from sales_rep.api.home.header import company_currency, home_header
from sales_rep.utils.dates import month_start, recent_working_days
from sales_rep.utils.rep import require_linked_rep
from sales_rep.utils.sales import assigned_customer_count, order_stats, receivables
from sales_rep.utils.visits import days_worked, done_visits, first_check_in

CLOSED_LEAD_STATUSES = ("Converted", "Do Not Contact", "Lost Quotation")


@frappe.whitelist(methods=["GET"])
def get_my_work() -> dict:
	context, warning = require_linked_rep()
	today = frappe.utils.getdate()
	header = home_header(context, today)
	start = month_start(today)
	period = {"from": str(start), "to": str(today)}
	if warning:
		return {"header": header, "warning": warning, "period": period, "visits_by_day": []}

	person = context.sales_person
	days = recent_working_days(today)
	visits = done_visits(person, min(days[0], start), today)
	per_day = {day: 0 for day in days}
	for _customer, day in visits:
		if day in per_day:
			per_day[day] += 1

	month_visits = [(c, d) for c, d in visits if d >= start]
	orders, sold = order_stats(person, start, today)
	ordered = _ordered_customer_days(person, start, today)
	converted = sum(1 for visit in month_visits if visit in ordered)
	started = first_check_in(person, context.employee, today)

	return {
		"header": header,
		"period": period,
		"visits_by_day": [{"date": str(day), "visits": count} for day, count in per_day.items()],
		"visit_conversion": round(converted / len(month_visits) * 100) if month_visits else None,
		"average_order": round(sold / orders, 2) if orders else None,
		"customers": {
			"visited": len({c for c, _d in month_visits}),
			"assigned": assigned_customer_count(person),
		},
		"open_leads": frappe.db.count(
			"Lead", {"lead_owner": context.user, "status": ["not in", CLOSED_LEAD_STATUSES]}
		),
		"receivables": receivables(person, today),
		"days_worked": days_worked(person, context.employee, start, today),
		"started_at": str(started) if started else None,
		"currency": company_currency(),
	}


def _ordered_customer_days(person: str, start, end) -> set[tuple[str, object]]:
	"""(customer, day) pairs with a submitted order credited to the rep."""
	team = frappe.qb.DocType("Sales Team")
	order = frappe.qb.DocType("Sales Order")
	rows = (
		frappe.qb.from_(team)
		.join(order)
		.on(order.name == team.parent)
		.select(order.customer, order.transaction_date)
		.where(
			(team.parenttype == "Sales Order")
			& (team.sales_person == person)
			& (order.docstatus == 1)
			& (order.transaction_date >= start)
			& (order.transaction_date <= end)
		)
		.distinct()
		.run()
	)
	return {(customer, frappe.utils.getdate(day)) for customer, day in rows}
