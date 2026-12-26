"""Realistic sample data for trying the Sales Rep app end to end.

Creates (and reuses on a second run, so it is safe to run again):
    * 20 items in the "Electricals" item group
    * 4 selling price lists (Retail, Wholesale, Distributor, Project) with a price for every item
    * 10 customers with owner contact, address, price list, credit limit and best time to visit;
      6 of them assigned to the given rep's Sales Person
    * 1-4 submitted Sales Orders per customer spread over the last five months

    bench --site <site> execute sales_rep.setup.sample_data.create_sample_data \
        --kwargs "{'rep_user': 'pravas@example.com'}"

Remove everything it made (orders are cancelled first):

    bench --site <site> execute sales_rep.setup.sample_data.delete_sample_data
"""

import random

import frappe
from frappe.utils import add_days, flt, getdate

from sales_rep.utils.rep import get_rep_context

ITEM_GROUP = "Electricals"
ORDER_MARK = "SAMPLE"  # Sales Order.po_no prefix, so sample orders can be found and removed
SEED = 2026

ITEMS = [
	# code, name, retail price (INR)
	("EL-CW-15", "Copper wire 1.5 sq mm, 90 m", 1850),
	("EL-CW-25", "Copper wire 2.5 sq mm, 90 m", 2950),
	("EL-LED-09", "LED bulb 9 W", 95),
	("EL-LED-12", "LED bulb 12 W", 130),
	("EL-TUBE-20", "LED tube light 20 W", 320),
	("EL-PANEL-15", "LED panel light 15 W", 540),
	("EL-FAN-1200", "Ceiling fan 1200 mm", 2450),
	("EL-FAN-EXH", "Exhaust fan 150 mm", 1150),
	("EL-FAN-PED", "Pedestal fan 400 mm", 2890),
	("EL-SW-06", "Modular switch 6 A", 45),
	("EL-SW-16", "Modular switch 16 A", 85),
	("EL-SKT-06", "Socket 6 A, 3 pin", 75),
	("EL-MCB-16", "MCB 16 A single pole", 210),
	("EL-MCB-32", "MCB 32 A double pole", 640),
	("EL-RCCB-40", "RCCB 40 A, 30 mA", 1980),
	("EL-DB-08", "Distribution board 8 way", 1450),
	("EL-PIPE-20", "PVC conduit pipe 20 mm, 3 m", 60),
	("EL-EXT-04", "Extension board 4 way", 399),
	("EL-BELL", "Door bell, musical", 260),
	("EL-TAPE", "Insulation tape, 10 m", 18),
]

PRICE_LISTS = {"Retail": 1.0, "Wholesale": 0.9, "Distributor": 0.82, "Project": 0.86}

