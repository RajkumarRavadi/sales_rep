"""How ERPNext order and invoice states map to the app's status. Pure Python, no Frappe."""

from datetime import date

from sales_rep.utils.dates import to_date

ORDER_STATUSES = ("placed", "partly_delivered", "delivered", "on_hold", "closed")
INVOICE_STATUSES = ("return", "paid", "overdue", "due")


def order_app_status(status: str | None, per_delivered) -> str:
	"""Sales Order -> placed | partly_delivered | delivered | on_hold | closed."""
	delivered = float(per_delivered or 0)
	if delivered >= 100 or status == "Completed":
		return "delivered"
	if status == "On Hold":
		return "on_hold"
	if status == "Closed":
		return "closed"
	if delivered > 0:
		return "partly_delivered"
	return "placed"


def invoice_app_status(is_return, outstanding_amount, due_date, today: date) -> tuple[str, int | None]:
	"""Sales Invoice -> (return | paid | overdue | due, days_late or None)."""
	if is_return:
		return "return", None
	if float(outstanding_amount or 0) <= 0:
		return "paid", None
	due = to_date(due_date)
	if due and due < today:
		return "overdue", (today - due).days
	return "due", None
