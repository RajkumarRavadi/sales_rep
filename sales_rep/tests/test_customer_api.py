"""Integration tests for the Customer List API (need a site with ERPNext).

bench --site <site> run-tests --module sales_rep.tests.test_customer_api
"""

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, getdate

from sales_rep.api.customer import get_customers
from sales_rep.services.customer import list_customers
from sales_rep.setup.demo import create_customer, ensure_sales_person
from sales_rep.utils.pagination import PageRequest

PREFIX = "SR Test"
REP_USER = "sr-test-rep@example.com"
PLAIN_USER = "sr-test-plain@example.com"
ROW_FIELDS = {
	"customer",
	"customer_name",
	"mobile_no",
	"territory",
	"address",
	"city",
	"pincode",
	"image",
	"overdue_amount",
	"overdue_days",
	"last_order_date",
	"days_since_last_order",
	"orders_last_30_days",
}
TODAY = getdate()  # real today, so the endpoint test (which uses today) agrees


def insert_invoice(customer, outstanding, due_date, docstatus=1):
	"""Bare submitted Sales Invoice row: only the fields the list reads (no GL, no items)."""
	doc = frappe.get_doc(
		{
			"doctype": "Sales Invoice",
			"customer": customer,
			"posting_date": add_days(due_date, -30),
			"due_date": due_date,
			"outstanding_amount": outstanding,
			"grand_total": outstanding,
			"docstatus": docstatus,
		}
	)
	doc.name = frappe.generate_hash(length=12)
	doc.db_insert()
	return doc.name


def insert_order(customer, transaction_date, docstatus=1):
	"""Bare submitted Sales Order row: only the fields the list reads."""
	doc = frappe.get_doc(
		{
			"doctype": "Sales Order",
			"customer": customer,
			"transaction_date": transaction_date,
			"delivery_date": transaction_date,
			"docstatus": docstatus,
		}
	)
	doc.name = frappe.generate_hash(length=12)
	doc.db_insert()
	return doc.name


