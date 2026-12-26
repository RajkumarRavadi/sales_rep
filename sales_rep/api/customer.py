"""Customer endpoints for the Sales Rep app.

    GET /api/method/sales_rep.api.customer.get_customers
        page, page_size (1-50, default 20), search,
        sort (name | recent | overdue = highest overdue amount first),
        sales_person (optional):
            omitted  -> all customers
            <name>   -> customers whose Sales Team includes that Sales Person
            me       -> customers of the signed-in rep's own Sales Person
        overdue (optional, 1/0): only customers with an overdue Sales Invoice.
            Combines with sales_person, e.g. sales_person=me&overdue=1.

    Each row: customer details plus overdue_amount, overdue_days, last_order_date,
    days_since_last_order and orders_last_30_days (see services/customer_stats.py).

Authenticated with:  Authorization: Bearer <token from sales_rep.api.auth.login>
"""

import frappe
from frappe import _

from sales_rep.services.customer import SORTS, list_customers
from sales_rep.utils.pagination import build_pagination, parse_page_request
from sales_rep.utils.rep import RepContext, require_sales_rep
from sales_rep.utils.text import clean_search, parse_flag

ME = "me"


@frappe.whitelist(methods=["GET"])
def get_customers(page=None, page_size=None, search=None, sort=None, sales_person=None, overdue=None) -> dict:
	"""A short, paginated customer list: all customers, or one Sales Person's."""
	context = require_sales_rep()

	try:
		page_request = parse_page_request(page, page_size)
		overdue_only = parse_flag(overdue, "overdue")
	except ValueError as error:
		frappe.throw(_(str(error)), frappe.ValidationError)

	sort = (sort or "name").strip().lower()
	if sort not in SORTS:
		frappe.throw(_("sort must be one of: {0}").format(", ".join(SORTS)), frappe.ValidationError)

	filter_person, warning = _resolve_sales_person(sales_person, context)
	if warning:
		return {
			"data": [],
			"pagination": build_pagination(page_request, 0),
			"filters": {"sales_person": None, "overdue": overdue_only},
			"warning": warning,
		}

	rows, total = list_customers(
		page_request,
		search=clean_search(search),
		sort=sort,
		sales_person=filter_person,
		overdue_only=overdue_only,
	)

	response = {
		"data": rows,
		"pagination": build_pagination(page_request, total),
		"filters": {"sales_person": filter_person, "overdue": overdue_only},
	}
	return response


def _resolve_sales_person(value, context: RepContext) -> tuple[str | None, str | None]:
	"""Return (sales person to filter by or None for all, warning or None)."""
	value = (value or "").strip()
	if not value:
		return None, None

	if value.lower() == ME:
		if not context.is_linked:
			return None, _("Sales Rep is not linked to a Sales Person")
		return context.sales_person, None

	if not frappe.db.exists("Sales Person", value):
		frappe.throw(_("Sales Person {0} does not exist").format(value), frappe.ValidationError)
	return value, None
