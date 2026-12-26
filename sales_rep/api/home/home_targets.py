"""Home > Targets tab.

    GET /api/method/sales_rep.api.home.home_targets.get_targets

Response: {header, month, sold, target, still_to_sell, per_day_needed, plan_to_date, status,
           groups[], visits, new_customers, currency, warning?}

groups          one per item-group row of the rep's targets: target, sold (sub-groups count), to_go.
per_day_needed  still_to_sell spread over the days left after today (at least 1).
visits          checked-in visits this month vs "Visits per month" on the Sales Person.
new_customers   assigned customers created this month vs "New customers per month".
"""

import frappe

from sales_rep.api.home.header import company_currency, goals, home_header, plan_status
from sales_rep.utils.dates import month_progress, month_start
from sales_rep.utils.rep import require_linked_rep
from sales_rep.utils.sales import new_customer_count, order_stats, roll_up, sold_by_item_group
from sales_rep.utils.targets import monthly_target
from sales_rep.utils.visits import done_visits


@frappe.whitelist(methods=["GET"])
def get_targets() -> dict:
	context, warning = require_linked_rep()
	today = frappe.utils.getdate()
	header = home_header(context, today)
	if warning:
		return {"header": header, "warning": warning, "groups": []}

	person = context.sales_person
	start = month_start(today)
	_orders, sold = order_stats(person, start, today)
	target = monthly_target(person, start)
	total = target["total"]
	plan, status = plan_status(sold, total, today)
	still = max((total or 0) - sold, 0) if total else None
	days_left = month_progress(today)["days_left"]
	goal = goals(person)

	group_targets = target["groups"]
	sold_groups = roll_up(sold_by_item_group(person, start, today), list(group_targets))
	images = dict(
		frappe.db.get_all(
			"Item Group",
			filters={"name": ["in", list(group_targets) or [""]]},
			fields=["name", "image"],
			as_list=True,
		)
	)

	return {
		"header": header,
		"month": start.strftime("%Y-%m"),
		"sold": round(sold, 2),
		"target": total,
		"still_to_sell": round(still, 2) if still is not None else None,
		"per_day_needed": round(still / max(days_left, 1), 2) if still else (0 if still == 0 else None),
		"plan_to_date": plan,
		"status": status,
		"groups": [
			{
				"item_group": group,
				"image": images.get(group) or None,
				"target": amount,
				"sold": round(sold_groups[group], 2),
				"to_go": round(max(amount - sold_groups[group], 0), 2),
			}
			for group, amount in sorted(group_targets.items(), key=lambda g: -g[1])
		],
		"visits": {"done": len(done_visits(person, start, today)), "target": goal["visit_target"]},
		"new_customers": {
			"count": new_customer_count(person, start, today),
			"target": goal["new_customer_target"],
		},
		"currency": company_currency(),
	}
