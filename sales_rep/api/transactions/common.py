"""Shared by the transaction list and detail endpoints. Everything about transactions lives in this folder.

Kinds (the app's tabs) and the ERPNext document behind each:

    orders      Sales Order
    quotes      Quotation
    invoices    Sales Invoice (not returns)
    deliveries  Delivery Note (not returns)
    payments    Payment Entry (money received from a customer)
    returns     Sales Invoice return (credit note)

State:  submitted (docstatus 1, the default), draft (0) or cancelled (2).
Scope:  all = every document in the company; mine = documents the signed-in rep made, or, for
        orders, invoices, deliveries and returns, where their Sales Person is in the Sales Team.
Status: the app's status per kind is worked out in SQL by `status_case()`, so the list filter, the
        list row and the detail page always agree. `STATUS` gives each one a label and a tone.
"""

from dataclasses import dataclass
from datetime import date

import frappe
from frappe import _
from frappe.query_builder import Case
from frappe.query_builder.functions import Coalesce
from pypika.terms import Criterion, ExistsCriterion

from sales_rep.utils.rep import RepContext

# ---------------------------------------------------------------- kinds


@dataclass(frozen=True)
class Kind:
	key: str
	doctype: str
	date_field: str
	noun: str
	party_field: str = "customer"
	party_name_field: str = "customer_name"
	amount_field: str = "grand_total"
	has_sales_team: bool = False
	is_return: bool | None = None  # Sales Invoice / Delivery Note: which side of is_return


KINDS: dict[str, Kind] = {
	k.key: k
	for k in (
		Kind("orders", "Sales Order", "transaction_date", "Order", has_sales_team=True),
		Kind("quotes", "Quotation", "transaction_date", "Quote", party_field="party_name"),
		Kind("invoices", "Sales Invoice", "posting_date", "Invoice", has_sales_team=True, is_return=False),
		Kind("deliveries", "Delivery Note", "posting_date", "Delivery", has_sales_team=True, is_return=False),
		Kind(
			"payments",
			"Payment Entry",
			"posting_date",
			"Payment",
			party_field="party",
			party_name_field="party_name",
			amount_field="paid_amount",
		),
		Kind("returns", "Sales Invoice", "posting_date", "Return", has_sales_team=True, is_return=True),
	)
}
DOCTYPES = {k.doctype for k in KINDS.values()}
STATES = {"submitted": 1, "draft": 0, "cancelled": 2}
SCOPES = ("all", "mine")


def get_kind(value) -> Kind:
	key = (value or "").strip().lower()
	if key not in KINDS:
		frappe.throw(_("type must be one of: {0}").format(", ".join(KINDS)), frappe.ValidationError)
	return KINDS[key]


def kind_of(doctype: str, is_return) -> Kind:
	"""The kind a document belongs to (Sales Invoice splits into invoices and returns)."""
	if doctype == "Sales Invoice":
		return KINDS["returns" if is_return else "invoices"]
	return next(k for k in KINDS.values() if k.doctype == doctype)


def base_filter(kind: Kind, t) -> Criterion:
	"""What belongs to the kind at all, whatever the state."""
	conditions = []
	if kind.is_return is not None:
		conditions.append(t.is_return == (1 if kind.is_return else 0))
	if kind.key == "payments":
		conditions += [t.payment_type == "Receive", t.party_type == "Customer"]
	if kind.key == "quotes":
		# Open carts are draft Quotations too; they live on the Cart screen, not here.
		conditions.append(Coalesce(t.sales_rep_is_cart, 0) == 0)
	return Criterion.all(conditions) if conditions else None


def scope_filter(kind: Kind, t, context: RepContext) -> Criterion:
	"""`mine`: made by the rep, or (where the document has a Sales Team) credited to their Sales Person."""
	made_by_me = t.owner == context.user
	if not (kind.has_sales_team and context.sales_person):
		return made_by_me
	team = frappe.qb.DocType("Sales Team")
	credited = ExistsCriterion(
		frappe.qb.from_(team)
		.select(team.name)
		.where(
			(team.parent == t.name)
			& (team.parenttype == kind.doctype)
			& (team.sales_person == context.sales_person)
		)
	)
	return made_by_me | credited


# ---------------------------------------------------------------- status

