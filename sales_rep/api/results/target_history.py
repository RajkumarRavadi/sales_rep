"""Results > Target history.

    GET /api/method/sales_rep.api.results.target_history.get_target_history
        months  (optional)  1-12, default 6: this month and the ones before it

Response: {months[], finished_on_target, finished_with_target, days_left, currency, warning?}

months  newest first: month (YYYY-MM), target (null if none set), sold, on_target (null if no target
        or the month is not over), current (true for this month).
"""

import frappe
from frappe import _

from sales_rep.api.home.header import company_currency
from sales_rep.utils.dates import add_months, month_end, month_progress, month_start
from sales_rep.utils.rep import require_linked_rep
from sales_rep.utils.sales import sold_by_day
from sales_rep.utils.targets import monthly_targets

DEFAULT_MONTHS = 6
MAX_MONTHS = 12


def parse_months(value, default: int = DEFAULT_MONTHS) -> int:
	if value in (None, ""):
		return default
	try:
		months = int(str(value).strip())
	except ValueError:
		months = 0
	if not 1 <= months <= MAX_MONTHS:
		frappe.throw(
			_("months must be a whole number from 1 to {0}").format(MAX_MONTHS), frappe.ValidationError
		)
	return months


@frappe.whitelist(methods=["GET"])
def get_target_history(months=None) -> dict:
	context, warning = require_linked_rep()
	count = parse_months(months)
	today = frappe.utils.getdate()
	days_left = month_progress(today)["days_left"]
	if warning:
		return {"warning": warning, "months": [], "days_left": days_left}

	person = context.sales_person
	firsts = [add_months(month_start(today), -i) for i in range(count)]  # newest first
	targets = monthly_targets([person], firsts)
	sold = {first: 0.0 for first in firsts}
	for day, amount in sold_by_day(person, firsts[-1], today):
		sold[month_start(frappe.utils.getdate(day))] += amount

	rows = []
	for first in firsts:
		target = targets[(person, first)]["total"]
		current = first == month_start(today)
		rows.append(
			{
				"month": first.strftime("%Y-%m"),
				"target": target,
				"sold": round(sold[first], 2),
				"on_target": None if (target is None or current) else sold[first] >= target,
				"current": current,
				"last_day": str(month_end(first)),
			}
		)
	finished = [r for r in rows if not r["current"] and r["target"] is not None]
	return {
		"months": rows,
		"finished_on_target": sum(1 for r in finished if r["on_target"]),
		"finished_with_target": len(finished),
		"days_left": days_left,
		"currency": company_currency(),
	}
