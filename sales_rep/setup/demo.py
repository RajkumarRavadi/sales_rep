"""Demo data for trying the Sales Rep app, and fixtures for its tests.

Link a rep and give them a few customers (safe to run again; it reuses what exists):

    bench --site <site> execute sales_rep.setup.demo.create_demo_data \
        --kwargs "{'user': 'pravas@example.com'}"

Remove it again:

    bench --site <site> execute sales_rep.setup.demo.delete_demo_data
"""

import frappe
from frappe.utils import add_years, getdate, today

DEMO_PREFIX = "SR Demo"
DEMO_CUSTOMER_GROUP = f"{DEMO_PREFIX} Customers"
DEMO_TERRITORY = f"{DEMO_PREFIX} Territory"

DEMO_CUSTOMERS = [
	# name, mobile, address line 1, line 2, city, pincode, assigned to the rep
	("Sri Lakshmi Traders", "9876500001", "12-4-56, Eluru Road", "Governorpet", "Vijayawada", "520002", True),
	("Annapurna Kirana Store", "9876500002", "Shop 4, Benz Circle", None, "Vijayawada", "520010", True),
	("Venkateswara Agencies", "9876500003", "27-1-9, MG Road", "Labbipet", "Vijayawada", "520010", True),
	("Sai Ram General Stores", "9876500004", None, None, None, None, True),  # no address
	("Krishna Wholesale", "9876500005", "Main Bazaar", None, "Guntur", "522003", True),
	("Not Assigned Distributors", "9876500006", "Ring Road", None, "Guntur", "522006", False),
]


# ---------------------------------------------------------------- masters


def ensure_customer_group(name: str = DEMO_CUSTOMER_GROUP) -> str:
	"""A non-group Customer Group (ERPNext refuses group nodes on Customer)."""
	if not frappe.db.exists("Customer Group", name):
		frappe.get_doc(
			{
				"doctype": "Customer Group",
				"customer_group_name": name,
				"parent_customer_group": _root("Customer Group", "parent_customer_group"),
				"is_group": 0,
			}
		).insert(ignore_permissions=True)
	return name


def ensure_territory(name: str = DEMO_TERRITORY) -> str:
	if not frappe.db.exists("Territory", name):
		frappe.get_doc(
			{
				"doctype": "Territory",
				"territory_name": name,
				"parent_territory": _root("Territory", "parent_territory"),
				"is_group": 0,
			}
		).insert(ignore_permissions=True)
	return name


def ensure_sales_person(name: str, employee: str | None = None) -> str:
	if not frappe.db.exists("Sales Person", name):
		frappe.get_doc(
			{
				"doctype": "Sales Person",
				"sales_person_name": name,
				"parent_sales_person": _root("Sales Person", "parent_sales_person"),
				"is_group": 0,
				"enabled": 1,
				"employee": employee,
			}
		).insert(ignore_permissions=True)
	elif employee:
		frappe.db.set_value("Sales Person", name, {"employee": employee, "enabled": 1})
	return name


def ensure_employee(user: str, first_name: str) -> str | None:
	"""Active Employee linked to the user; None when the site has no Company yet."""
	existing = frappe.db.get_value("Employee", {"user_id": user}, "name")
	if existing:
		frappe.db.set_value("Employee", existing, "status", "Active")
		return existing
	company = frappe.defaults.get_global_default("company") or frappe.db.get_value("Company", {}, "name")
	if not company:
		return None
	gender = frappe.db.get_value("Gender", {}, "name") or _ensure_gender()
	employee = frappe.get_doc(
		{
			"doctype": "Employee",
			"first_name": first_name,
			"company": company,
			"status": "Active",
			"gender": gender,
			"date_of_birth": add_years(getdate(today()), -25),
			"date_of_joining": today(),
			"user_id": user,
		}
	).insert(ignore_permissions=True)
	return employee.name


# --------------------------------------------------------------- customers


