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


def month_keys(today: date, months: int) -> list[str]:
	"""`months` month keys "YYYY-MM", oldest first, ending with today's month."""
	year, month = today.year, today.month
	keys = []
	for _ in range(months):
		keys.append(f"{year:04d}-{month:02d}")
		month -= 1
		if month == 0:
			year, month = year - 1, 12
	return keys[::-1]


def first_day_months_back(today: date, months_back: int) -> date:
	"""First day of the month `months_back` months before today's month (0 = this month)."""
	year, month = today.year, today.month - months_back
	while month <= 0:
		year, month = year - 1, month + 12
	return date(year, month, 1)


def bucket_by_month(rows, keys: list[str]) -> dict[str, float]:
	"""Sum (date, amount) pairs into the given month keys; months with nothing stay 0."""
	totals = dict.fromkeys(keys, 0.0)
	for day, amount in rows:
		key = to_date(day).strftime("%Y-%m")
		if key in totals:
			totals[key] += float(amount or 0)
	return totals


def average_gap_days(days) -> int | None:
	"""Average whole days between consecutive dates (any order, duplicates kept). <2 dates: None."""
	ordered = sorted(to_date(d) for d in days if d)
	if len(ordered) < 2:
		return None
	return round((ordered[-1] - ordered[0]).days / (len(ordered) - 1))


def average_days_late(pairs) -> int | None:
	"""Average of max(paid - due, 0) over (due_date, paid_date) pairs; early counts as 0. None if empty."""
	lates = [max((to_date(paid) - to_date(due)).days, 0) for due, paid in pairs if due and paid]
	if not lates:
		return None
	return round(sum(lates) / len(lates))
