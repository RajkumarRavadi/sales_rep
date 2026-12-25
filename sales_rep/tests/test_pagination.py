"""Pure unit tests: no site or database needed.

Run inside the bench:  bench --site <site> run-tests --app sales_rep
Run standalone:        python -m unittest sales_rep.tests.test_pagination
"""

import unittest

from sales_rep.utils.pagination import (
	MAX_PAGE_SIZE,
	PageRequest,
	build_pagination,
	parse_page_request,
)


class TestParsePageRequest(unittest.TestCase):
	def test_defaults(self):
		self.assertEqual(parse_page_request(), PageRequest(page=1, page_size=20))

	def test_strings_from_query_string(self):
		self.assertEqual(parse_page_request("3", " 10 "), PageRequest(page=3, page_size=10))

	def test_page_below_one_becomes_one(self):
		self.assertEqual(parse_page_request(0, 10).page, 1)
		self.assertEqual(parse_page_request(-5, 10).page, 1)

	def test_page_size_is_clamped(self):
		self.assertEqual(parse_page_request(1, 0).page_size, 1)
		self.assertEqual(parse_page_request(1, 500).page_size, MAX_PAGE_SIZE)

	def test_rejects_non_numbers_naming_the_parameter(self):
		with self.assertRaisesRegex(ValueError, "^page "):
			parse_page_request("two", 10)
		with self.assertRaisesRegex(ValueError, "^page_size "):
			parse_page_request(1, "ten")
		with self.assertRaises(ValueError):
			parse_page_request(1.5, 10)
		with self.assertRaises(ValueError):
			parse_page_request(True, 10)

	def test_offset(self):
		self.assertEqual(PageRequest(page=1, page_size=20).offset, 0)
		self.assertEqual(PageRequest(page=3, page_size=20).offset, 40)


class TestBuildPagination(unittest.TestCase):
	def test_pages_of_two_over_five(self):
		pages = [build_pagination(PageRequest(p, 2), 5) for p in (1, 2, 3)]
		self.assertEqual([p["total_pages"] for p in pages], [3, 3, 3])
		self.assertEqual([p["has_next"] for p in pages], [True, True, False])
		self.assertEqual([p["has_previous"] for p in pages], [False, True, True])

	def test_empty(self):
		self.assertEqual(
			build_pagination(PageRequest(1, 20), 0),
			{
				"page": 1,
				"page_size": 20,
				"total": 0,
				"total_pages": 0,
				"has_next": False,
				"has_previous": False,
			},
		)

	def test_page_past_the_end(self):
		result = build_pagination(PageRequest(99, 20), 57)
		self.assertEqual(result["total"], 57)
		self.assertEqual(result["total_pages"], 3)
		self.assertFalse(result["has_next"])
		self.assertTrue(result["has_previous"])

	def test_exact_multiple(self):
		self.assertEqual(build_pagination(PageRequest(2, 20), 40)["total_pages"], 2)
		self.assertFalse(build_pagination(PageRequest(2, 20), 40)["has_next"])


if __name__ == "__main__":
	unittest.main()
