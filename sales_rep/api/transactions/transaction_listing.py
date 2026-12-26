"""Transactions screen: one tab (orders, quotes, invoices, deliveries, payments, returns), paginated.

    GET /api/method/sales_rep.api.transactions.transaction_listing.get_transactions
        type       (required)  orders | quotes | invoices | deliveries | payments | returns
        scope      (optional)  all (default, the whole company) | mine (made by me or credited to my
                               Sales Person)
        state      (optional)  submitted (default) | draft (the Drafts screen) | cancelled
        status     (optional)  one app status of the tab, see `statuses` in the response
        customer   (optional)  Customer ID
        search     (optional)  document number or customer name contains
        from_date  (optional)  YYYY-MM-DD, on or after
        to_date    (optional)  YYYY-MM-DD, on or before
        sort       (optional)  newest (default) | oldest | amount_high | amount_low
        page, page_size        1-based; page_size 1-50, default 20

Response: {type, doctype, scope, state, data[], pagination, statuses[], has_workflow, warning}

data rows (only what a list row shows):
    doctype, name, customer, customer_name, date, amount, currency,
    app_status, label, tone      the app's status (same rules as the detail page)
    workflow_state               the ERPNext Workflow state, when the doctype has an active workflow
    plus per tab:
        orders      delivery_date, per_delivered
        quotes      valid_till
        invoices    due_date, outstanding
        deliveries  total_qty
        payments    mode_of_payment, unallocated
        returns     return_against

One count query and one page query; name is the tie-break so pages never repeat rows.
"""

import frappe
from frappe import _
from frappe.query_builder import Order
from frappe.query_builder.functions import Count

from sales_rep.api.items.common import choice
from sales_rep.api.transactions.common import (
	SCOPES,
	STATES,
	STATUS,
	amount_of,
	base_filter,
	describe_status,
	get_kind,
	scope_filter,
	status_case,
	status_options,
	workflow_field,
)
from sales_rep.utils.customer import get_customer_or_404
from sales_rep.utils.dates import parse_iso_date
from sales_rep.utils.pagination import build_pagination, parse_page_request
from sales_rep.utils.rep import NOT_LINKED, require_sales_rep
from sales_rep.utils.text import clean_search, like_pattern

SORTS = ("newest", "oldest", "amount_high", "amount_low")

# Extra columns per tab: (response key, field).
EXTRA = {
	"orders": (("delivery_date", "delivery_date"), ("per_delivered", "per_delivered")),
	"quotes": (("valid_till", "valid_till"),),
	"invoices": (("due_date", "due_date"), ("outstanding", "outstanding_amount")),
	"deliveries": (("total_qty", "total_qty"),),
	"payments": (("mode_of_payment", "mode_of_payment"), ("unallocated", "unallocated_amount")),
	"returns": (("return_against", "return_against"),),
}


@frappe.whitelist(methods=["GET"])
def get_transactions(
	type=None,
	scope=None,
	state=None,
	status=None,
	customer=None,
	search=None,
	from_date=None,
	to_date=None,
	sort=None,
	page=None,
	page_size=None,
) -> dict:
	context = require_sales_rep()
	kind = get_kind(type)
	scope = choice(scope, SCOPES, "scope")
	state = choice(state, tuple(STATES), "state")
	sort = choice(sort, SORTS, "sort")
	status = (status or "").strip().lower() or None
	if status and status not in STATUS[kind.key]:
		frappe.throw(
			_("status for {0} must be one of: {1}").format(kind.key, ", ".join(STATUS[kind.key])),
			frappe.ValidationError,
		)
	try:
		page_request = parse_page_request(page, page_size)
		start, end = parse_iso_date(from_date, "from_date"), parse_iso_date(to_date, "to_date")
	except ValueError as error:
		frappe.throw(_(str(error)), frappe.ValidationError)

	today = frappe.utils.getdate()
	t = frappe.qb.DocType(kind.doctype)
	app_status = status_case(kind, t, today)
	date_col, party = t[kind.date_field], t[kind.party_field]

	query = frappe.qb.from_(t).where(t.docstatus == STATES[state])
	if (base := base_filter(kind, t)) is not None:
		query = query.where(base)
	if scope == "mine":
		query = query.where(scope_filter(kind, t, context))
	if status:
		query = query.where(app_status == status)
	if customer:
		query = query.where(party == get_customer_or_404(customer).name)
	if term := clean_search(search):
		pattern = like_pattern(term)
		query = query.where(t.name.like(pattern) | t[kind.party_name_field].like(pattern))
	if start:
		query = query.where(date_col >= start)
	if end:
		query = query.where(date_col <= end)

	total = int(query.select(Count(t.name)).run()[0][0] or 0)
	rows = []
	state_field = workflow_field(kind.doctype)
	if total and page_request.offset < total:
		amount = t[kind.amount_field]
		order = {
			"newest": (date_col, Order.desc),
			"oldest": (date_col, Order.asc),
			"amount_high": (amount, Order.desc),
			"amount_low": (amount, Order.asc),
		}[sort]
		tie = Order.asc if sort == "oldest" else Order.desc
		fields = [
			t.name,
			party.as_("customer"),
			t[kind.party_name_field].as_("customer_name"),
			date_col.as_("date"),
			app_status.as_("app_status"),
			*[t[field].as_(key) for key, field in EXTRA[kind.key]],
		]
		if kind.key == "payments":
			fields += [t.paid_amount, t.paid_from_account_currency.as_("currency")]
		else:
			fields += [t.grand_total, t.rounded_total, t.currency]
		if state_field:
			fields.append(t[state_field].as_("workflow_state"))
		rows = (
			query.select(*fields)
			.orderby(order[0], order=order[1])
			.orderby(t.name, order=tie)
			.limit(page_request.page_size)
			.offset(page_request.offset)
			.run(as_dict=True)
		)

	return {
		"type": kind.key,
		"doctype": kind.doctype,
		"scope": scope,
		"state": state,
		"data": [_row(kind, r) for r in rows],
		"pagination": build_pagination(page_request, total),
		"statuses": status_options(kind),
		"has_workflow": bool(state_field),
		"warning": NOT_LINKED
		if scope == "mine" and kind.has_sales_team and not context.sales_person
		else None,
	}


def _row(kind, r) -> dict:
	row = {
		"doctype": kind.doctype,
		"name": r.name,
		"customer": r.customer,
		"customer_name": r.customer_name or r.customer,
		"date": str(r.date) if r.date else None,
		"amount": amount_of(r),
		"currency": r.currency,
		**describe_status(kind, r.app_status),
		"workflow_state": r.get("workflow_state") or None,
	}
	for key, _field in EXTRA[kind.key]:
		value = r.get(key)
		if key in ("delivery_date", "valid_till", "due_date"):
			value = str(value) if value else None
		elif key in ("per_delivered", "outstanding", "total_qty", "unallocated"):
			value = round(float(value or 0), 2)
		row[key] = value
	return row