CUSTOMERS = [
	# name, group, territory, owner, mobile, address line 1, line 2, pincode, price list,
	# credit limit, best time to visit, assigned to the rep
	(
		"Sai Durga Electricals",
		"Retail Shops",
		"Vijayawada",
		"Durga Prasad",
		"9000000101",
		"12 Eluru Road",
		"Benz Circle",
		"520010",
		"Retail",
		100000,
		"After 11:00",
		True,
	),
	(
		"Krishna Traders",
		"Wholesalers",
		"Vijayawada",
		"Krishna Murthy",
		"9000000102",
		"8-2-14 Main Bazaar",
		"Gandhi Nagar",
		"520003",
		"Wholesale",
		300000,
		"Before 12:00",
		True,
	),
	(
		"Sri Lakshmi Electricals",
		"Retail Shops",
		"Vijayawada",
		"Lakshmi Devi",
		"9000000103",
		"22-5-7 Besant Road",
		"Gandhi Nagar",
		"520003",
		"Retail",
		80000,
		"After 16:00",
		True,
	),
	(
		"Bhavani Electricals",
		"Retail Shops",
		"Vijayawada",
		"Bhavani Shankar",
		"9000000104",
		"4-1-90 Kaleswara Rao Road",
		"One Town",
		"520001",
		"Retail",
		60000,
		None,
		True,
	),
	(
		"Ganesh Electricals",
		"Retail Shops",
		"Vijayawada",
		"Ganesh Rao",
		"9000000105",
		"Shop 11, Governorpet",
		None,
		"520002",
		"Retail",
		120000,
		"10:00 to 13:00",
		True,
	),
	(
		"Lakshya Builders",
		"Projects",
		"Vijayawada",
		"Ravi Teja",
		"9000000106",
		"Plot 45, Gollapudi",
		None,
		"521225",
		"Project",
		500000,
		"Call first",
		True,
	),
	(
		"Star Lighting House",
		"Retail Shops",
		"Vijayawada",
		"Salma Begum",
		"9000000107",
		"6-3-21 Moghalrajpuram",
		None,
		"520010",
		"Retail",
		70000,
		None,
		False,
	),
	(
		"Vasavi Traders",
		"Wholesalers",
		"Vijayawada",
		"Vasavi Kumar",
		"9000000108",
		"Auto Nagar Gate 2",
		None,
		"520007",
		"Distributor",
		400000,
		"After 15:00",
		False,
	),
	(
		"Venkat Hardware",
		"Retail Shops",
		"Guntur",
		"Venkat Reddy",
		"9000000109",
		"17-1-3 Labbipet",
		"Brodipet",
		"522002",
		"Retail",
		90000,
		None,
		False,
	),
	(
		"Amaravati Traders",
		"Wholesalers",
		"Guntur",
		"Srinivas Naidu",
		"9000000110",
		"Arundelpet 4th Lane",
		None,
		"522002",
		"Wholesale",
		250000,
		"Before 11:00",
		False,
	),
]


# ---------------------------------------------------------------- entry points


def create_sample_data(rep_user: str = "pravas@example.com") -> dict:
	company = frappe.defaults.get_global_default("company") or frappe.db.get_value("Company", {}, "name")
	if not company:
		frappe.throw("This site has no Company yet. Create one in ERPNext first.")
	currency = frappe.get_cached_value("Company", company, "default_currency")
	warehouse = _warehouse(company)
	sales_person = get_rep_context(rep_user).sales_person if frappe.db.exists("User", rep_user) else None

	items = _create_items(warehouse)
	_create_price_lists(currency)
	customers = _create_customers(company, sales_person)
	frappe.db.commit()

	orders, problems = _create_orders(company, warehouse, customers)
	frappe.db.commit()

	result = {
		"company": company,
		"items": len(items),
		"price_lists": list(PRICE_LISTS),
		"customers": len(customers),
		"assigned_to": sales_person,
		"orders_created": len(orders),
		"order_problems": problems,
		"note": None
		if sales_person
		else f"{rep_user} is not linked to a Sales Person, so no customer was assigned.",
	}
	print(frappe.as_json(result))
	return result


def delete_sample_data() -> None:
	for name in frappe.get_all("Sales Order", {"po_no": ["like", f"{ORDER_MARK}-%"]}, pluck="name"):
		doc = frappe.get_doc("Sales Order", name)
		if doc.docstatus == 1:
			doc.cancel()
		frappe.delete_doc("Sales Order", name, ignore_permissions=True, force=True)

	names = [c[0] for c in CUSTOMERS]
	for customer in frappe.get_all("Customer", {"customer_name": ["in", names]}, pluck="name"):
		for doctype in ("Address", "Contact"):
			for parent in frappe.get_all(
				"Dynamic Link",
				{"parenttype": doctype, "link_doctype": "Customer", "link_name": customer},
				pluck="parent",
			):
				frappe.delete_doc(doctype, parent, ignore_permissions=True, force=True)
		frappe.delete_doc("Customer", customer, ignore_permissions=True, force=True)

	codes = [i[0] for i in ITEMS]
	for price in frappe.get_all("Item Price", {"item_code": ["in", codes]}, pluck="name"):
		frappe.delete_doc("Item Price", price, ignore_permissions=True, force=True)
	for code in codes:
		if frappe.db.exists("Item", code):
			frappe.delete_doc("Item", code, ignore_permissions=True, force=True)
	for price_list in PRICE_LISTS:
		if frappe.db.exists("Price List", price_list) and not frappe.db.exists(
			"Item Price", {"price_list": price_list}
		):
			frappe.delete_doc("Price List", price_list, ignore_permissions=True, force=True)
	frappe.db.commit()
	print("Sample data removed.")


