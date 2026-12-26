"""Customer look-up shared by the customer endpoints."""

import frappe
from frappe import _


def get_customer_or_404(name) -> frappe._dict:
	"""Return the Customer's main fields, or raise DoesNotExistError (HTTP 404)."""
	name = (name or "").strip()
	if not name:
		frappe.throw(_("customer is required"), frappe.ValidationError)

	fields = [
		"name",
		"customer_name",
		"image",
		"customer_group",
		"territory",
		"disabled",
		"creation",
		"customer_primary_contact",
		"customer_primary_address",
		"default_price_list",
		"payment_terms",
		"tax_id",
		"mobile_no",
		"email_id",
	]
	meta = frappe.get_meta("Customer")
	for optional in ("gstin", "sales_rep_best_visit_time"):
		if meta.has_field(optional):
			fields.append(optional)

	row = frappe.db.get_value("Customer", name, fields, as_dict=True)
	if not row:
		frappe.throw(_("Customer {0} not found").format(name), frappe.DoesNotExistError)
	return row


def default_company() -> str | None:
	"""The company to work in: the user's default, else the global default."""
	return frappe.defaults.get_user_default("Company") or frappe.defaults.get_global_default("company")


def company_currency(company: str | None) -> str | None:
	return frappe.get_cached_value("Company", company, "default_currency") if company else None
