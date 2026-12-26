"""Monthly sales targets, read from ERPNext's own Sales Person > Targets table.

Each target row is an amount for a fiscal year, optionally for one Item Group, optionally split
into months by a Monthly Distribution (percent per month). Without a distribution the year is
split evenly (1/12 per month).

A person's monthly total is the sum of rows without an item group if there are any; otherwise
the sum of their item-group rows. Item-group rows also give the per-group targets.
"""

from datetime import date

import frappe

MONTH_NAMES = [
	"January",
	"February",
	"March",
	"April",
	"May",
	"June",
	"July",
	"August",
	"September",
	"October",
	"November",
	"December",
]


def fiscal_years_covering(days: list[date]) -> dict[date, str]:
	"""Fiscal Year name for each date (dates outside any fiscal year are left out)."""
	years = frappe.db.get_all(
		"Fiscal Year",
		filters={"disabled": 0},
		fields=["name", "year_start_date", "year_end_date"],
		order_by="year_start_date desc",
	)
	found = {}
	for day in days:
		for year in years:
			if frappe.utils.getdate(year.year_start_date) <= day <= frappe.utils.getdate(year.year_end_date):
				found[day] = year.name
				break
	return found


def month_share(distribution: dict[str, float] | None, month: int) -> float:
	"""Fraction of a yearly target that falls in `month` (1-12)."""
	if not distribution:
		return 1 / 12
	return float(distribution.get(MONTH_NAMES[month - 1], 0)) / 100


def combine(rows: list[dict], month: int, distributions: dict[str, dict[str, float]]) -> dict:
	"""{"total": amount or None, "groups": {item_group: amount}} from one person's target rows."""
	total_rows, groups = 0.0, {}
	has_total_rows = False
	for row in rows:
		amount = float(row["target_amount"] or 0) * month_share(
			distributions.get(row["distribution_id"]), month
		)
		if row["item_group"]:
			groups[row["item_group"]] = groups.get(row["item_group"], 0.0) + amount
		else:
			has_total_rows = True
			total_rows += amount
	if has_total_rows:
		total = total_rows
	elif groups:
		total = sum(groups.values())
	else:
		total = None
	return {
		"total": round(total, 2) if total is not None else None,
		"groups": {g: round(a, 2) for g, a in groups.items()},
	}


def monthly_targets(sales_persons: list[str], months: list[date]) -> dict[tuple[str, date], dict]:
	"""Targets for every (person, month start) pair, in three queries."""
	if not sales_persons or not months:
		return {}
	fiscal = fiscal_years_covering(months)
	rows = frappe.db.get_all(
		"Target Detail",
		filters={
			"parenttype": "Sales Person",
			"parent": ["in", sales_persons],
			"fiscal_year": ["in", list(set(fiscal.values())) or [""]],
		},
		fields=["parent", "fiscal_year", "item_group", "target_amount", "distribution_id"],
	)
	distribution_ids = list({r.distribution_id for r in rows if r.distribution_id})
	distributions: dict[str, dict[str, float]] = {}
	for d in frappe.db.get_all(
		"Monthly Distribution Percentage",
		filters={"parent": ["in", distribution_ids or [""]]},
		fields=["parent", "month", "percentage_allocation"],
	):
		distributions.setdefault(d.parent, {})[d.month] = float(d.percentage_allocation or 0)

	result = {}
	for person in sales_persons:
		for month_first in months:
			year = fiscal.get(month_first)
			mine = [r for r in rows if r.parent == person and r.fiscal_year == year] if year else []
			result[(person, month_first)] = combine(mine, month_first.month, distributions)
	return result


def monthly_target(sales_person: str, month_first: date) -> dict:
	return monthly_targets([sales_person], [month_first])[(sales_person, month_first)]
