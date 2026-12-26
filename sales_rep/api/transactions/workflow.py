"""The status track at the top of a transaction's detail page, read live from ERPNext.

    GET /api/method/sales_rep.api.transactions.workflow.get_workflow
        type or doctype   (one is required)  e.g. orders, or Sales Order
        name              (optional)  a document: also says where that document is

Response: {doctype, source, name, field, states[]} and, with `name`, the document's `track` (below).

source = "workflow"   the doctype has an active ERPNext Workflow (Setup > Workflow). The steps are its
                      states in their configured order; states styled Danger, or that cancel the
                      document (doc status 2), are side exits shown as `stopped`, not as steps.
                      `next` lists the transitions from the current state, `mine` = the signed-in
                      user has the role to take it (shown for information only, no changes here).
source = "lifecycle"  no workflow: the document's own ERPNext progress (submitted, delivered, billed,
                      paid ...) as steps.

track: {source, name, field, current, steps[{id, label, state: done|current|todo, tone}],
        stopped {label, detail, tone} | null, alert {label, tone} | null, next[]}
"""

from datetime import date

import frappe
from frappe import _
from frappe.model.workflow import get_workflow_name, is_transition_condition_satisfied

from sales_rep.api.transactions.common import DOCTYPES, KINDS, Kind, kind_of
from sales_rep.utils.rep import require_sales_rep

STYLE_TONE = {"Success": "green", "Danger": "red", "Warning": "orange", "Primary": "blue", "Info": "blue"}


@frappe.whitelist(methods=["GET"])
def get_workflow(type=None, doctype=None, name=None) -> dict:
	require_sales_rep()
	doctype = (doctype or "").strip() or (
		KINDS[type.strip().lower()].doctype if type and type.strip().lower() in KINDS else ""
	)
	if doctype not in DOCTYPES:
		frappe.throw(
			_("Give a type ({0}) or one of these doctypes: {1}").format(
				", ".join(KINDS), ", ".join(sorted(DOCTYPES))
			),
			frappe.ValidationError,
		)

	workflow = get_workflow_name(doctype)
	response = {
		"doctype": doctype,
		"source": "workflow" if workflow else "lifecycle",
		"name": workflow or None,
	}
	if workflow:
		wf = frappe.get_cached_doc("Workflow", workflow)
		response["field"] = wf.workflow_state_field
		response["states"] = [
			{"state": s.state, "tone": STYLE_TONE.get(s.style or "", "blue"), "side_exit": _side_exit(s)}
			for s in wf.states
		]
	else:
		response["field"] = None
		response["states"] = []
	if name:
		doc = frappe.get_doc(doctype, name)
		from sales_rep.api.transactions.transaction_details import app_status_of

		kind = kind_of(doctype, doc.get("is_return"))
		response["track"] = track_for(doc, kind, app_status_of(kind, doc.name), frappe.utils.getdate())
	return response


def track_for(doc, kind: Kind, app_status: str, today: date) -> dict:
	workflow = get_workflow_name(doc.doctype)
	return _from_workflow(doc, workflow) if workflow else _from_lifecycle(doc, kind, app_status, today)


# ---------------------------------------------------------------- ERPNext Workflow


def _side_exit(state) -> bool:
	return state.style == "Danger" or str(state.doc_status) == "2"


def _from_workflow(doc, workflow: str) -> dict:
	wf = frappe.get_cached_doc("Workflow", workflow)
	field = wf.workflow_state_field
	current = doc.get(field) or (wf.states[0].state if wf.states else None)

	main, seen = [], set()
	for s in wf.states:
		if not _side_exit(s) and s.state not in seen:
			seen.add(s.state)
			main.append(s)
	position = next((i for i, s in enumerate(main) if s.state == current), None)

	steps = []
	for i, s in enumerate(main):
		state = (
			"todo" if position is None else "done" if i < position else "current" if i == position else "todo"
		)
		# The last state of a submitted document is reached, not waiting.
		if state == "current" and i == len(main) - 1 and doc.docstatus == 1:
			state = "done"
		steps.append(
			{"id": s.state, "label": s.state, "state": state, "tone": STYLE_TONE.get(s.style or "", "blue")}
		)

	stopped = None
	if position is None and current:
		side = next((s for s in wf.states if s.state == current), None)
		stopped = {
			"label": current,
			"detail": _("Cancelled") if doc.docstatus == 2 else None,
			"tone": STYLE_TONE.get(side.style or "", "red") if side else "red",
		}

	roles = set(frappe.get_roles())
	moves = []
	for t in wf.transitions:
		if t.state != current:
			continue
		try:
			if not is_transition_condition_satisfied(t, doc):
				continue
		except Exception:
			continue
		moves.append(
			{"action": t.action, "next_state": t.next_state, "role": t.allowed, "mine": t.allowed in roles}
		)

	return {
		"source": "workflow",
		"name": workflow,
		"field": field,
		"current": current,
		"steps": steps,
		"stopped": stopped,
		"alert": None,
		"next": moves,
	}


