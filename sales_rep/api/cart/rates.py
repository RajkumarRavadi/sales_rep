"""Keeps a price the rep typed on a line, over price lists and pricing rules.

ERPNext recalculates every line on each save: it looks the price up again and re-applies pricing
rules. That is what we want for normal lines (always the right price), but it would undo a price
the rep set by hand. So a line with `sales_rep_rate` gets that rate back after ERPNext's own
validation, with its pricing rules taken off, and the totals are worked out again.

Hooked on Quotation and Sales Order `validate` (see hooks.py), so it also holds when the office
edits the document in the desk, and when a cart quotation becomes a Sales Order.
"""

from frappe.utils import flt


def keep_rep_rates(doc, method=None):
	changed = False
	for item in doc.get("items") or []:
		rate = flt(item.get("sales_rep_rate"))
		if rate <= 0 or item.get("is_free_item"):
			continue
		if flt(item.rate) == rate and not item.get("pricing_rules"):
			continue
		item.pricing_rules = ""
		item.discount_percentage = 0
		item.discount_amount = 0
		item.margin_type = ""
		item.margin_rate_or_amount = 0
		item.rate = rate
		changed = True
	if changed:
		# Margin or discount is set back from the typed rate against the price list rate.
		doc.calculate_taxes_and_totals()