def create_customer(
	customer_name: str,
	sales_person: str | None,
	mobile_no: str | None = None,
	address: dict | None = None,
	primary_address: bool = True,
) -> str:
	"""Create (or reuse) a customer, optionally assigned and with an address."""
	name = frappe.db.get_value("Customer", {"customer_name": customer_name}, "name")
	if not name:
		doc = frappe.get_doc(
			{
				"doctype": "Customer",
				"customer_name": customer_name,
				"customer_type": "Company",
				"customer_group": ensure_customer_group(),
				"territory": ensure_territory(),
				"mobile_no": mobile_no,
				"sales_team": (
					[{"sales_person": sales_person, "allocated_percentage": 100}] if sales_person else []
				),
			}
		).insert(ignore_permissions=True)
		name = doc.name
		if mobile_no:  # Read Only on the form; set directly so lists can show it
			frappe.db.set_value("Customer", name, "mobile_no", mobile_no, update_modified=False)

	if address and address.get("address_line1"):
		address_name = _ensure_address(name, customer_name, address)
		if primary_address:
			frappe.db.set_value("Customer", name, "customer_primary_address", address_name)
	return name


def _ensure_address(customer: str, title: str, address: dict) -> str:
	existing = frappe.db.get_value(
		"Dynamic Link",
		{"parenttype": "Address", "link_doctype": "Customer", "link_name": customer},
		"parent",
	)
	if existing:
		return existing
	doc = frappe.get_doc(
		{
			"doctype": "Address",
			"address_title": title,
			"address_type": "Billing",
			"address_line1": address["address_line1"],
			"address_line2": address.get("address_line2"),
			"city": address.get("city") or "Vijayawada",
			"pincode": address.get("pincode"),
			"country": address.get("country") or _default_country(),
			"links": [{"link_doctype": "Customer", "link_name": customer}],
		}
	).insert(ignore_permissions=True)
	return doc.name


# ------------------------------------------------------------- entry point


def create_demo_data(user: str = "pravas@example.com") -> dict:
	"""Link `user` to an Employee + Sales Person and give them demo customers."""
	if not frappe.db.exists("User", user):
		frappe.throw(f"User {user} does not exist")

	first_name = frappe.db.get_value("User", user, "first_name") or user.split("@")[0]
	employee = ensure_employee(user, first_name)
	sales_person = ensure_sales_person(f"{DEMO_PREFIX} {first_name}", employee)

	customers = []
	for name, mobile, line1, line2, city, pincode, assigned in DEMO_CUSTOMERS:
		customers.append(
			create_customer(
				f"{DEMO_PREFIX} - {name}",
				sales_person if assigned else None,
				mobile_no=mobile,
				address={"address_line1": line1, "address_line2": line2, "city": city, "pincode": pincode},
			)
		)

	frappe.db.commit()
	result = {
		"user": user,
		"employee": employee,
		"sales_person": sales_person,
		"customers": customers,
		"note": None if employee else "No Company on this site yet: create one, then run this again.",
	}
	print(frappe.as_json(result))
	return result


def delete_demo_data() -> None:
	"""Remove demo customers, their addresses and the demo Sales People."""
	for customer in frappe.get_all(
		"Customer", {"customer_name": ["like", f"{DEMO_PREFIX} - %"]}, pluck="name"
	):
		for address in frappe.get_all(
			"Dynamic Link",
			{"parenttype": "Address", "link_doctype": "Customer", "link_name": customer},
			pluck="parent",
		):
			frappe.delete_doc("Address", address, ignore_permissions=True, force=True)
		frappe.delete_doc("Customer", customer, ignore_permissions=True, force=True)
	for person in frappe.get_all("Sales Person", {"name": ["like", f"{DEMO_PREFIX} %"]}, pluck="name"):
		frappe.delete_doc("Sales Person", person, ignore_permissions=True, force=True)
	frappe.db.commit()


# ---------------------------------------------------------------- helpers


def _root(doctype: str, parent_field: str) -> str | None:
	return frappe.db.get_value(doctype, {"is_group": 1, parent_field: ("is", "not set")}, "name")


def _default_country() -> str:
	return frappe.db.get_single_value("System Settings", "country") or "India"


def _ensure_gender() -> str:
	frappe.get_doc({"doctype": "Gender", "gender": "Male"}).insert(ignore_permissions=True)
	return "Male"
