# Copyright (c) 2026, Plusone Software Solutions Private Limited and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document
from frappe.utils import now_datetime


class SalesRepDeviceSession(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		app_version: DF.Data | None
		device_id: DF.Data
		device_name: DF.Data | None
		expires_on: DF.Datetime | None
		last_ip: DF.Data | None
		last_seen: DF.Datetime | None
		login_ip: DF.Data | None
		platform: DF.Literal["Android", "iOS", "Web", "Other"]
		revoked_on: DF.Datetime | None
		revoked_reason: DF.Data | None
		status: DF.Literal["Active", "Revoked", "Expired"]
		token_hash: DF.Data | None
		user: DF.Link
		user_agent: DF.SmallText | None
	# end: auto-generated types

	@frappe.whitelist()
	def revoke(self, reason: str | None = None):
		"""Desk button / API: sign this device out."""
		frappe.only_for("System Manager")
		revoke_session(self.name, reason or f"Revoked by {frappe.session.user}")


def revoke_session(name: str, reason: str) -> None:
	frappe.db.set_value(
		"Sales Rep Device Session",
		name,
		{"status": "Revoked", "revoked_on": now_datetime(), "revoked_reason": reason[:140]},
		update_modified=False,
	)
