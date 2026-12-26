"""The greeting strip every Home tab shows, and the rep's monthly goals from Sales Person."""

from datetime import date

import frappe

from sales_rep.utils.dates import month_progress
from sales_rep.utils.rep import RepContext


def home_header(context: RepContext, today: date) -> dict:
	full_name = frappe.db.get_value("User", context.user, "full_name") or context.user
	unread = frappe.db.count("Notification Log", {"for_user": context.user, "read": 0})
	return {
		"full_name": full_name,
		"first_name": full_name.split(" ")[0],
		"month": today.strftime("%Y-%m"),
		"days_left": month_progress(today)["days_left"],
		"alerts_unread": int(unread or 0),
	}


def goals(sales_person: str | None) -> dict:
	"""Visit and new-customer goals and bonuses (custom fields on Sales Person), plus commission %."""
	empty = {
		"visit_target": None,
		"new_customer_target": None,
		"target_bonus": None,
		"new_customer_bonus": None,
		"commission_rate": None,
	}
	if not sales_person:
		return empty
	meta = frappe.get_meta("Sales Person")
	fields = [
		f
		for f in (
			"sales_rep_monthly_visit_target",
			"sales_rep_new_customer_target",
			"sales_rep_target_bonus",
			"sales_rep_new_customer_bonus",
		)
		if meta.has_field(f)
	]
	row = frappe.db.get_value("Sales Person", sales_person, [*fields, "commission_rate"], as_dict=True) or {}
	return {
		"visit_target": row.get("sales_rep_monthly_visit_target") or None,
		"new_customer_target": row.get("sales_rep_new_customer_target") or None,
		"target_bonus": float(row.get("sales_rep_target_bonus") or 0) or None,
		"new_customer_bonus": float(row.get("sales_rep_new_customer_bonus") or 0) or None,
		"commission_rate": _rate(row.get("commission_rate")),
	}


def _rate(value) -> float | None:
	"""Sales Person.commission_rate is free text in ERPNext ("1", "1.5%")."""
	try:
		rate = float(str(value or "").replace("%", "").strip())
	except ValueError:
		return None
	return rate or None


def plan_status(sold: float, target: float | None, today: date) -> tuple[float | None, str]:
	"""Where the plan says the rep should be by today, and ahead / behind / no_target."""
	if not target:
		return None, "no_target"
	progress = month_progress(today)
	plan = round(target * progress["days_gone"] / progress["days_in_month"], 2)
	return plan, "ahead" if sold >= plan else "behind"


def company_currency() -> str | None:
	company = frappe.defaults.get_user_default("Company") or frappe.defaults.get_global_default("company")
	return frappe.get_cached_value("Company", company, "default_currency") if company else None
