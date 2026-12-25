"""Per-device bearer tokens for the Sales Rep app.

Extends Frappe through the official ``auth_hooks`` hook; Frappe and ERPNext
core are untouched.

Token format sent by the app on every request::

    Authorization: Bearer sr_<session name>.<secret>

Only the SHA-256 of ``<secret>`` is stored (``Sales Rep Device Session``),
so a database leak does not expose usable tokens. Each signed-in device has
its own row and can be listed and signed out on its own.
"""

import hashlib
import hmac
import secrets

import frappe
from frappe.utils import add_to_date, cint, get_datetime, now_datetime

from sales_rep.utils.rep import SALES_REP_ROLE  # re-exported for callers

DOCTYPE = "Sales Rep Device Session"
TOKEN_PREFIX = "sr_"

# Tunable from site_config.json / common_site_config.json
DEFAULT_TTL_DAYS = 30  # idle timeout: a device unused this long must log in again
DEFAULT_MAX_DEVICES = 5  # 0 = unlimited; oldest device is signed out when exceeded
LAST_SEEN_INTERVAL_SECONDS = 300  # write last_seen at most every 5 minutes


def ttl_days() -> int:
	return cint(frappe.conf.get("sales_rep_token_ttl_days")) or DEFAULT_TTL_DAYS


def max_devices() -> int:
	value = frappe.conf.get("sales_rep_max_devices")
	return DEFAULT_MAX_DEVICES if value is None else cint(value)


def hash_secret(secret: str) -> str:
	return hashlib.sha256(secret.encode()).hexdigest()


def new_secret() -> str:
	return secrets.token_urlsafe(32)


def build_token(session_name: str, secret: str) -> str:
	return f"{TOKEN_PREFIX}{session_name}.{secret}"


def parse_token(token: str) -> tuple[str, str] | None:
	if not token or not token.startswith(TOKEN_PREFIX):
		return None
	body = token[len(TOKEN_PREFIX) :]
	name, sep, secret = body.partition(".")
	if not sep or not name or not secret or len(name) > 40 or len(secret) > 128:
		return None
	return name, secret


def get_bearer_token() -> str | None:
	header = frappe.get_request_header("Authorization", "") or ""
	parts = header.split(" ")
	if len(parts) == 2 and parts[0].lower() == "bearer" and parts[1].startswith(TOKEN_PREFIX):
		return parts[1]
	return None


def validate_token():
	"""auth_hooks entry point: runs on every request, cheap no-op without our token."""
	token = get_bearer_token()
	if not token:
		return

	session = resolve_session(token)
	if not session:
		# The request carried our token but it is invalid/expired/revoked.
		raise frappe.AuthenticationError

	form_dict = frappe.local.form_dict
	frappe.set_user(session.user)
	frappe.local.form_dict = form_dict
	frappe.local.sales_rep_session = session.name
	touch_session(session)


def resolve_session(token: str):
	"""Return the active session row for a token, or None. Never raises on bad input."""
	parsed = parse_token(token)
	if not parsed:
		return None
	name, secret = parsed

	session = frappe.db.get_value(
		DOCTYPE,
		name,
		["name", "user", "status", "token_hash", "expires_on", "last_seen"],
		as_dict=True,
	)
	if not session or session.status != "Active" or not session.token_hash:
		return None
	if not hmac.compare_digest(session.token_hash, hash_secret(secret)):
		return None

	if session.expires_on and get_datetime(session.expires_on) < now_datetime():
		frappe.db.set_value(DOCTYPE, name, "status", "Expired", update_modified=False)
		frappe.local.flags.commit = True
		return None

	if not frappe.db.get_value("User", session.user, "enabled"):
		return None

	return session


def touch_session(session) -> None:
	"""Slide the idle expiry and record activity, throttled to limit DB writes."""
	now = now_datetime()
	last_seen = get_datetime(session.last_seen) if session.last_seen else None
	if last_seen and (now - last_seen).total_seconds() < LAST_SEEN_INTERVAL_SECONDS:
		return
	frappe.db.set_value(
		DOCTYPE,
		session.name,
		{
			"last_seen": now,
			"last_ip": frappe.local.request_ip,
			"expires_on": add_to_date(now, days=ttl_days()),
		},
		update_modified=False,
	)
	# GET requests are rolled back by default; keep this activity write.
	frappe.local.flags.commit = True


def current_session_name() -> str | None:
	return getattr(frappe.local, "sales_rep_session", None)


def ensure_role():
	"""after_install / after_migrate: make sure the Sales Rep role exists."""
	if not frappe.db.exists("Role", SALES_REP_ROLE):
		frappe.get_doc(
			{
				"doctype": "Role",
				"role_name": SALES_REP_ROLE,
				"desk_access": 0,
			}
		).insert(ignore_permissions=True)


def expire_stale_sessions():
	"""Daily job: mark idle-expired sessions so the device list stays accurate."""
	frappe.db.set_value(
		DOCTYPE,
		{"status": "Active", "expires_on": ("<", now_datetime())},
		"status",
		"Expired",
		update_modified=False,
	)
