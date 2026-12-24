"""Sales Rep app authentication API.

All endpoints live under /api/method/sales_rep.api.auth.<name>.

    POST login        usr, pwd, device_id, [device_name, platform, app_version]
    POST logout       sign out this device
    POST logout_all   sign out every device (optionally keep this one)
    GET  me           who am I + this device
    GET  sessions     my signed-in devices
    POST revoke_session   sign out one of my other devices

Authenticated calls send:  Authorization: Bearer <token from login>
"""

import frappe
from frappe import _
from frappe.auth import LoginManager
from frappe.rate_limiter import rate_limit
from frappe.twofactor import should_run_2fa
from frappe.utils import add_to_date, now_datetime

from sales_rep.auth import (
	DOCTYPE,
	SALES_REP_ROLE,
	build_token,
	current_session_name,
	hash_secret,
	max_devices,
	new_secret,
	ttl_days,
)
from sales_rep.sales_rep.doctype.sales_rep_device_session.sales_rep_device_session import (
	revoke_session as _revoke,
)

PLATFORMS = ("Android", "iOS", "Web", "Other")


def _authenticate(usr: str, pwd: str) -> str:
	"""Check credentials with Frappe's own LoginManager rules, without a cookie session.

	Reuses LoginManager.authenticate so that login by email / mobile / username,
	disabled users, brute-force lockouts and the authentication log all behave
	exactly as on the normal ERPNext login page.
	"""
	if frappe.get_system_settings("disable_user_pass_login"):
		frappe.throw(_("Login with username and password is not allowed."), frappe.AuthenticationError)

	login_manager = LoginManager.__new__(LoginManager)  # skip __init__: no cookie session
	login_manager.user = None
	login_manager.authenticate(user=usr, pwd=pwd)  # raises AuthenticationError on failure
	login_manager.validate_hour()
	return login_manager.user


def _require_session() -> str:
	name = current_session_name()
	if not name:
		frappe.throw(
			_("Sign in with the Sales Rep app token to use this endpoint."), frappe.AuthenticationError
		)
	return name


def _session_payload(row) -> dict:
	return {
		"session": row.name,
		"device_id": row.device_id,
		"device_name": row.device_name,
		"platform": row.platform,
		"app_version": row.app_version,
		"last_seen": row.last_seen,
		"expires_on": row.expires_on,
		"created": row.creation,
	}


def _user_payload(user: str) -> dict:
	info = frappe.db.get_value(
		"User", user, ["name", "full_name", "email", "mobile_no", "user_image"], as_dict=True
	)
	employee = frappe.db.get_value("Employee", {"user_id": user, "status": "Active"}, "name")
	sales_person = (
		frappe.db.get_value("Sales Person", {"employee": employee, "enabled": 1}, "name")
		if employee
		else None
	)
	return {
		"user": info.name,
		"full_name": info.full_name,
		"email": info.email,
		"mobile_no": info.mobile_no,
		"user_image": info.user_image,
		"employee": employee,
		"sales_person": sales_person,
		"roles": frappe.get_roles(user),
	}