# ---------------------------------------------------------------- masters


def _root(doctype: str, parent_field: str) -> str | None:
	return frappe.db.get_value(doctype, {"is_group": 1, parent_field: ("is", "not set")}, "name")


def _ensure_tree_leaf(doctype: str, name: str, name_field: str, parent_field: str) -> str:
	if not frappe.db.exists(doctype, name):
		frappe.get_doc(
			{"doctype": doctype, name_field: name, parent_field: _root(doctype, parent_field), "is_group": 0}
		).insert(ignore_permissions=True)
	return name


def _warehouse(company: str) -> str | None:
	default = frappe.db.get_single_value("Stock Settings", "default_warehouse")
	if default and frappe.db.get_value("Warehouse", default, "company") == company:
		return default
	return frappe.db.get_value(
		"Warehouse", {"company": company, "is_group": 0}, "name", order_by="creation asc"
	)


def _create_items(warehouse: str | None) -> list[str]:
	group = _ensure_tree_leaf("Item Group", ITEM_GROUP, "item_group_name", "parent_item_group")
	uom = "Nos" if frappe.db.exists("UOM", "Nos") else frappe.db.get_value("UOM", {}, "name")
	codes = []
	for code, name, _price in ITEMS:
		if not frappe.db.exists("Item", code):
			frappe.get_doc(
				{
					"doctype": "Item",
					"item_code": code,
					"item_name": name,
					"description": name,
					"item_group": group,
					"stock_uom": uom,
					# Stock items need a warehouse on orders; without one, keep them non-stock.
					"is_stock_item": 1 if warehouse else 0,
					"is_sales_item": 1,
					"include_item_in_manufacturing": 0,
				}
			).insert(ignore_permissions=True)
		codes.append(code)
	return codes


def _create_price_lists(currency: str) -> None:
	for price_list, factor in PRICE_LISTS.items():
		if not frappe.db.exists("Price List", price_list):
			frappe.get_doc(
				{
					"doctype": "Price List",
					"price_list_name": price_list,
					"currency": currency,
					"selling": 1,
					"buying": 0,
					"enabled": 1,
				}
			).insert(ignore_permissions=True)
		for code, _name, retail in ITEMS:
			if not frappe.db.exists("Item Price", {"item_code": code, "price_list": price_list}):
				frappe.get_doc(
					{
						"doctype": "Item Price",
						"item_code": code,
						"price_list": price_list,
						"currency": currency,
						"price_list_rate": round(retail * factor, 2),
					}
				).insert(ignore_permissions=True)


