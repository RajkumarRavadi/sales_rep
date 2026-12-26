"""Alerts (the bell on Home): ERPNext's own Notification Log for the signed-in user.

    GET  /api/method/sales_rep.api.alerts.get_alerts
        page, page_size (1-50, default 20), unread (1 = only unread)
    POST /api/method/sales_rep.api.alerts.mark_read
        names (JSON list or comma-separated) or all=1

get_alerts -> {data[], unread, pagination}; rows: name, subject (plain text), type, document_type,
              document_name, read, created.
"""

import json
import re

import frappe
from frappe import _
from frappe.query_builder import Order
from frappe.query_builder.functions import Count

from sales_rep.utils.pagination import build_pagination, parse_page_request
from sales_rep.utils.rep import require_sales_rep
from sales_rep.utils.text import parse_flag

TAGS = re.compile(r"<[^>]*>")


@frappe.whitelist(methods=["GET"])
def get_alerts(page=None, page_size=None, unread=None) -> dict:
	context = require_sales_rep()
	try:
		request = parse_page_request(page, page_size)
		only_unread = parse_flag(unread, "unread")
	except ValueError as error:
		frappe.throw(_(str(error)), frappe.ValidationError)

	log = frappe.qb.DocType("Notification Log")
	mine = log.for_user == context.user
	query = frappe.qb.from_(log).where(mine & (log.read == 0) if only_unread else mine)
	total = query.select(Count(log.name)).run()[0][0]
	rows = (
		query.select(
			log.name, log.subject, log.type, log.document_type, log.document_name, log.read, log.creation
		)
		.orderby(log.creation, order=Order.desc)
		.orderby(log.name, order=Order.desc)
		.limit(request.page_size)
		.offset(request.offset)
		.run(as_dict=True)
		if total and request.offset < total
		else []
	)
	unread_count = frappe.db.count("Notification Log", {"for_user": context.user, "read": 0})
	return {
		"data": [
			{
				"name": r.name,
				"subject": TAGS.sub("", r.subject or "").strip(),
				"type": r.type,
				"document_type": r.document_type,
				"document_name": r.document_name,
				"read": bool(r.read),
				"created": str(r.creation),
			}
			for r in rows
		],
		"unread": int(unread_count or 0),
		"pagination": build_pagination(request, total),
	}


@frappe.whitelist(methods=["POST"])
def mark_read(names=None, all=None) -> dict:
	context = require_sales_rep()
	log = frappe.qb.DocType("Notification Log")
	query = frappe.qb.update(log).set(log.read, 1).where((log.for_user == context.user) & (log.read == 0))
	if not parse_flag(all, "all"):
		wanted = _names(names)
		if not wanted:
			frappe.throw(_("Send names or all=1"), frappe.ValidationError)
		query = query.where(log.name.isin(wanted))
	query.run()
	return {"unread": int(frappe.db.count("Notification Log", {"for_user": context.user, "read": 0}) or 0)}


def _names(value) -> list[str]:
	if not value:
		return []
	if isinstance(value, list):
		return [str(v) for v in value]
	text = str(value).strip()
	if text.startswith("["):
		try:
			return [str(v) for v in json.loads(text)]
		except ValueError:
			frappe.throw(_("names must be a JSON list"), frappe.ValidationError)
	return [part.strip() for part in text.split(",") if part.strip()]
