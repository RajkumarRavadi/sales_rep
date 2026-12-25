"""Customer endpoints for the Sales Rep app.

    GET /api/method/sales_rep.api.customer.get_customers
        page, page_size (1-50, default 20), search, sort (name | recent)

Authenticated with:  Authorization: Bearer <token from sales_rep.api.auth.login>
"""

import frappe
from frappe import _

from sales_rep.services.customer import SORTS, list_customers
from sales_rep.utils.pagination import build_pagination, parse_page_request
from sales_rep.utils.rep import require_sales_rep
from sales_rep.utils.text import clean_search


@frappe.whitelist(methods=["GET"])
def get_customers(page=None, page_size=None, search=None, sort=None) -> dict:
	"""A short, paginated list of the signed-in rep's customers."""
	context = require_sales_rep()

	try:
		page_request = parse_page_request(page, page_size)
	except ValueError as error:
		frappe.throw(_(str(error)), frappe.ValidationError)

	sort = (sort or "name").strip().lower()
	if sort not in SORTS:
		frappe.throw(_("sort must be one of: {0}").format(", ".join(SORTS)), frappe.ValidationError)

	rows, total = list_customers(context, page_request, search=clean_search(search), sort=sort)

	response = {"data": rows, "pagination": build_pagination(page_request, total)}
	if not context.is_manager and not context.is_linked:
		response["warning"] = _("Sales Rep is not linked to a Sales Person")
	return response
