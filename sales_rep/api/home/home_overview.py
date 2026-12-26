"""Home > Overview tab.

    GET /api/method/sales_rep.api.home.home_overview.get_overview

Response: {header, sold, counters, today, suggestions, currency, warning?}

sold         this month's submitted Sales Orders credited to the rep (see utils/sales.py), the month's
             target (Sales Person > Targets), where the plan says they should be by today, ahead/behind.
counters     visits (checked-in Sales Rep Visits this month), orders, to_collect (unpaid invoices of the
             rep's customers), new_customers (assigned customers created this month) and its goal.
today        next planned visit and planned visits left today.
suggestions  up to 3: the item group falling furthest behind last month (same days, at least 10%
             down), then customers with no order for 30+ days, longest first.
"""

import frappe

from sales_rep.api.home.header import company_currency, goals, home_header, plan_status
from sales_rep.utils.dates import month_start, percent_change, same_days_last_month
from sales_rep.utils.rep import require_linked_rep
from sales_rep.utils.sales import (
	new_customer_count,
	order_stats,
	quiet_customers,
	receivables,
	roll_up,
	sold_by_item_group,
)
from sales_rep.utils.targets import monthly_target
from sales_rep.utils.visits import done_visits, todays_plan

QUIET_AFTER_DAYS = 30
FALLING_PERCENT = -10
MAX_SUGGESTIONS = 3


@frappe.whitelist(methods=["GET"])
def get_overview() -> dict:
	context, warning = require_linked_rep()
	today = frappe.utils.getdate()
	header = home_header(context, today)
	if warning:
		return {
			"header": header,
			"warning": warning,
			"sold": None,
			"counters": None,
			"today": None,
			"suggestions": [],
		}

	person = context.sales_person
	start = month_start(today)
	orders, sold = order_stats(person, start, today)
	target = monthly_target(person, start)
	plan, status = plan_status(sold, target["total"], today)
	goal = goals(person)

	return {
		"header": header,
		"sold": {
			"amount": round(sold, 2),
			"target": target["total"],
			"percent": round(sold / target["total"] * 100) if target["total"] else None,
			"plan_to_date": plan,
			"status": status,
		},
		"counters": {
			"visits": len(done_visits(person, start, today)),
			"orders": orders,
			"to_collect": receivables(person, today)["total"],
			"new_customers": new_customer_count(person, start, today),
			"new_customer_target": goal["new_customer_target"],
		},
		"today": todays_plan(person, frappe.utils.now_datetime()),
		"suggestions": _suggestions(person, today, list(target["groups"])),
		"currency": company_currency(),
	}


def _suggestions(person: str, today, target_groups: list[str]) -> list[dict]:
	suggestions = []
	now = sold_by_item_group(person, month_start(today), today)
	before_start, before_end = same_days_last_month(today)
	before = sold_by_item_group(person, before_start, before_end)
	groups = target_groups or sorted(set(now) | set(before))
	now_by, before_by = roll_up(now, groups), roll_up(before, groups)
	falling = [
		(change, group)
		for group in groups
		if (change := percent_change(now_by[group], before_by[group])) is not None
		and change <= FALLING_PERCENT
	]
	if falling:
		change, group = min(falling)
		suggestions.append(
			{
				"kind": "push_item_group",
				"item_group": group,
				"change": change,
				"compared_with": before_start.strftime("%Y-%m"),
			}
		)
	for quiet in quiet_customers(person, today, QUIET_AFTER_DAYS, MAX_SUGGESTIONS - len(suggestions)):
		suggestions.append({"kind": "visit_customer", **quiet})
	return suggestions
