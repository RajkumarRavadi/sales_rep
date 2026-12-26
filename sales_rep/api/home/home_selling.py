"""Home > Selling tab: this month so far against the same days of last month.

    GET /api/method/sales_rep.api.home.home_selling.get_selling
        item_group  (optional)  show only items in this group (sub-groups included)

Response: {header, period, groups[], items, currency, warning?}

period  from/to (1st of this month to today) and compare_from/compare_to (same days last month).
groups  the item groups in the rep's targets, or else the four best-selling groups this month:
        amount now, amount before, change % (null when nothing sold before).
items   the 5 best-selling items (in the chosen group, if any) with the same comparison;
        `total` is the group's total when a group is chosen.
"""

import frappe
from frappe import _

from sales_rep.api.home.header import company_currency, home_header
from sales_rep.utils.dates import month_start, percent_change, same_days_last_month
from sales_rep.utils.rep import require_linked_rep
from sales_rep.utils.sales import in_group, item_group_bounds, roll_up, sold_by_item, sold_by_item_group
from sales_rep.utils.targets import monthly_target

TOP_GROUPS = 4
TOP_ITEMS = 5


@frappe.whitelist(methods=["GET"])
def get_selling(item_group=None) -> dict:
	context, warning = require_linked_rep()
	today = frappe.utils.getdate()
	header = home_header(context, today)
	item_group = (item_group or "").strip() or None
	if item_group and not frappe.db.exists("Item Group", item_group):
		frappe.throw(_("Item Group {0} does not exist").format(item_group), frappe.ValidationError)

	start = month_start(today)
	before_start, before_end = same_days_last_month(today)
	period = {
		"from": str(start),
		"to": str(today),
		"compare_from": str(before_start),
		"compare_to": str(before_end),
	}
	if warning:
		return {"header": header, "warning": warning, "period": period, "groups": [], "items": {"rows": []}}

	person = context.sales_person
	now_groups = sold_by_item_group(person, start, today)
	before_groups = sold_by_item_group(person, before_start, before_end)
	groups = list(monthly_target(person, start)["groups"]) or [
		g for g, _a in sorted(now_groups.items(), key=lambda g: -g[1])[:TOP_GROUPS]
	]
	now_by, before_by = roll_up(now_groups, groups), roll_up(before_groups, groups)
	images = dict(
		frappe.db.get_all(
			"Item Group", filters={"name": ["in", groups or [""]]}, fields=["name", "image"], as_list=True
		)
	)

	now_items = sold_by_item(person, start, today)
	before_items = {i["item_code"]: i["amount"] for i in sold_by_item(person, before_start, before_end)}
	if item_group:
		bounds = item_group_bounds([item_group, *(i["item_group"] for i in now_items)])
		now_items = [i for i in now_items if in_group(i["item_group"], item_group, bounds)]
	item_images = dict(
		frappe.db.get_all(
			"Item",
			filters={"name": ["in", [i["item_code"] for i in now_items[:TOP_ITEMS]] or [""]]},
			fields=["name", "image"],
			as_list=True,
		)
	)

	return {
		"header": header,
		"period": period,
		"groups": [
			{
				"item_group": g,
				"image": images.get(g) or None,
				"amount": round(now_by[g], 2),
				"before": round(before_by[g], 2),
				"change": percent_change(now_by[g], before_by[g]),
			}
			for g in groups
		],
		"items": {
			"item_group": item_group,
			"total": round(sum(i["amount"] for i in now_items), 2) if item_group else None,
			"rows": [
				{
					"item_code": i["item_code"],
					"item_name": i["item_name"],
					"item_group": i["item_group"],
					"image": item_images.get(i["item_code"]) or None,
					"amount": round(i["amount"], 2),
					"before": round(before_items.get(i["item_code"], 0), 2),
					"change": percent_change(i["amount"], before_items.get(i["item_code"], 0)),
				}
				for i in now_items[:TOP_ITEMS]
			],
		},
		"currency": company_currency(),
	}
