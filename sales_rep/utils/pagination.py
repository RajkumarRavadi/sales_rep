"""Page-based pagination shared by all Sales Rep list endpoints.

Pure Python (no Frappe import) so it can be unit-tested anywhere.
"""

from dataclasses import dataclass
from math import ceil

DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 50


@dataclass(frozen=True)
class PageRequest:
	page: int
	page_size: int

	@property
	def offset(self) -> int:
		return (self.page - 1) * self.page_size


def _to_int(value, name: str, default: int) -> int:
	if value is None or value == "":
		return default
	if isinstance(value, bool):
		raise ValueError(f"{name} must be a whole number")
	try:
		number = int(str(value).strip())
	except (TypeError, ValueError):
		raise ValueError(f"{name} must be a whole number") from None
	return number


def parse_page_request(
	page=None,
	page_size=None,
	default_page_size: int = DEFAULT_PAGE_SIZE,
	max_page_size: int = MAX_PAGE_SIZE,
) -> PageRequest:
	"""Validate and clamp page/page_size coming from the request.

	Raises ValueError (with a message naming the parameter) for non-numbers.
	page < 1 becomes 1; page_size is clamped to 1..max_page_size.
	"""
	page_number = max(1, _to_int(page, "page", 1))
	size = _to_int(page_size, "page_size", default_page_size)
	size = min(max(1, size), max_page_size)
	return PageRequest(page=page_number, page_size=size)


def build_pagination(request: PageRequest, total: int) -> dict:
	"""The `pagination` block returned by every list endpoint."""
	total = max(0, int(total))
	total_pages = ceil(total / request.page_size) if total else 0
	return {
		"page": request.page,
		"page_size": request.page_size,
		"total": total,
		"total_pages": total_pages,
		"has_next": request.page < total_pages,
		"has_previous": request.page > 1,
	}