def _create_customers(company: str, sales_person: str | None) -> list[dict]:
	has_visit_field = frappe.get_meta("Customer").has_field("sales_rep_best_visit_time")
	country = frappe.db.get_single_value("System Settings", "country") or "India"
	made = []
	for (
		name,
		group,
		territory,
		owner,
		mobile,
		line1,
		line2,
		pincode,
		price_list,
		limit,
		visit,
		assigned,
	) in CUSTOMERS:
		existing = frappe.db.get_value("Customer", {"customer_name": name}, "name")
		if existing:
			made.append({"name": existing, "price_list": price_list})
			continue
		doc = frappe.get_doc(
			{
				"doctype": "Customer",
				"customer_name": name,
				"customer_type": "Company",
				"customer_group": _ensure_tree_leaf(
					"Customer Group", group, "customer_group_name", "parent_customer_group"
				),
				"territory": _ensure_tree_leaf("Territory", territory, "territory_name", "parent_territory"),
				"default_price_list": price_list,
				"credit_limits": [{"company": company, "credit_limit": limit}],
				"sales_team": [{"sales_person": sales_person, "allocated_percentage": 100}]
				if assigned and sales_person
				else [],
			}
		)
		if has_visit_field and visit:
			doc.sales_rep_best_visit_time = visit
		doc.insert(ignore_permissions=True)

		first, _, last = owner.partition(" ")
		contact = frappe.get_doc(
			{
				"doctype": "Contact",
				"first_name": first,
				"last_name": last or None,
				"designation": "Owner",
				"phone_nos": [{"phone": f"+91{mobile}", "is_primary_mobile_no": 1}],
				"links": [{"link_doctype": "Customer", "link_name": doc.name}],
			}
		).insert(ignore_permissions=True)
		address = frappe.get_doc(
			{
				"doctype": "Address",
				"address_title": name,
				"address_type": "Billing",
				"address_line1": line1,
				"address_line2": line2,
				"city": territory,
				"state": "Andhra Pradesh",
				"pincode": pincode,
				"country": country,
				"links": [{"link_doctype": "Customer", "link_name": doc.name}],
			}
		).insert(ignore_permissions=True)
		frappe.db.set_value(
			"Customer",
			doc.name,
			{
				"customer_primary_contact": contact.name,
				"customer_primary_address": address.name,
				"mobile_no": f"+91{mobile}",
			},
			update_modified=False,
		)
		made.append({"name": doc.name, "price_list": price_list})
	return made


# ---------------------------------------------------------------- orders


def _create_orders(company: str, warehouse: str | None, customers: list[dict]) -> tuple[list[str], list[str]]:
	rng = random.Random(SEED)
	today = getdate()
	created, problems = [], []
	prices = {
		(row.item_code, row.price_list): flt(row.price_list_rate)
		for row in frappe.get_all(
			"Item Price",
			filters={"item_code": ["in", [i[0] for i in ITEMS]], "price_list": ["in", list(PRICE_LISTS)]},
			fields=["item_code", "price_list", "price_list_rate"],
		)
	}

	for index, customer in enumerate(customers):
		if frappe.db.exists(
			"Sales Order", {"customer": customer["name"], "po_no": ["like", f"{ORDER_MARK}-%"]}
		):
			continue  # already has sample orders
		count = rng.randint(1, 4)
		# Spread orders over the last ~150 days, newest last; some customers ordered recently.
		days_ago = sorted((rng.randint(0, 150) for _ in range(count)), reverse=True)
		for number, ago in enumerate(days_ago, 1):
			date = add_days(today, -ago)
			lines = rng.sample(ITEMS, rng.randint(2, 5))
			try:
				order = frappe.get_doc(
					{
						"doctype": "Sales Order",
						"company": company,
						"customer": customer["name"],
						"transaction_date": date,
						"delivery_date": add_days(date, 3),
						"selling_price_list": customer["price_list"],
						"po_no": f"{ORDER_MARK}-{index + 1:02d}-{number}",
						"items": [
							{
								"item_code": code,
								"qty": rng.choice([2, 4, 5, 10, 12, 20, 25, 50]),
								"rate": prices.get((code, customer["price_list"]), retail),
								"delivery_date": add_days(date, 3),
								"warehouse": warehouse,
							}
							for code, _name, retail in lines
						],
					}
				)
				order.insert(ignore_permissions=True)
				order.submit()
				frappe.db.commit()  # one order at a time, so a failure undoes only itself
				created.append(order.name)
			except Exception as error:  # keep going; report what failed
				frappe.db.rollback()
				problems.append(f"{customer['name']} order {number}: {str(error)[:200]}")
	return created, problems
