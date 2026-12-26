"""Pure unit tests for list text helpers: no site or database needed."""

import unittest

from sales_rep.utils.text import MAX_SEARCH_LENGTH, clean_search, like_pattern, short_address


class TestCleanSearch(unittest.TestCase):
	def test_empty_becomes_none(self):
		for value in (None, "", "   "):
			self.assertIsNone(clean_search(value))

	def test_trims_and_caps(self):
		self.assertEqual(clean_search("  lakshmi "), "lakshmi")
		self.assertEqual(len(clean_search("x" * 500)), MAX_SEARCH_LENGTH)


class TestLikePattern(unittest.TestCase):
	def test_contains(self):
		self.assertEqual(like_pattern("abc"), "%abc%")

	def test_escapes_wildcards(self):
		self.assertEqual(like_pattern("50%_off"), "%50\\%\\_off%")
		self.assertEqual(like_pattern("a\\b"), "%a\\\\b%")


class TestShortAddress(unittest.TestCase):
	def test_both_lines(self):
		self.assertEqual(
			short_address("12-4-56, Eluru Road", "Governorpet"), "12-4-56, Eluru Road, Governorpet"
		)

	def test_skips_blanks(self):
		self.assertEqual(short_address("Main Road", None), "Main Road")
		self.assertEqual(short_address("  ", "Line 2"), "Line 2")
		self.assertIsNone(short_address(None, ""))


if __name__ == "__main__":
	unittest.main()


class TestParseFlag(unittest.TestCase):
	def test_true_and_false_values(self):
		from sales_rep.utils.text import parse_flag

		for value in ("1", "true", "Yes", " on ", True):
			self.assertTrue(parse_flag(value, "overdue"))
		for value in (None, "", "0", "false", "NO", "off", False):
			self.assertFalse(parse_flag(value, "overdue"))

	def test_rejects_other_values(self):
		from sales_rep.utils.text import parse_flag

		with self.assertRaisesRegex(ValueError, "overdue"):
			parse_flag("maybe", "overdue")
