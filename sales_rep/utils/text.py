"""Small text helpers used by list endpoints. Pure Python, no Frappe import."""

MAX_SEARCH_LENGTH = 100


def clean_search(value) -> str | None:
	"""Trim a search term; empty -> None; cap its length."""
	if value is None:
		return None
	text = str(value).strip()
	return text[:MAX_SEARCH_LENGTH] or None


def like_pattern(term: str) -> str:
	"""A SQL LIKE 'contains' pattern with %, _ and \\ in the term escaped."""
	escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
	return f"%{escaped}%"


def short_address(line1: str | None, line2: str | None) -> str | None:
	"""One-line address for list rows: 'line1, line2', skipping blanks."""
	parts = [p.strip() for p in (line1, line2) if p and p.strip()]
	return ", ".join(parts) or None


_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"", "0", "false", "no", "off"}


def parse_flag(value, name: str) -> bool:
	"""Query-string boolean: 1/true/yes/on or 0/false/no/off (missing = False)."""
	if value is None or isinstance(value, bool):
		return bool(value)
	text = str(value).strip().lower()
	if text in _TRUE:
		return True
	if text in _FALSE:
		return False
	raise ValueError(f"{name} must be 1 or 0")