# ---------------------------------------------------------------- no workflow: ERPNext's own progress


def _from_lifecycle(doc, kind: Kind, app_status: str, today: date) -> dict:
	submitted = doc.docstatus == 1
	stopped = alert = None
	noun = kind.noun

	if kind.key == "orders":
		delivered = float(doc.per_delivered or 0)
		steps = [
			("placed", _("Placed"), submitted),
			("sent", _("Part sent") if 0 < delivered < 100 else _("Sent"), delivered > 0),
			("delivered", _("Delivered"), delivered >= 100 or doc.status == "Completed"),
			("billed", _("Billed"), float(doc.per_billed or 0) >= 100),
		]
		if app_status == "on_hold":
			stopped = {"label": _("Order on hold"), "detail": None, "tone": "orange"}
		elif app_status == "closed":
			stopped = {"label": _("Order closed"), "detail": _("Nothing more will be sent"), "tone": "grey"}
	elif kind.key == "quotes":
		steps = [
			("made", _("Made"), True),
			("sent", _("Sent"), submitted),
			(
				"ordered",
				_("Part ordered") if doc.status == "Partially Ordered" else _("Ordered"),
				doc.status == "Ordered",
			),
		]
		if app_status == "lost":
			stopped = {"label": _("Quote lost"), "detail": _lost_reasons(doc), "tone": "grey"}
		elif app_status == "expired":
			stopped = {"label": _("Quote expired"), "detail": _ended(doc.valid_till), "tone": "grey"}
	elif kind.key == "invoices":
		total = float(doc.rounded_total or doc.grand_total or 0)
		outstanding = float(doc.outstanding_amount or 0)
		steps = [
			("raised", _("Raised"), submitted),
			("part_paid", _("Part paid"), submitted and outstanding < total - 1),
			("paid", _("Paid"), submitted and outstanding <= 0),
		]
		if app_status == "overdue" and doc.due_date:
			days = (today - frappe.utils.getdate(doc.due_date)).days
			alert = {"label": _("Overdue by {0} days").format(days), "tone": "orange"}
	elif kind.key == "deliveries":
		steps = [
			("packed", _("Packed"), submitted),
			("sent", _("Sent"), submitted),
			("billed", _("Billed"), float(doc.per_billed or 0) >= 100 or doc.status == "Completed"),
		]
		if app_status == "returned":
			stopped = {"label": _("Delivery returned"), "detail": None, "tone": "orange"}
		elif app_status == "closed":
			stopped = {"label": _("Delivery closed"), "detail": None, "tone": "grey"}
	elif kind.key == "payments":
		steps = [
			("entered", _("Entered"), True),
			("received", _("Received"), submitted),
			("linked", _("Linked to invoices"), submitted and float(doc.unallocated_amount or 0) <= 0),
		]
	else:  # returns
		steps = [
			("entered", _("Entered"), True),
			("issued", _("Credit note issued"), submitted),
			("settled", _("Settled"), submitted and float(doc.outstanding_amount or 0) == 0),
		]

	if doc.docstatus == 2:
		stopped = {"label": _("{0} cancelled").format(noun), "detail": None, "tone": "red"}

	rows, current_set = [], False
	for key, label, done in steps:
		if done:
			state = "done"
		elif not current_set and not stopped:
			state, current_set = "current", True
		else:
			state = "todo"
		rows.append({"id": key, "label": label, "state": state, "tone": None})
	current = next((r["label"] for r in rows if r["state"] == "current"), rows[-1]["label"] if rows else None)

	return {
		"source": "lifecycle",
		"name": None,
		"field": None,
		"current": stopped["label"] if stopped else current,
		"steps": rows,
		"stopped": stopped,
		"alert": alert,
		"next": [],
	}


def _lost_reasons(doc) -> str | None:
	reasons = [r.lost_reason for r in (doc.get("lost_reasons") or []) if r.get("lost_reason")]
	return ", ".join(reasons) or doc.get("order_lost_reason") or None


def _ended(valid_till) -> str | None:
	return _("Ended {0}").format(frappe.utils.formatdate(valid_till, "d MMM yyyy")) if valid_till else None
