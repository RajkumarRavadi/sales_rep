"""Customer queries for the Sales Rep app. No HTTP concerns here."""

import frappe
from frappe.query_builder import Order
from frappe.query_builder.functions import Count

from sales_rep.utils.pagination import PageRequest
from sales_rep.utils.rep import RepContext
from sales_rep.utils.text import like_pattern, short_address

SORTS = ("name", "recent")


def _base_query(context: RepContext, search: str | None):
	customer = frappe.qb.DocType("Customer")
	address = frappe.qb.DocType("Address")
	sales_team = frappe.qb.DocType("Sales Team")

	query = (
		frappe.qb.from_(customer)
		.left_join(address)
		.on((address.name == customer.customer_primary_address) & (address.disabled == 0))
		.where(customer.disabled == 0)
	)

	if not context.is_manager:
		assigned = (
			frappe.qb.from_(sales_team)
			.select(sales_team.parent)
			.where((sales_team.parenttype == "Customer") & (sales_team.sales_person == context.sales_person))
		)
		query = query.where(customer.name.isin(assigned))

	if search:
		pattern = like_pattern(search)
		query = query.where(
			customer.customer_name.like(pattern)
			| customer.name.like(pattern)
			| customer.mobile_no.like(pattern)
		)

	return query, customer, address


def list_customers(
	context: RepContext,
	page: PageRequest,
	search: str | None = None,
	sort: str = "name",
) -> tuple[list[dict], int]:
	"""Return (rows, total) for one page of the rep's customers.

	A rep with no Sales Person (and not a manager) sees nothing.
	"""
	if sort not in SORTS:
		raise ValueError(f"sort must be one of: {', '.join(SORTS)}")
	if not context.is_manager and not context.is_linked:
		return [], 0

	query, customer, address = _base_query(context, search)

	total = query.select(Count(customer.name)).run()[0][0]
	if not total or page.offset >= total:
		return [], total

	if sort == "recent":
		query = query.orderby(customer.modified, order=Order.desc)
	else:
		query = query.orderby(customer.customer_name, order=Order.asc)

	records = (
		query.select(
			customer.name.as_("customer"),
			customer.customer_name,
			customer.mobile_no,
			customer.territory,
			customer.image,
			address.address_line1,
			address.address_line2,
			address.city,
			address.pincode,
		)
		.orderby(customer.name, order=Order.asc)  # stable tie-break: pages never repeat rows
		.limit(page.page_size)
		.offset(page.offset)
		.run(as_dict=True)
	)

	_fill_missing_addresses(records)
	return [_to_row(record) for record in records], total


def _fill_missing_addresses(records: list[dict]) -> None:
	"""For customers without a primary address, use their first linked active Address."""
	missing = [r["customer"] for r in records if not r.get("address_line1")]
	if not missing:
		return

	address = frappe.qb.DocType("Address")
	link = frappe.qb.DocType("Dynamic Link")
	linked = (
		frappe.qb.from_(link)
		.join(address)
		.on(address.name == link.parent)
		.select(
			link.link_name.as_("customer"),
			address.address_line1,
			address.address_line2,
			address.city,
			address.pincode,
		)
		.where(
			(link.parenttype == "Address")
			& (link.link_doctype == "Customer")
			& (link.link_name.isin(missing))
			& (address.disabled == 0)
		)
		.orderby(address.creation, order=Order.asc)
		.run(as_dict=True)
	)

	first_by_customer: dict[str, dict] = {}
	for row in linked:
		first_by_customer.setdefault(row["customer"], row)

	for record in records:
		fallback = first_by_customer.get(record["customer"])
		if fallback and not record.get("address_line1"):
			for key in ("address_line1", "address_line2", "city", "pincode"):
				record[key] = fallback.get(key)


def _to_row(record: dict) -> dict:
	"""The exact list-row shape: 8 fields, nothing else."""
	return {
		"customer": record["customer"],
		"customer_name": record.get("customer_name"),
		"mobile_no": record.get("mobile_no") or None,
		"territory": record.get("territory") or None,
		"address": short_address(record.get("address_line1"), record.get("address_line2")),
		"city": record.get("city") or None,
		"pincode": record.get("pincode") or None,
		"image": record.get("image") or None,
	}
