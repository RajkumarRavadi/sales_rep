"""Small HTML for emailed reports. Values are escaped."""

from html import escape


def money(amount: float, currency: str | None = None) -> str:
	symbol = "₹" if (currency or "INR") == "INR" else f"{currency} "
	return f"{symbol}{amount:,.2f}".replace(".00", "")


def report_html(title: str, kind: str, report: dict, currency: str | None) -> str:
	if kind == "month":
		head, rows = ("Month", "Amount"), [(r["month"], money(r["amount"], currency)) for r in report["rows"]]
	elif kind == "customer":
		head, rows = (
			("Customer", "Orders", "Amount"),
			[
				(r["customer_name"] or r["customer"], str(r["orders"]), money(r["amount"], currency))
				for r in report["rows"]
			],
		)
	else:
		head, rows = (
			("Item group", "Share", "Amount"),
			[(r["item_group"], f"{r['share']}%", money(r["amount"], currency)) for r in report["rows"]],
		)
	cells = "".join(
		"<tr>"
		+ "".join(f'<td style="padding:6px 10px;border-bottom:1px solid #eee">{escape(c)}</td>' for c in row)
		+ "</tr>"
		for row in rows
	)
	header = "".join(f'<th style="text-align:left;padding:6px 10px">{escape(h)}</th>' for h in head)
	return (
		f"<h3>{escape(title)}</h3>"
		f'<table style="border-collapse:collapse"><thead><tr>{header}</tr></thead><tbody>{cells}</tbody></table>'
		f"<p><b>Total: {escape(money(report['total'], currency))}</b></p>"
	)