# app status -> (label, tone). Tones: blue (in progress), orange (needs attention), green (done),
# grey (finished without success or not started), red (cancelled).
STATUS: dict[str, dict[str, tuple[str, str]]] = {
	"orders": {
		"draft": ("Draft", "grey"),
		"placed": ("Placed", "blue"),
		"partly_delivered": ("Part sent", "orange"),
		"delivered": ("Delivered", "green"),
		"on_hold": ("On hold", "orange"),
		"closed": ("Closed", "grey"),
		"cancelled": ("Cancelled", "red"),
	},
	"quotes": {
		"draft": ("Draft", "grey"),
		"open": ("Sent", "blue"),
		"partly_ordered": ("Part ordered", "blue"),
		"ordered": ("Ordered", "green"),
		"expired": ("Expired", "grey"),
		"lost": ("Lost", "grey"),
		"cancelled": ("Cancelled", "red"),
	},
	"invoices": {
		"draft": ("Draft", "grey"),
		"due": ("To be paid", "blue"),
		"part_paid": ("Part paid", "orange"),
		"overdue": ("Overdue", "orange"),
		"paid": ("Paid", "green"),
		"cancelled": ("Cancelled", "red"),
	},
	"deliveries": {
		"draft": ("Being packed", "grey"),
		"delivered": ("Delivered", "blue"),
		"part_billed": ("Part billed", "blue"),
		"billed": ("Billed", "green"),
		"returned": ("Returned", "orange"),
		"closed": ("Closed", "grey"),
		"cancelled": ("Cancelled", "red"),
	},
	"payments": {
		"draft": ("Draft", "grey"),
		"received": ("Received", "green"),
		"unlinked": ("Not linked", "orange"),
		"cancelled": ("Cancelled", "red"),
	},
	"returns": {
		"draft": ("Draft", "grey"),
		"issued": ("Credit note", "blue"),
		"settled": ("Settled", "green"),
		"cancelled": ("Cancelled", "red"),
	},
}


def status_case(kind: Kind, t, today: date) -> Case:
	"""SQL expression giving the app status of each row. The only place these rules live."""
	case = Case().when(t.docstatus == 0, "draft").when(t.docstatus == 2, "cancelled")
	if kind.key == "orders":
		case = (
			case.when((t.per_delivered >= 100) | (t.status == "Completed"), "delivered")
			.when(t.status == "On Hold", "on_hold")
			.when(t.status == "Closed", "closed")
			.when(t.per_delivered > 0, "partly_delivered")
			.else_("placed")
		)
	elif kind.key == "quotes":
		case = (
			case.when(t.status == "Ordered", "ordered")
			.when(t.status == "Partially Ordered", "partly_ordered")
			.when(t.status == "Lost", "lost")
			.when((t.status == "Expired") | (t.valid_till < today), "expired")
			.else_("open")
		)
	elif kind.key == "invoices":
		case = (
			case.when(t.outstanding_amount <= 0, "paid")
			.when(t.due_date < today, "overdue")
			# A rupee of slack so rounding never makes an untouched invoice look part paid.
			.when(t.outstanding_amount < Coalesce(t.rounded_total, 0) - 1, "part_paid")
			.when(
				(Coalesce(t.rounded_total, 0) == 0) & (t.outstanding_amount < t.grand_total - 1), "part_paid"
			)
			.else_("due")
		)
	elif kind.key == "deliveries":
		case = (
			case.when(t.status == "Return Issued", "returned")
			.when(t.status == "Closed", "closed")
			.when((t.per_billed >= 100) | (t.status == "Completed"), "billed")
			.when(t.per_billed > 0, "part_billed")
			.else_("delivered")
		)
	elif kind.key == "payments":
		case = case.when(t.unallocated_amount > 0, "unlinked").else_("received")
	else:  # returns: settled once nothing is left to give back
		case = case.when(t.outstanding_amount == 0, "settled").else_("issued")
	return case


def status_options(kind: Kind) -> list[dict]:
	return [{"id": key, "label": label, "tone": tone} for key, (label, tone) in STATUS[kind.key].items()]


def describe_status(kind: Kind, app_status: str) -> dict:
	label, tone = STATUS[kind.key].get(app_status, (app_status.replace("_", " ").capitalize(), "grey"))
	return {"app_status": app_status, "label": label, "tone": tone}


def workflow_field(doctype: str) -> str | None:
	"""The field an active ERPNext Workflow keeps its state in, if the doctype has one."""
	from frappe.model.workflow import get_workflow_name

	name = get_workflow_name(doctype)
	if not name:
		return None
	field = frappe.db.get_value("Workflow", name, "workflow_state_field")
	return field if field and frappe.get_meta(doctype).has_field(field) else None


def amount_of(row) -> float:
	"""What the customer pays: the rounded total when rounding is on, else the grand total."""
	return round(float(row.get("rounded_total") or row.get("grand_total") or row.get("paid_amount") or 0), 2)
