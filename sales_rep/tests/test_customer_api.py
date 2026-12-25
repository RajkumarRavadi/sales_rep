"""Integration tests for the Customer List API (need a site with ERPNext).

bench --site <site> run-tests --module sales_rep.tests.test_customer_api
"""

import frappe
from frappe.tests import IntegrationTestCase

from sales_rep.api.customer import get_customers
from sales_rep.services.customer import list_customers
from sales_rep.setup.demo import create_customer, ensure_sales_person
from sales_rep.utils.pagination import PageRequest
from sales_rep.utils.rep import RepContext

PREFIX = "SR Test"
REP_USER = "sr-test-rep@example.com"
PLAIN_USER = "sr-test-plain@example.com"
ROW_FIELDS = {"customer", "customer_name", "mobile_no", "territory", "address", "city", "pincode", "image"}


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

		cls.rep = RepContext(user=REP_USER, employee=None, sales_person=cls.sales_person, is_manager=False)
		cls.mine = {cls.alpha, cls.bravo, cls.charlie, cls.delta, cls.echo}

	# ---------------------------------------------------------------- scoping

	def _all_pages(self, context, page_size=2, **kwargs):
		names, page = [], 1
		while True:
			rows, total = list_customers(context, PageRequest(page, page_size), **kwargs)
			if not rows:
				return names, total
			names += [r["customer"] for r in rows]
			page += 1

	def test_rep_sees_only_assigned_enabled_customers(self):
		names, total = self._all_pages(self.rep, search=PREFIX)
		self.assertEqual(set(names), self.mine)
		self.assertEqual(total, 5)

	def test_unlinked_rep_sees_nothing(self):
		unlinked = RepContext(user=REP_USER, employee=None, sales_person=None, is_manager=False)
		self.assertEqual(list_customers(unlinked, PageRequest(1, 20)), ([], 0))

	def test_manager_sees_other_reps_customers(self):
		manager = RepContext(user="Administrator", employee=None, sales_person=None, is_manager=True)
		names, _ = self._all_pages(manager, page_size=50, search=PREFIX)
		self.assertIn(self.foreign, names)
		self.assertNotIn(self.disabled, names)

	# ------------------------------------------------------------- pagination

	def test_pages_of_two_never_repeat_or_skip(self):
		names, total = self._all_pages(self.rep, page_size=2, search=PREFIX)
		self.assertEqual(len(names), total)
		self.assertEqual(len(names), len(set(names)))

	def test_page_past_the_end_is_empty_with_total(self):
		self.assertEqual(list_customers(self.rep, PageRequest(99, 20), search=PREFIX), ([], 5))

	def test_sort_by_name_is_alphabetical(self):
		rows, _ = list_customers(self.rep, PageRequest(1, 50), search=PREFIX, sort="name")
		titles = [r["customer_name"] for r in rows]
		self.assertEqual(titles, sorted(titles, key=str.lower))

	def test_sort_recent_puts_last_edited_first(self):
		frappe.db.set_value(
			"Customer", self.charlie, "modified", frappe.utils.add_days(frappe.utils.now(), 1)
		)
		rows, _ = list_customers(self.rep, PageRequest(1, 50), search=PREFIX, sort="recent")
		self.assertEqual(rows[0]["customer"], self.charlie)

	def test_unknown_sort_is_rejected(self):
		with self.assertRaises(ValueError):
			list_customers(self.rep, PageRequest(1, 20), sort="price")

	# ------------------------------------------------------------------ search

	def test_search_by_name_part_id_and_mobile(self):
		for term, expected in (
			("alpha st", self.alpha),
			(self.bravo, self.bravo),
			("9000000002", self.bravo),
		):
			rows, _ = list_customers(self.rep, PageRequest(1, 20), search=term)
			self.assertIn(expected, [r["customer"] for r in rows], term)

	def test_search_treats_wildcards_literally(self):
		rows, _ = list_customers(self.rep, PageRequest(1, 20), search="50%_Off")
		self.assertEqual([r["customer"] for r in rows], [self.delta])

	# ------------------------------------------------------------------- shape

	def test_rows_have_exactly_the_list_fields(self):
		rows, _ = list_customers(self.rep, PageRequest(1, 50), search=PREFIX)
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
		rows, _ = list_customers(self.rep, PageRequest(1, 50), search=PREFIX)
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

	def test_unlinked_rep_gets_empty_list_with_warning(self):
		frappe.set_user(REP_USER)
		response = get_customers()
		self.assertEqual(response["data"], [])
		self.assertEqual(response["pagination"]["total"], 0)
		self.assertIn("warning", response)

	def test_validation_errors(self):
		frappe.set_user("Administrator")
		with self.assertRaises(frappe.ValidationError):
			get_customers(page="abc")
		with self.assertRaises(frappe.ValidationError):
			get_customers(sort="price")

	def test_manager_response_shape(self):
		frappe.set_user("Administrator")
		response = get_customers(page="1", page_size="5")
		self.assertEqual(set(response), {"data", "pagination"})
		self.assertEqual(response["pagination"]["page_size"], 5)
		self.assertLessEqual(len(response["data"]), 5)
