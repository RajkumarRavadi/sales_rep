"""What a sales rep sold, and to whom. Shared by the Home and Results endpoints.

"Sold" = submitted Sales Orders (docstatus 1) by transaction_date, credited to a Sales Person
through the order's Sales Team rows: the order's `allocated_amount` for that person, or for
item lines `base_net_amount x allocated_percentage / 100`. This is how ERPNext's own
"Sales Person-wise Transaction Summary" credits sales, so the numbers match it.

Every function runs one grouped query. Dates are inclusive.
"""

from datetime import date

import frappe
from frappe.query_builder import Order
from frappe.query_builder.functions import Count, Max, Sum
from pypika.terms import Case

# ---------------------------------------------------------------- orders


def _credited_orders(sales_persons: list[str], start: date, end: date):
	"""Sales Team rows of submitted orders in the period, joined to their order (no SELECT yet)."""
	team = frappe.qb.DocType("Sales Team")
	order = frappe.qb.DocType("Sales Order")
	query = (
		frappe.qb.from_(team)
		.join(order)
		.on(order.name == team.parent)
		.where(
			(team.parenttype == "Sales Order")
			& team.sales_person.isin(sales_persons)
			& (order.docstatus == 1)
			& (order.transaction_date >= start)
			& (order.transaction_date <= end)
		)
	)
	return query, team, order


def sold_by_person(sales_persons: list[str], start: date, end: date) -> dict[str, float]:
	if not sales_persons:
		return {}
	query, team, _order = _credited_orders(sales_persons, start, end)
	rows = query.select(team.sales_person, Sum(team.allocated_amount)).groupby(team.sales_person).run()
	return {person: float(amount or 0) for person, amount in rows}


def order_stats(sales_person: str, start: date, end: date) -> tuple[int, float]:
	"""(number of orders, amount credited) in the period."""
	query, team, order = _credited_orders([sales_person], start, end)
	count, amount = query.select(Count(order.name).distinct(), Sum(team.allocated_amount)).run()[0]
	return int(count or 0), float(amount or 0)


def sold_by_day(sales_person: str, start: date, end: date) -> list[tuple[date, float]]:
	query, team, order = _credited_orders([sales_person], start, end)
	rows = (
		query.select(order.transaction_date, Sum(team.allocated_amount)).groupby(order.transaction_date).run()
	)
	return [(day, float(amount or 0)) for day, amount in rows]


def sold_by_customer(sales_person: str, start: date, end: date, limit: int = 10) -> list[dict]:
	query, team, order = _credited_orders([sales_person], start, end)
	rows = (
		query.select(
			order.customer,
			Max(order.customer_name).as_("customer_name"),
			Sum(team.allocated_amount).as_("amount"),
			Count(order.name).distinct().as_("orders"),
		)
		.groupby(order.customer)
		.orderby(Sum(team.allocated_amount), order=Order.desc)
		.limit(limit)
		.run(as_dict=True)
	)
	return [
		{
			"customer": r.customer,
			"customer_name": r.customer_name,
			"amount": round(float(r.amount or 0), 2),
			"orders": int(r.orders or 0),
		}
		for r in rows
	]


def _credited_lines(sales_person: str, start: date, end: date):
	query, team, order = _credited_orders([sales_person], start, end)
	line = frappe.qb.DocType("Sales Order Item")
	query = query.join(line).on((line.parent == order.name) & (line.parenttype == "Sales Order"))
	amount = Sum(line.base_net_amount * team.allocated_percentage / 100)
	return query, line, amount


def sold_by_item(sales_person: str, start: date, end: date) -> list[dict]:
	"""Every item sold in the period with its item group, biggest first."""
	query, line, amount = _credited_lines(sales_person, start, end)
	rows = (
		query.select(
			line.item_code,
			Max(line.item_name).as_("item_name"),
			Max(line.item_group).as_("item_group"),
			amount.as_("amount"),
		)
		.groupby(line.item_code)
		.orderby(amount, order=Order.desc)
		.run(as_dict=True)
	)
	return [
		{
			"item_code": r.item_code,
			"item_name": r.item_name,
			"item_group": r.item_group,
			"amount": float(r.amount or 0),
		}
		for r in rows
	]


def sold_by_item_group(sales_person: str, start: date, end: date) -> dict[str, float]:
	query, line, amount = _credited_lines(sales_person, start, end)
	rows = query.select(line.item_group, amount).groupby(line.item_group).run()
	return {group: float(total or 0) for group, total in rows if group}


# ---------------------------------------------------------------- item group tree


