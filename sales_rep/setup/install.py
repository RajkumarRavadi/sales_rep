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
	]
}


def setup_custom_fields():
	create_custom_fields(CUSTOM_FIELDS, update=True)
