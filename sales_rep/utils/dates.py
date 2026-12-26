"""Date helpers. Pure Python: no Frappe imports, so they unit-test without a site."""

from datetime import date, datetime, timedelta

ORDER_WINDOW_DAYS = 30


def to_date(value) -> date | None:
	"""Accept a date, datetime or ISO string (what the DB driver may return)."""
	if value is None or value == "":
		return None
	if isinstance(value, datetime):
		return value.date()
	if isinstance(value, date):
		return value
	return date.fromisoformat(str(value)[:10])


def days_since(value, today: date) -> int | None:
	"""Whole days from `value` to `today`; None when there is no date. Never negative."""
	day = to_date(value)
	if day is None:
		return None
	return max((today - day).days, 0)


def order_window_start(today: date, days: int = ORDER_WINDOW_DAYS) -> date:
	"""First day counted in "orders in the last N days" (today minus N days, inclusive)."""
	return today - timedelta(days=days)
