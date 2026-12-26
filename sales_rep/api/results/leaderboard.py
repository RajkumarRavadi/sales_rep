"""Results > Leaderboard: the rep's team for a month, ranked by % of each rep's own target.

    GET /api/method/sales_rep.api.results.leaderboard.get_leaderboard
        month  (optional)  YYYY-MM, default this month

Response: {month, team, rank, size, gap_to_next, rows[], currency, warning?}

team         the rep's parent Sales Person (a group, e.g. "Vijayawada team"); members are the enabled,
             non-group Sales People under it.
rows         rank, sales_person, sold, target, percent (null without a target), is_you.
             Ranked by percent (reps without a target after those with one), then by sold.
gap_to_next  how much more the rep needs to sell to pass the person one place above; null at the top.
"""

import frappe
from frappe import _

from sales_rep.api.home.header import company_currency
from sales_rep.utils.dates import month_end, parse_month
from sales_rep.utils.rep import require_linked_rep
from sales_rep.utils.sales import sold_by_person
from sales_rep.utils.targets import monthly_targets


@frappe.whitelist(methods=["GET"])
def get_leaderboard(month=None) -> dict:
	context, warning = require_linked_rep()
	today = frappe.utils.getdate()
	try:
		first = parse_month(month, today)
	except ValueError as error:
		frappe.throw(_(str(error)), frappe.ValidationError)
	if warning:
		return {"month": first.strftime("%Y-%m"), "warning": warning, "rows": []}

	person = context.sales_person
	team = frappe.db.get_value("Sales Person", person, "parent_sales_person")
	members = (
		frappe.db.get_all(
			"Sales Person", filters={"parent_sales_person": team, "is_group": 0, "enabled": 1}, pluck="name"
		)
		if team
		else []
	) or [person]
	if person not in members:
		members.append(person)

	last = min(month_end(first), today)
	sold = sold_by_person(members, first, last)
	targets = monthly_targets(members, [first])
	rows = []
	for member in members:
		target = targets[(member, first)]["total"]
		amount = sold.get(member, 0.0)
		rows.append(
			{
				"sales_person": member,
				"sold": round(amount, 2),
				"target": target,
				"percent": round(amount / target * 100) if target else None,
				"is_you": member == person,
			}
		)
	rows.sort(key=lambda r: (r["percent"] is None, -(r["percent"] or 0), -r["sold"]))
	for index, row in enumerate(rows, 1):
		row["rank"] = index

	mine = next(r for r in rows if r["is_you"])
	above = rows[mine["rank"] - 2] if mine["rank"] > 1 else None
	return {
		"month": first.strftime("%Y-%m"),
		"team": team,
		"rank": mine["rank"],
		"size": len(rows),
		"gap_to_next": round(max(above["sold"] - mine["sold"], 0), 2) if above else None,
		"rows": rows,
		"currency": company_currency(),
	}
