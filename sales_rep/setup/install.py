"""Things the app sets up in the site on install and on every migrate (idempotent)."""

from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

CUSTOM_FIELDS = {
	"Customer": [
		{
			"fieldname": "sales_rep_best_visit_time",
			"label": "Best time to visit",
			"fieldtype": "Data",
			"length": 60,
			"insert_after": "territory",
			"description": "Shown to sales reps in the app, e.g. After 11:00",
		}
	],
	"Sales Person": [
		{
			"fieldname": "sales_rep_goals_section",
			"fieldtype": "Section Break",
			"label": "Sales Rep app: monthly goals and bonuses",
			"insert_after": "commission_rate",
			"collapsible": 1,
		},
		{
			"fieldname": "sales_rep_monthly_visit_target",
			"label": "Visits per month",
			"fieldtype": "Int",
			"insert_after": "sales_rep_goals_section",
		},
		{
			"fieldname": "sales_rep_new_customer_target",
			"label": "New customers per month",
			"fieldtype": "Int",
			"insert_after": "sales_rep_monthly_visit_target",
		},
		{
			"fieldname": "sales_rep_goals_column",
			"fieldtype": "Column Break",
			"insert_after": "sales_rep_new_customer_target",
		},
		{
			"fieldname": "sales_rep_target_bonus",
			"label": "Bonus for reaching the monthly sales target",
			"fieldtype": "Currency",
			"insert_after": "sales_rep_goals_column",
		},
		{
			"fieldname": "sales_rep_new_customer_bonus",
			"label": "Bonus for reaching the new customer goal",
			"fieldtype": "Currency",
			"insert_after": "sales_rep_target_bonus",
		},
	],
	# The cart: a draft Quotation marked as the rep's cart for one customer (hidden from the Quotes tab).
	"Quotation": [
		{
			"fieldname": "sales_rep_is_cart",
			"label": "Sales Rep cart",
			"fieldtype": "Check",
			"insert_after": "order_type",
			"read_only": 1,
			"no_copy": 1,
			"hidden": 1,
			"description": "An open cart in the Sales Rep app. Cleared when the rep places it as an order or a quote.",
		},
		{
			"fieldname": "sales_rep_order_note",
			"label": "Note from the sales rep",
			"fieldtype": "Small Text",
			"insert_after": "sales_rep_is_cart",
		},
	],
	"Sales Order": [
		{
			"fieldname": "sales_rep_order_note",
			"label": "Note from the sales rep",
			"fieldtype": "Small Text",
			"insert_after": "order_type",
		},
	],
	# A price the rep typed for one line. Kept over price lists and pricing rules on every save.
	"Quotation Item": [
		{
			"fieldname": "sales_rep_rate",
			"label": "Rate set by sales rep",
			"fieldtype": "Currency",
			"options": "currency",
			"insert_after": "rate",
			"description": "Set in the Sales Rep app. When set, this rate is used instead of the price list and pricing rules.",
		},
	],
	"Sales Order Item": [
		{
			"fieldname": "sales_rep_rate",
			"label": "Rate set by sales rep",
			"fieldtype": "Currency",
			"options": "currency",
			"insert_after": "rate",
			"description": "Set in the Sales Rep app. When set, this rate is used instead of the price list and pricing rules.",
		},
	],
}


def setup_custom_fields():
	create_custom_fields(CUSTOM_FIELDS, update=True)
