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
