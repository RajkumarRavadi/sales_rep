"""Who is the signed-in rep in ERPNext terms, and what may they do."""

from dataclasses import dataclass

import frappe
from frappe import _

SALES_REP_ROLE = "Sales Rep"
MANAGER_ROLES = frozenset({"Sales Manager", "System Manager"})


@dataclass(frozen=True)
class RepContext:
	user: str
	employee: str | None
	sales_person: str | None
	is_manager: bool

	@property
	def is_linked(self) -> bool:
		return bool(self.sales_person)


def get_rep_context(user: str | None = None) -> RepContext:
	"""Resolve user -> active Employee -> enabled Sales Person."""
	user = user or frappe.session.user
	employee = frappe.db.get_value("Employee", {"user_id": user, "status": "Active"}, "name")
	sales_person = (
		frappe.db.get_value("Sales Person", {"employee": employee, "enabled": 1}, "name")
		if employee
		else None
	)
	roles = set(frappe.get_roles(user))
	return RepContext(
		user=user,
		employee=employee,
		sales_person=sales_person,
		is_manager=bool(roles & MANAGER_ROLES),
	)


def require_sales_rep(user: str | None = None) -> RepContext:
	"""Allow Sales Reps and managers; raise PermissionError for everyone else."""
	user = user or frappe.session.user
	if user == "Guest":
		frappe.throw(_("Sign in to use this endpoint."), frappe.AuthenticationError)
	context = get_rep_context(user)
	if not context.is_manager and SALES_REP_ROLE not in frappe.get_roles(user):
		frappe.throw(_("This account is not allowed to use the Sales Rep app."), frappe.PermissionError)
	return context


NOT_LINKED = "Your account is not linked to a Sales Person. Ask your manager to set it up."


def require_linked_rep() -> tuple[RepContext, str | None]:
	"""The signed-in rep, and a warning when they have no Sales Person (screens then show empty)."""
	context = require_sales_rep()
	return context, None if context.sales_person else NOT_LINKED
