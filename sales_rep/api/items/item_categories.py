"""Items > Categories: the item groups a rep can browse, with what is inside each.

    GET /api/method/sales_rep.api.items.item_categories.get_categories
        parent   optional: list the groups under this one (default: the top level under the root)

Response: {parent, data[], offers_running}
data rows: item_group, image, is_group, item_count (sellable items in the group and its sub-groups),
           sub_groups (names of up to 3 direct sub-groups, for "Bulbs, battens"). Empty groups are left out.
offers_running: number of selling Pricing Rules in force today.
"""

import frappe
from frappe import _
from frappe.query_builder.functions import Count

from sales_rep.api.items.common import active_rules, sellable
from sales_rep.utils.rep import require_sales_rep

SUB_GROUPS_SHOWN = 3


@frappe.whitelist(methods=["GET"])
def get_categories(parent=None) -> dict:
	require_sales_rep()
	today = frappe.utils.getdate()
	parent = (parent or "").strip() or frappe.db.get_value(
		"Item Group", {"is_group": 1, "parent_item_group": ("is", "not set")}, "name"
	)
	if not parent or not frappe.db.exists("Item Group", parent):
		frappe.throw(_("Item Group {0} does not exist").format(parent), frappe.ValidationError)

	groups = frappe.db.get_all(
		"Item Group",
		filters={"parent_item_group": parent},
		fields=["name", "image", "is_group", "lft", "rgt"],
		order_by="lft asc",
	)
	if not groups:
		return {"parent": parent, "data": [], "offers_running": len(active_rules(today))}

	# One query: sellable items per leaf group, then added up into each listed group by lft/rgt.
	item = frappe.qb.DocType("Item")
	ig = frappe.qb.DocType("Item Group")
	low, high = min(g.lft for g in groups), max(g.rgt for g in groups)
	counts = (
		frappe.qb.from_(item)
		.join(ig)
		.on(ig.name == item.item_group)
		.select(ig.lft, Count(item.name))
		.where(sellable(item, today) & (ig.lft >= low) & (ig.rgt <= high))
		.groupby(ig.lft)
		.run()
	)
	children = frappe.db.get_all(
		"Item Group",
		filters={"parent_item_group": ["in", [g.name for g in groups if g.is_group]] or [""]},
		fields=["parent_item_group", "name"],
		order_by="lft asc",
	)
	subs: dict[str, list[str]] = {}
	for child in children:
		subs.setdefault(child.parent_item_group, []).append(child.name)

	rows = []
	for g in groups:
		count = sum(n for lft, n in counts if g.lft <= lft <= g.rgt)
		if count:
			rows.append(
				{
					"item_group": g.name,
					"image": g.image or None,
					"is_group": bool(g.is_group),
					"item_count": count,
					"sub_groups": subs.get(g.name, [])[:SUB_GROUPS_SHOWN],
				}
			)
	return {"parent": parent, "data": rows, "offers_running": len(active_rules(today))}
