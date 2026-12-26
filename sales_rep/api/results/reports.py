"""Results > Reports: the rep's own sales by month, by customer or by item group.

    GET  /api/method/sales_rep.api.results.reports.get_report
        by      month (default) | customer | item_group
        months  1-12. Default 6 for `month`, 1 (this month) for `customer` and `item_group`

    POST /api/method/sales_rep.api.results.reports.send_report
        by, months as above; to = me (default) | me_and_manager
        Emails the same report (ERPNext must have outgoing email set up).

Response of get_report: {by, period, total, rows, best?, average?, currency, warning?}
    month       rows: month, amount (oldest first); best = the best month; average = per month
    customer    rows: customer, customer_name, amount, orders (top 10)
    item_group  rows: item_group, amount, share (% of the period's sales)
"""

import frappe
from frappe import _

from sales_rep.api.home.header import company_currency
from sales_rep.api.results.target_history import parse_months
from sales_rep.utils.dates import add_months, month_start
from sales_rep.utils.format_html import money, report_html
from sales_rep.utils.rep import require_linked_rep
from sales_rep.utils.sales import sold_by_customer, sold_by_day, sold_by_item_group

KINDS = ("month", "customer", "item_group")
TOP_CUSTOMERS = 10


def _validate(by, months) -> tuple[str, int]:
	kind = (by or "month").strip().lower()
	if kind not in KINDS:
		frappe.throw(_("by must be one of: {0}").format(", ".join(KINDS)), frappe.ValidationError)
	return kind, parse_months(months, default=6 if kind == "month" else 1)


def build_report(person: str, kind: str, count: int, today) -> dict:
	start = add_months(month_start(today), -(count - 1))
	period = {"from": str(start), "to": str(today), "months": count}

	if kind == "month":
		firsts = [add_months(start, i) for i in range(count)]
		totals = {first: 0.0 for first in firsts}
		for day, amount in sold_by_day(person, start, today):
			totals[month_start(frappe.utils.getdate(day))] += amount
		rows = [{"month": f.strftime("%Y-%m"), "amount": round(a, 2)} for f, a in totals.items()]
		total = sum(totals.values())
		best = max(rows, key=lambda r: r["amount"]) if any(r["amount"] for r in rows) else None
		return {
			"period": period,
			"total": round(total, 2),
			"rows": rows,
			"best": best,
			"average": round(total / count, 2),
		}

	if kind == "customer":
		rows = sold_by_customer(person, start, today, TOP_CUSTOMERS)
		return {"period": period, "total": round(sum(r["amount"] for r in rows), 2), "rows": rows}

	groups = sold_by_item_group(person, start, today)
	total = sum(groups.values())
	rows = [
		{"item_group": g, "amount": round(a, 2), "share": round(a / total * 100) if total else 0}
		for g, a in sorted(groups.items(), key=lambda g: -g[1])
	]
	return {"period": period, "total": round(total, 2), "rows": rows}


@frappe.whitelist(methods=["GET"])
def get_report(by=None, months=None) -> dict:
	context, warning = require_linked_rep()
	kind, count = _validate(by, months)
	if warning:
		return {"by": kind, "warning": warning, "rows": [], "total": 0}
	report = build_report(context.sales_person, kind, count, frappe.utils.getdate())
	return {"by": kind, **report, "currency": company_currency()}


@frappe.whitelist(methods=["POST"])
def send_report(by=None, months=None, to=None) -> dict:
	context, warning = require_linked_rep()
	kind, count = _validate(by, months)
	if warning:
		frappe.throw(_(warning), frappe.ValidationError)
	audience = (to or "me").strip().lower()
	if audience not in ("me", "me_and_manager"):
		frappe.throw(_("to must be me or me_and_manager"), frappe.ValidationError)

	recipients = [frappe.db.get_value("User", context.user, "email") or context.user]
	if audience == "me_and_manager":
		manager = _manager_email(context.sales_person)
		if manager:
			recipients.append(manager)

	report = build_report(context.sales_person, kind, count, frappe.utils.getdate())
	name = frappe.db.get_value("User", context.user, "full_name") or context.user
	titles = {"month": "by month", "customer": "by customer", "item_group": "by item group"}
	subject = f"Sales report {titles[kind]}: {name}, {report['period']['from']} to {report['period']['to']}"
	frappe.sendmail(
		recipients=recipients,
		subject=subject,
		message=report_html(subject, kind, report, company_currency()),
		now=False,
	)
	return {"sent_to": recipients, "total": money(report["total"], company_currency())}


def _manager_email(sales_person: str) -> str | None:
	parent = frappe.db.get_value("Sales Person", sales_person, "parent_sales_person")
	employee = frappe.db.get_value("Sales Person", parent, "employee") if parent else None
	user = frappe.db.get_value("Employee", employee, "user_id") if employee else None
	return frappe.db.get_value("User", user, "email") if user else None