def _enforce_device_limit(user: str) -> None:
	limit = max_devices()
	if not limit:
		return
	active = frappe.get_all(
		DOCTYPE,
		filters={"user": user, "status": "Active"},
		fields=["name"],
		order_by="last_seen asc, creation asc",
	)
	# Leave room for the device that is signing in now.
	for row in active[: max(0, len(active) - (limit - 1))]:
		_revoke(row.name, "Device limit reached; oldest device signed out")


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=10, seconds=5 * 60)
def login(
	usr: str,
	pwd: str,
	device_id: str,
	device_name: str | None = None,
	platform: str | None = None,
	app_version: str | None = None,
) -> dict:
	"""Sign a device in and return its bearer token.

	The same user can be signed in on several devices at once; each device gets
	its own token. Signing in again on the same device_id replaces that
	device's old token.
	"""
	device_id = (device_id or "").strip()
	if not device_id or len(device_id) > 140:
		frappe.throw(_("A valid device_id is required."), frappe.ValidationError)

	user = _authenticate(usr, pwd)

	if SALES_REP_ROLE not in frappe.get_roles(user):
		frappe.throw(_("This account is not allowed to use the Sales Rep app."), frappe.PermissionError)

	if should_run_2fa(user):
		frappe.throw(
			_(
				"Two-factor authentication is enabled for this account; the Sales Rep app does not support it yet."
			),
			frappe.AuthenticationError,
		)

	# Same device signing in again: retire its previous token.
	for old in frappe.get_all(
		DOCTYPE, filters={"user": user, "device_id": device_id, "status": "Active"}, pluck="name"
	):
		_revoke(old, "Signed in again on the same device")

	_enforce_device_limit(user)

	secret = new_secret()
	now = now_datetime()
	session = frappe.get_doc(
		{
			"doctype": DOCTYPE,
			"user": user,
			"status": "Active",
			"device_id": device_id,
			"device_name": (device_name or "")[:140] or None,
			"platform": platform if platform in PLATFORMS else "Other",
			"app_version": (app_version or "")[:140] or None,
			"login_ip": frappe.local.request_ip,
			"last_ip": frappe.local.request_ip,
			"user_agent": (frappe.get_request_header("User-Agent") or "")[:500] or None,
			"last_seen": now,
			"expires_on": add_to_date(now, days=ttl_days()),
			"token_hash": hash_secret(secret),
		}
	)
	session.insert(ignore_permissions=True)

	frappe.get_doc(
		{
			"doctype": "Activity Log",
			"subject": _("{0} signed in to the Sales Rep app on {1}").format(
				user, session.device_name or device_id
			),
			"user": user,
			"full_name": frappe.db.get_value("User", user, "full_name"),
			"operation": "Login",
			"status": "Success",
			"ip_address": frappe.local.request_ip,
		}
	).insert(ignore_permissions=True)

	return {
		"token": build_token(session.name, secret),
		"token_type": "Bearer",
		"expires_on": session.expires_on,
		"session": session.name,
		**_user_payload(user),
	}


@frappe.whitelist(methods=["POST"])
def logout() -> dict:
	"""Sign out the device making this request."""
	name = _require_session()
	_revoke(name, "Signed out by user")
	return {"ok": True}


@frappe.whitelist(methods=["POST"])
def logout_all(keep_current: int = 0) -> dict:
	"""Sign out all of my devices. keep_current=1 keeps the calling device signed in."""
	current = _require_session()
	names = frappe.get_all(DOCTYPE, filters={"user": frappe.session.user, "status": "Active"}, pluck="name")
	count = 0
	for name in names:
		if int(keep_current or 0) and name == current:
			continue
		_revoke(name, "Signed out from all devices")
		count += 1
	return {"ok": True, "signed_out": count}


@frappe.whitelist(methods=["GET"])
def me() -> dict:
	"""Current user and this device's session."""
	name = _require_session()
	row = frappe.get_doc(DOCTYPE, name)
	return {**_user_payload(frappe.session.user), "current_session": _session_payload(row)}


@frappe.whitelist(methods=["GET"])
def sessions() -> list[dict]:
	"""All devices where I am signed in."""
	current = _require_session()
	rows = frappe.get_all(
		DOCTYPE,
		filters={"user": frappe.session.user, "status": "Active"},
		fields=[
			"name",
			"device_id",
			"device_name",
			"platform",
			"app_version",
			"last_seen",
			"expires_on",
			"creation",
		],
		order_by="last_seen desc",
	)
	return [{**_session_payload(r), "is_current": r.name == current} for r in rows]


@frappe.whitelist(methods=["POST"])
def revoke_session(session: str) -> dict:
	"""Sign out one of my own devices by its session id."""
	_require_session()
	owner = frappe.db.get_value(DOCTYPE, session, "user")
	if owner != frappe.session.user:
		frappe.throw(_("Session not found."), frappe.DoesNotExistError)
	_revoke(session, "Signed out from another device")
	return {"ok": True}