class TestCustomerList(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.sales_person = ensure_sales_person(f"{PREFIX} Rep")
		cls.other_person = ensure_sales_person(f"{PREFIX} Other Rep")

		def make(name, person, **kwargs):
			return create_customer(f"{PREFIX} - {name}", person, **kwargs)

		cls.alpha = make(
			"Alpha Stores",
			cls.sales_person,
			mobile_no="9000000001",
			address={
				"address_line1": "1 Main Road",
				"address_line2": "Block A",
				"city": "Vijayawada",
				"pincode": "520001",
			},
		)
		cls.bravo = make("Bravo Traders", cls.sales_person, mobile_no="9000000002")  # no address
		cls.charlie = make(
			"Charlie Agencies",
			cls.sales_person,
			address={"address_line1": "3 Ring Road", "city": "Guntur"},
			primary_address=False,  # linked address only, no primary
		)
		cls.delta = make("Delta 50%_Off Mart", cls.sales_person)
		cls.echo = make("Echo Wholesale", cls.sales_person)
		cls.foreign = make("Foreign Customer", cls.other_person)
		cls.disabled = make("Disabled Customer", cls.sales_person)
		frappe.db.set_value("Customer", cls.disabled, "disabled", 1)

		cls.mine = {cls.alpha, cls.bravo, cls.charlie, cls.delta, cls.echo}

	# ---------------------------------------------------------------- scoping

	def _all_pages(self, sales_person=None, page_size=2, **kwargs):
		names, page = [], 1
		while True:
			rows, total = list_customers(PageRequest(page, page_size), sales_person=sales_person, **kwargs)
			if not rows:
				return names, total
			names += [r["customer"] for r in rows]
			page += 1

	def test_filter_returns_only_that_sales_persons_enabled_customers(self):
		names, total = self._all_pages(self.sales_person, search=PREFIX)
		self.assertEqual(set(names), self.mine)
		self.assertEqual(total, 5)

	def test_no_filter_returns_all_enabled_customers(self):
		names, total = self._all_pages(None, page_size=50, search=PREFIX)
		self.assertEqual(set(names), self.mine | {self.foreign})
		self.assertEqual(total, 6)

	def test_filter_by_other_sales_person(self):
		names, _ = self._all_pages(self.other_person, page_size=50, search=PREFIX)
		self.assertEqual(names, [self.foreign])

	# ------------------------------------------------------------- pagination

	def test_pages_of_two_never_repeat_or_skip(self):
		names, total = self._all_pages(self.sales_person, page_size=2, search=PREFIX)
		self.assertEqual(len(names), total)
		self.assertEqual(len(names), len(set(names)))

	def test_page_past_the_end_is_empty_with_total(self):
		self.assertEqual(
			list_customers(sales_person=self.sales_person, page=PageRequest(99, 20), search=PREFIX), ([], 5)
		)

	def test_sort_by_name_is_alphabetical(self):
		rows, _ = list_customers(
			sales_person=self.sales_person, page=PageRequest(1, 50), search=PREFIX, sort="name"
		)
		titles = [r["customer_name"] for r in rows]
		self.assertEqual(titles, sorted(titles, key=str.lower))

	def test_sort_recent_puts_last_edited_first(self):
		frappe.db.set_value(
			"Customer", self.charlie, "modified", frappe.utils.add_days(frappe.utils.now(), 1)
		)
		rows, _ = list_customers(
			sales_person=self.sales_person, page=PageRequest(1, 50), search=PREFIX, sort="recent"
		)
		self.assertEqual(rows[0]["customer"], self.charlie)

	def test_unknown_sort_is_rejected(self):
		with self.assertRaises(ValueError):
			list_customers(sales_person=self.sales_person, page=PageRequest(1, 20), sort="price")

	# ------------------------------------------------------------------ search

	def test_search_by_name_part_id_and_mobile(self):
		for term, expected in (
			("alpha st", self.alpha),
			(self.bravo, self.bravo),
			("9000000002", self.bravo),
		):
			rows, _ = list_customers(sales_person=self.sales_person, page=PageRequest(1, 20), search=term)
			self.assertIn(expected, [r["customer"] for r in rows], term)

	def test_search_treats_wildcards_literally(self):
		rows, _ = list_customers(sales_person=self.sales_person, page=PageRequest(1, 20), search="50%_Off")
		self.assertEqual([r["customer"] for r in rows], [self.delta])

	# ------------------------------------------------------------------- shape

	def test_rows_have_exactly_the_list_fields(self):
		rows, _ = list_customers(sales_person=self.sales_person, page=PageRequest(1, 50), search=PREFIX)
		for row in rows:
			self.assertEqual(set(row), ROW_FIELDS)

	def test_primary_address_is_one_line(self):
		row = self._row(self.alpha)
		self.assertEqual(row["address"], "1 Main Road, Block A")
		self.assertEqual((row["city"], row["pincode"]), ("Vijayawada", "520001"))

	def test_falls_back_to_linked_address(self):
		row = self._row(self.charlie)
		self.assertEqual((row["address"], row["city"]), ("3 Ring Road", "Guntur"))

	def test_customer_without_address_has_nulls(self):
		row = self._row(self.bravo)
		self.assertEqual((row["address"], row["city"], row["pincode"]), (None, None, None))

	def _row(self, customer):
		rows, _ = list_customers(sales_person=self.sales_person, page=PageRequest(1, 50), search=PREFIX)
		return next(r for r in rows if r["customer"] == customer)


class TestCustomerEndpoint(IntegrationTestCase):
	"""The HTTP-facing function: permissions, validation and response shape."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		for email, roles in ((REP_USER, ["Sales Rep"]), (PLAIN_USER, [])):
			if not frappe.db.exists("User", email):
				user = frappe.get_doc({"doctype": "User", "email": email, "first_name": email.split("@")[0]})
				user.flags.no_welcome_mail = True
				user.insert(ignore_permissions=True)
				for role in roles:
					user.add_roles(role)

	def tearDown(self):
		frappe.set_user("Administrator")

	def test_plain_user_is_refused(self):
		frappe.set_user(PLAIN_USER)
		with self.assertRaises(frappe.PermissionError):
			get_customers()

	def test_rep_gets_all_customers_by_default(self):
		frappe.set_user(REP_USER)
		response = get_customers(page_size="1")
		self.assertNotIn("warning", response)
		self.assertGreaterEqual(response["pagination"]["total"], 1)

	def test_unlinked_rep_asking_for_me_gets_warning(self):
		frappe.set_user(REP_USER)
		response = get_customers(sales_person="me")
		self.assertEqual(response["data"], [])
		self.assertEqual(response["pagination"]["total"], 0)
		self.assertIn("warning", response)

	def test_named_sales_person_filter(self):
		frappe.set_user("Administrator")
		person = ensure_sales_person(f"{PREFIX} Rep")
		response = get_customers(sales_person=person, search=PREFIX, page_size="50")
		self.assertEqual(response["filters"], {"sales_person": person, "overdue": False})
		self.assertEqual(response["pagination"]["total"], 5)

	def test_unknown_sales_person_is_rejected(self):
		frappe.set_user("Administrator")
		with self.assertRaises(frappe.ValidationError):
			get_customers(sales_person="No Such Person 404")

	def test_validation_errors(self):
		frappe.set_user("Administrator")
		with self.assertRaises(frappe.ValidationError):
			get_customers(page="abc")
		with self.assertRaises(frappe.ValidationError):
			get_customers(sort="price")
		with self.assertRaises(frappe.ValidationError):
			get_customers(overdue="maybe")

	def test_manager_response_shape(self):
		frappe.set_user("Administrator")
		response = get_customers(page="1", page_size="5")
		self.assertEqual(set(response), {"data", "pagination", "filters"})
		self.assertEqual(response["pagination"]["page_size"], 5)
		self.assertLessEqual(len(response["data"]), 5)


class TestCustomerFigures(IntegrationTestCase):
	"""Overdue, last order and recent-order figures, and the overdue filter."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.person = ensure_sales_person(f"{PREFIX} Figures Rep")
		cls.other = ensure_sales_person(f"{PREFIX} Figures Other")
		cls.late = create_customer(f"{PREFIX} Fig - Late Payer", cls.person)
		cls.good = create_customer(f"{PREFIX} Fig - Good Payer", cls.person)
		cls.late_other = create_customer(f"{PREFIX} Fig - Late Other Rep", cls.other)

		# late: two overdue invoices (oldest due 25 days ago), one not yet due, one paid, one draft
		insert_invoice(cls.late, 1000, add_days(TODAY, -25))
		insert_invoice(cls.late, 500.5, add_days(TODAY, -3))
		insert_invoice(cls.late, 9999, add_days(TODAY, 5))  # not due yet
		insert_invoice(cls.late, 0, add_days(TODAY, -40))  # fully paid
		insert_invoice(cls.late, 7777, add_days(TODAY, -40), docstatus=0)  # draft
		insert_invoice(cls.late_other, 200, add_days(TODAY, -1))
		insert_invoice(cls.good, 300, add_days(TODAY, 10))  # outstanding but not overdue

		# orders: late has 2 in the window + 1 older; good only an old one; a draft is ignored
		insert_order(cls.late, add_days(TODAY, -2))
		insert_order(cls.late, add_days(TODAY, -30))  # first day of the window counts
		insert_order(cls.late, add_days(TODAY, -31))
		insert_order(cls.good, add_days(TODAY, -90))
		insert_order(cls.good, add_days(TODAY, -1), docstatus=0)  # draft

	def _rows(self, **kwargs):
		kwargs.setdefault("search", f"{PREFIX} Fig")
		rows, total = list_customers(PageRequest(1, 50), today=TODAY, **kwargs)
		return {r["customer"]: r for r in rows}, total

	def test_figures_per_customer(self):
		rows, _ = self._rows()
		late, good = rows[self.late], rows[self.good]
		self.assertEqual(late["overdue_amount"], 1500.5)
		self.assertEqual(late["overdue_days"], 25)
		self.assertEqual(late["last_order_date"], str(add_days(TODAY, -2)))
		self.assertEqual(late["days_since_last_order"], 2)
		self.assertEqual(late["orders_last_30_days"], 2)
		self.assertEqual(good["overdue_amount"], 0)
		self.assertEqual(good["overdue_days"], 0)
		self.assertEqual(good["days_since_last_order"], 90)
		self.assertEqual(good["orders_last_30_days"], 0)

	def test_customer_without_orders(self):
		rows, _ = self._rows()
		other = rows[self.late_other]
		self.assertIsNone(other["last_order_date"])
		self.assertIsNone(other["days_since_last_order"])
		self.assertEqual(other["orders_last_30_days"], 0)

	def test_overdue_filter_alone(self):
		rows, total = self._rows(overdue_only=True)
		self.assertEqual(set(rows), {self.late, self.late_other})
		self.assertEqual(total, 2)

	def test_overdue_filter_with_sales_person(self):
		rows, total = self._rows(overdue_only=True, sales_person=self.person)
		self.assertEqual(set(rows), {self.late})
		self.assertEqual(total, 1)

	def test_sort_by_overdue_amount(self):
		rows, _ = list_customers(PageRequest(1, 50), search=f"{PREFIX} Fig", sort="overdue", today=TODAY)
		self.assertEqual([r["customer"] for r in rows], [self.late, self.late_other, self.good])

	def test_endpoint_overdue_flag(self):
		frappe.set_user("Administrator")
		response = get_customers(overdue="1", sales_person=self.person, search=f"{PREFIX} Fig")
		self.assertEqual(response["filters"], {"sales_person": self.person, "overdue": True})
		self.assertEqual(response["pagination"]["total"], 1)
