"""Speeds up "sales by rep": every Home and Results query filters Sales Team by sales person."""

import frappe


def execute():
	frappe.db.add_index("Sales Team", ["sales_person", "parenttype"], "sales_rep_sales_person_parenttype")