def item_group_bounds(groups) -> dict[str, tuple[int, int]]:
	"""lft/rgt of each Item Group, to test "is X inside group Y"."""
	groups = [g for g in set(groups) if g]
	if not groups:
		return {}
	return {
		name: (lft, rgt)
		for name, lft, rgt in frappe.db.get_all(
			"Item Group", filters={"name": ["in", groups]}, fields=["name", "lft", "rgt"], as_list=True
		)
	}


def roll_up(amounts: dict[str, float], into: list[str]) -> dict[str, float]:
	"""Adds each item group's amount into every group of `into` that contains it (sub-groups count)."""
	bounds = item_group_bounds([*amounts, *into])
	totals = dict.fromkeys(into, 0.0)
	for group, amount in amounts.items():
		inner = bounds.get(group)
		for target in into:
			outer = bounds.get(target)
			if group == target or (inner and outer and outer[0] <= inner[0] and inner[1] <= outer[1]):
				totals[target] += amount
	return totals


def in_group(item_group: str | None, group: str, bounds: dict[str, tuple[int, int]]) -> bool:
	if not item_group:
		return False
	if item_group == group:
		return True
	inner, outer = bounds.get(item_group), bounds.get(group)
	return bool(inner and outer and outer[0] <= inner[0] and inner[1] <= outer[1])


# ---------------------------------------------------------------- customers


def assigned_customers_query(sales_person: str):
	"""SELECT customer names whose Sales Team includes this Sales Person (enabled customers)."""
	team = frappe.qb.DocType("Sales Team").as_("assigned_team")
	customer = frappe.qb.DocType("Customer").as_("assigned_customer")
	return (
		frappe.qb.from_(team)
		.join(customer)
		.on(customer.name == team.parent)
		.select(team.parent)
		.where(
			(team.parenttype == "Customer") & (team.sales_person == sales_person) & (customer.disabled == 0)
		)
	)


def assigned_customer_count(sales_person: str) -> int:
	team = frappe.qb.DocType("Sales Team")
	customer = frappe.qb.DocType("Customer")
	return int(
		frappe.qb.from_(team)
		.join(customer)
		.on(customer.name == team.parent)
		.select(Count(team.parent).distinct())
		.where(
			(team.parenttype == "Customer") & (team.sales_person == sales_person) & (customer.disabled == 0)
		)
		.run()[0][0]
		or 0
	)


def new_customer_count(sales_person: str, start: date, end: date) -> int:
	"""Customers assigned to the rep that were created in the period."""
	customer = frappe.qb.DocType("Customer")
	return int(
		frappe.qb.from_(customer)
		.select(Count(customer.name))
		.where(
			customer.name.isin(assigned_customers_query(sales_person))
			& (customer.creation >= start)
			& (customer.creation < frappe.utils.add_days(end, 1))
		)
		.run()[0][0]
		or 0
	)


def receivables(sales_person: str, today: date) -> dict:
	"""Unpaid submitted invoices of the rep's customers: total, overdue and not yet due."""
	invoice = frappe.qb.DocType("Sales Invoice")
	total, overdue = (
		frappe.qb.from_(invoice)
		.select(
			Sum(invoice.outstanding_amount),
			Sum(Case().when(invoice.due_date < today, invoice.outstanding_amount).else_(0)),
		)
		.where(
			invoice.customer.isin(assigned_customers_query(sales_person))
			& (invoice.docstatus == 1)
			& (invoice.outstanding_amount > 0)
		)
		.run()[0]
	)
	total, overdue = float(total or 0), float(overdue or 0)
	return {"total": round(total, 2), "overdue": round(overdue, 2), "not_due": round(total - overdue, 2)}


def quiet_customers(sales_person: str, today: date, min_days: int, limit: int) -> list[dict]:
	"""The rep's customers who have gone longest without a submitted order (at least `min_days`)."""
	order = frappe.qb.DocType("Sales Order")
	customer = frappe.qb.DocType("Customer")
	last = (
		frappe.qb.from_(order)
		.select(order.customer, Max(order.transaction_date).as_("last_order"))
		.where((order.docstatus == 1) & order.customer.isin(assigned_customers_query(sales_person)))
		.groupby(order.customer)
	)
	rows = (
		frappe.qb.from_(customer)
		.left_join(last)
		.on(last.customer == customer.name)
		.select(customer.name, customer.customer_name, last.last_order)
		.where(customer.name.isin(assigned_customers_query(sales_person)))
		.run(as_dict=True)
	)
	quiet = []
	for r in rows:
		if not r.last_order:
			continue  # never ordered: a lead to work, not a customer gone quiet
		days = (today - frappe.utils.getdate(r.last_order)).days
		if days >= min_days:
			quiet.append({"customer": r.name, "customer_name": r.customer_name, "days": days})
	quiet.sort(key=lambda q: q["days"], reverse=True)
	return quiet[:limit]
