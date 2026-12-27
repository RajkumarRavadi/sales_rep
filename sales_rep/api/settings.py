"""App settings the phone needs before it can show money: the company and how its currency is written.

    GET /api/method/sales_rep.api.settings.get_app_settings

Response:
    company          the company the rep works in (user default, else global default)
    currency         the company's default currency code, e.g. INR, USD, AED
    symbol           e.g. ₹, $, AED (falls back to the code)
    symbol_on_right  true for currencies written "100 kr"
    number_format    Frappe's pattern, e.g. "#,###.##" or "#,##,###.##" (Indian grouping) or "#.###,##":
                     the currency's own format, else System Settings > Number Format
    decimals         digits after the decimal separator in that pattern (0, 2 or 3)
    country          the company's country

Amounts in every other response are in the company currency unless they carry their own `currency`.
The app saves this after sign-in and asks again on each start, so a change in ERPNext shows up.
"""

import frappe

from sales_rep.utils.customer import company_currency, default_company
from sales_rep.utils.rep import require_sales_rep

DEFAULT_FORMAT = "#,###.##"


@frappe.whitelist(methods=["GET"])
def get_app_settings() -> dict:
	require_sales_rep()
	company = default_company()
	currency = company_currency(company) or frappe.db.get_default("currency")
	info = (
		frappe.get_cached_value(
			"Currency", currency, ["symbol", "symbol_on_right", "number_format"], as_dict=True
		)
		if currency
		else None
	) or frappe._dict()
	number_format = (
		info.number_format or frappe.db.get_single_value("System Settings", "number_format") or DEFAULT_FORMAT
	)
	return {
		"company": company,
		"currency": currency,
		"symbol": info.symbol or currency or "",
		"symbol_on_right": bool(info.symbol_on_right),
		"number_format": number_format,
		"decimals": decimals_of(number_format),
		"country": frappe.get_cached_value("Company", company, "country") if company else None,
	}


def decimals_of(number_format: str) -> int:
	"""'#,###.##' -> 2, '#.###,##' -> 2, '#,###.###' -> 3, '#,###' -> 0, '#.###' -> 0 (dot is grouping)."""
	last = max(number_format.rfind("."), number_format.rfind(","))
	if last < 0:
		return 0
	tail = number_format[last + 1 :]
	# A 3-digit tail after the only separator is grouping ("#.###", "#,###"), not decimals.
	separators = sum(number_format.count(c) for c in ".,")
	if len(tail) == 3 and separators == 1 and number_format not in ("#,###.###",):
		return 0
	return len(tail)
