"""Results > Incentives.

    GET /api/method/sales_rep.api.results.incentives.get_incentives
        month  (optional)  YYYY-MM, default this month

Response: {month, current, sold, earned, parts[], next_step, payouts[], currency, warning?}

parts      commission    Sales Person "Commission Rate" % of the month's sold amount (always earned)
           target_bonus  "Bonus for reaching the monthly sales target", earned once sold >= target
           new_customer_bonus  "Bonus for reaching the new customer goal", earned once new customers
                         (assigned customers created that month) >= "New customers per month"
           Parts whose rate or bonus is not set on the Sales Person are left out.
next_step  the closest bonus not yet earned: {kind, amount, sell_more | customers_more}; null if none.
payouts    the last 6 Sales Rep Incentive Payouts: month, amount, status, paid_on.
"""

import frappe
from frappe import _

from sales_rep.api.home.header import company_currency, goals
from sales_rep.utils.dates import month_end, month_start, parse_month
from sales_rep.utils.rep import require_linked_rep
from sales_rep.utils.sales import new_customer_count, order_stats
from sales_rep.utils.targets import monthly_target

PAYOUTS_SHOWN = 6


@frappe.whitelist(methods=["GET"])
def get_incentives(month=None) -> dict:
	context, warning = require_linked_rep()
	today = frappe.utils.getdate()
	try:
		first = parse_month(month, today)
	except ValueError as error:
		frappe.throw(_(str(error)), frappe.ValidationError)
	if first > today:
		frappe.throw(_("month cannot be in the future"), frappe.ValidationError)
	if warning:
		return {"month": first.strftime("%Y-%m"), "warning": warning, "parts": [], "payouts": []}

	person = context.sales_person
	last = min(month_end(first), today)
	_orders, sold = order_stats(person, first, last)
	target = monthly_target(person, first)["total"]
	goal = goals(person)
	new_customers = new_customer_count(person, first, last)

	parts = []
	if goal["commission_rate"]:
		parts.append(
			{
				"kind": "commission",
				"rate": goal["commission_rate"],
				"base": round(sold, 2),
				"amount": round(sold * goal["commission_rate"] / 100, 2),
				"earned": True,
			}
		)
	if goal["target_bonus"] and target:
		parts.append(
			{"kind": "target_bonus", "at": target, "amount": goal["target_bonus"], "earned": sold >= target}
		)
	if goal["new_customer_bonus"] and goal["new_customer_target"]:
		parts.append(
			{
				"kind": "new_customer_bonus",
				"goal": goal["new_customer_target"],
				"have": new_customers,
				"amount": goal["new_customer_bonus"],
				"earned": new_customers >= goal["new_customer_target"],
			}
		)

	next_step = None
	for part in parts:
		if part["earned"]:
			continue
		if part["kind"] == "target_bonus":
			next_step = {
				"kind": "target_bonus",
				"amount": part["amount"],
				"sell_more": round(part["at"] - sold, 2),
			}
			break
		if part["kind"] == "new_customer_bonus" and next_step is None:
			next_step = {
				"kind": "new_customer_bonus",
				"amount": part["amount"],
				"customers_more": part["goal"] - part["have"],
			}

	payouts = frappe.db.get_all(
		"Sales Rep Incentive Payout",
		filters={"sales_person": person},
		fields=["month", "amount", "status", "paid_on"],
		order_by="month desc",
		limit=PAYOUTS_SHOWN,
	)
	return {
		"month": first.strftime("%Y-%m"),
		"current": first == month_start(today),
		"sold": round(sold, 2),
		"earned": round(sum(p["amount"] for p in parts if p["earned"]), 2),
		"parts": parts,
		"next_step": next_step,
		"payouts": [
			{
				"month": frappe.utils.getdate(p.month).strftime("%Y-%m"),
				"amount": float(p.amount or 0),
				"status": p.status,
				"paid_on": str(p.paid_on) if p.paid_on else None,
			}
			for p in payouts
		],
		"currency": company_currency(),
	}
