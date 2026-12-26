"""Sales Rep Visit queries: a visit counts as done once it has a check-in time."""

from datetime import date, datetime, time

import frappe
from frappe.query_builder import Order
from frappe.query_builder.functions import Count, Min

from sales_rep.utils.dates import to_date


def _range(start: date, end: date) -> tuple[datetime, datetime]:
	return datetime.combine(start, time.min), datetime.combine(end, time.max)


def done_visits(sales_person: str, start: date, end: date) -> list[tuple[str, date]]:
	"""(customer, day) of each checked-in visit in the period."""
	visit = frappe.qb.DocType("Sales Rep Visit")
	low, high = _range(start, end)
	rows = (
		frappe.qb.from_(visit)
		.select(visit.customer, visit.check_in)
		.where(
			(visit.sales_person == sales_person)
			& visit.check_in.isnotnull()
			& (visit.check_in >= low)
			& (visit.check_in <= high)
			& (visit.status != "Cancelled")
		)
		.run()
	)
	return [(customer, to_date(check_in)) for customer, check_in in rows]


def todays_plan(sales_person: str, now: datetime) -> dict:
	"""Next planned visit from now, and how many planned visits are left today."""
	visit = frappe.qb.DocType("Sales Rep Visit")
	low, high = _range(now.date(), now.date())
	open_today = (
		(visit.sales_person == sales_person)
		& (visit.status == "Planned")
		& visit.check_in.isnull()
		& (visit.planned_at >= low)
		& (visit.planned_at <= high)
	)
	left = frappe.qb.from_(visit).select(Count(visit.name)).where(open_today).run()[0][0]
	upcoming = (
		frappe.qb.from_(visit)
		.select(visit.name, visit.customer, visit.customer_name, visit.planned_at)
		.where(open_today)
		.orderby(visit.planned_at, order=Order.asc)
		.limit(1)
		.run(as_dict=True)
	)
	nxt = upcoming[0] if upcoming else None
	return {
		"visits_left_today": int(left or 0),
		"next_visit": {
			"visit": nxt.name,
			"customer": nxt.customer,
			"customer_name": nxt.customer_name,
			"planned_at": str(nxt.planned_at),
		}
		if nxt
		else None,
	}


def first_check_in(sales_person: str, employee: str | None, day: date) -> datetime | None:
	"""Start of the work day: HRMS Employee Checkin if HRMS is installed, else the first visit check-in."""
	low, high = _range(day, day)
	if employee and frappe.db.table_exists("Employee Checkin"):
		checkin = frappe.qb.DocType("Employee Checkin")
		first = (
			frappe.qb.from_(checkin)
			.select(Min(checkin.time))
			.where((checkin.employee == employee) & (checkin.time >= low) & (checkin.time <= high))
			.run()[0][0]
		)
		if first:
			return first
	visit = frappe.qb.DocType("Sales Rep Visit")
	return (
		frappe.qb.from_(visit)
		.select(Min(visit.check_in))
		.where((visit.sales_person == sales_person) & (visit.check_in >= low) & (visit.check_in <= high))
		.run()[0][0]
	)


def days_worked(sales_person: str, employee: str | None, start: date, end: date) -> int:
	"""Distinct days with an HRMS check-in (if installed and used), else with a visit check-in."""
	low, high = _range(start, end)
	if employee and frappe.db.table_exists("Employee Checkin"):
		rows = frappe.db.sql(
			"""select count(distinct date(`time`)) from `tabEmployee Checkin`
			where employee = %s and `time` between %s and %s""",
			(employee, low, high),
		)
		if rows and rows[0][0]:
			return int(rows[0][0])
	rows = frappe.db.sql(
		"""select count(distinct date(check_in)) from `tabSales Rep Visit`
		where sales_person = %s and check_in between %s and %s and status != 'Cancelled'""",
		(sales_person, low, high),
	)
	return int(rows[0][0] or 0) if rows else 0
