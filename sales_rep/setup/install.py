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
}


def setup_custom_fields():
	create_custom_fields(CUSTOM_FIELDS, update=True)
