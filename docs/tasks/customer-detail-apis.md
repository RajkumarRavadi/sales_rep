# Task: Customer detail APIs (Overview + Transactions)

You are working in the Frappe app **`sales_rep`** (repo `github.com/RajkumarRavadi/sales_rep`,
branch `main`), installed on **ERPNext v16 / Frappe v16**. The app powers the Plusone Sales Rep
mobile app. Login and the customer list already work; your job is the **customer detail screen**.

Build **two endpoints**, plus a small restructure:

| # | Endpoint | Screen tabs it serves |
|---|---|---|
| 1 | `sales_rep.api.customers.customer_details.get_customer_overview` | **About** + **Insights** (one call) |
| 2 | `sales_rep.api.customers.customer_transactions.get_customer_transactions` | **Transactions**: `type=orders` or `type=invoices`, paginated |

The detail screen is split this way on purpose: the overview loads once when the screen opens,
and transactions load per tab and page as the user scrolls. Each call must stay fast (target
under 500 ms on a customer with a few thousand documents).

---

## 0. Ground rules (read first)

1. **Never modify Frappe or ERPNext core.** Only add code inside `sales_rep`. Calling public
   ERPNext/Frappe functions is fine. New fields go in as **Custom Fields** shipped by this app
   (see 2.6).
2. **One file per API area, all of its logic in that file.** The endpoint function, its input
   validation, its queries and its response shaping live together in that file, so one file is
   all you open to debug an endpoint. Only truly generic helpers stay shared in `sales_rep/utils/`
   (pagination, text, dates, rep context). Don't create new `services/` modules for these endpoints.
3. **Read-only.** These endpoints never write data (apart from what the auth hook already does).
4. Code style matches the repo: tabs, ruff with `target-version = "py310"`
   (`ruff check` and `ruff format` must pass), `frappe.qb` (pypika) for queries, no raw SQL
   strings built from input, `frappe.throw(..., frappe.ValidationError)` for bad input.
5. Auth is already handled: requests carry `Authorization: Bearer sr_<session>.<secret>`, and
   `sales_rep.auth.validate_token` (an `auth_hooks` hook) sets `frappe.session.user`. Every
   endpoint starts with `context = require_sales_rep()` from `sales_rep.utils.rep` (it raises for
   guests and non-reps and returns `RepContext(user, employee, sales_person, is_manager)`).
6. Any signed-in Sales Rep may open any customer (same as the "All customers" list). If the
   `customer` doesn't exist, raise `frappe.DoesNotExistError` (HTTP 404).

---

## 1. Restructure: `sales_rep/api/customers/` package

Target layout:

```
sales_rep/api/
  auth.py                         (unchanged)
  customer.py                     thin alias, see below
  customers/
    __init__.py
    customer_listing.py           get_customers  (moved here)
    customer_details.py           get_customer_overview  (NEW)
    customer_transactions.py      get_customer_transactions  (NEW)
```

- Move the existing customer list endpoint into `customers/customer_listing.py`, including
  the query code that is now in `sales_rep/services/customer.py` and
  `sales_rep/services/customer_stats.py` (rule 0.2). Delete those service modules afterwards
  and update imports and tests.
- **Backwards compatibility is required:** the mobile app and Postman call
  `sales_rep.api.customer.get_customers`. Keep `sales_rep/api/customer.py` as a one-line alias:
  `from sales_rep.api.customers.customer_listing import get_customers  # noqa: F401`
  (a whitelisted function stays whitelisted when re-exported). The new path
  `sales_rep.api.customers.customer_listing.get_customers` must work too.
- Behaviour of the listing must not change. Its existing tests must pass unchanged (only
  import paths updated).

---

## 2. Endpoint 1: `get_customer_overview` (About + Insights)

`GET /api/method/sales_rep.api.customers.customer_details.get_customer_overview`

| Param | Required | Rules |
|---|---|---|
| `customer` | yes | Customer ID (`Customer.name`) |
| `months` | no | Months of sales history for the chart, `1`–`12`, default `10`. The app shows 5 or 10 |

Company: use the company to work in: the user's default company
(`frappe.defaults.get_user_default("Company")`), else the global default
(`frappe.defaults.get_global_default("company")`). Return it in the response. Amounts are in the
company currency (`base_*` fields); return `currency` too.

### 2.1 Response shape (`message`)

```json
{
  "customer": {
    "customer": "Sai Durga Electricals",
    "customer_name": "Sai Durga Electricals",
    "image": "/files/durga.png",
    "customer_group": "Retail",
    "territory": "Vijayawada",
    "customer_since": "2021",
    "disabled": false
  },
  "company": "Plusone Demo",
  "currency": "INR",
  "about": { ... 2.2 ... },
  "insights": { ... 2.3 ... }
}
```

### 2.2 `about`, as the About tab shows it

Design shows: "₹42,650 of ₹1,00,000 credit, 43% used", "₹12,400 overdue", "₹30,250 by 28 Dec",
the owner contact with Call and WhatsApp, the address with Directions, "After 11:00, best time
to visit", GSTIN, price list, "30 days to pay", and the sales team ("Suresh Varma, Sales rep,
you"; "Lakshmi Rao, Manager", with Call).

```json
"about": {
  "credit": {
    "limit": 100000.0,
    "used": 42650.0,
    "available": 57350.0,
    "used_percent": 43
  },
  "overdue": { "amount": 12400.0, "days": 19, "invoices": 1 },
  "next_due": { "amount": 30250.0, "due_date": "2026-12-28" },
  "contact": {
    "name": "Durga Prasad",
    "designation": "Owner",
    "mobile_no": "+919000000001",
    "phone": null,
    "email": "durga@example.com"
  },
  "address": {
    "address_line1": "12 Eluru Road",
    "address_line2": "Benz Circle",
    "city": "Vijayawada",
    "state": "Andhra Pradesh",
    "pincode": "520010",
    "country": "India",
    "one_line": "12 Eluru Road, Benz Circle, Vijayawada 520010"
  },
  "best_time_to_visit": "After 11:00",
  "tax_id": "37ABCDE0000F1Z0",
  "price_list": "Retail",
  "payment_terms": { "template": "30 Days", "credit_days": 30 },
  "sales_team": [
    { "sales_person": "Suresh Varma", "employee": "HR-EMP-00003", "mobile_no": "+91...",
      "role": "Sales rep", "is_you": true, "allocated_percentage": 100.0 },
    { "sales_person": "Lakshmi Rao", "employee": "HR-EMP-00001", "mobile_no": "+91...",
      "role": "Manager", "is_you": false, "allocated_percentage": null }
  ]
}
```

Where each value comes from:

| Field | Source |
|---|---|
| `customer_since` | Year of the customer's first submitted Sales Order or Sales Invoice; if none, year of `Customer.creation` |
| `credit.limit` | `Customer Credit Limit` child row (`Customer.credit_limits`) for the company; `null` if none (then `available` and `used_percent` are `null`) |
| `credit.used` | `erpnext.selling.doctype.customer.customer.get_customer_outstanding(customer, company)` (ERPNext's own figure: unpaid invoices plus unbilled orders and deliveries) |
| `credit.used_percent` | `round(used / limit * 100)`, capped at 999, `null` without a limit |
| `overdue` | Submitted (`docstatus=1`) Sales Invoices of this customer (all companies, as in the listing) with `outstanding_amount > 0` and `due_date < today`: sum of `outstanding_amount`, days since the oldest `due_date`, count. Use **the same definition as the listing** (`customer_listing.py`): share the query helper inside that file or import it from there, never a second copy |
| `next_due` | The submitted invoice with `outstanding_amount > 0` and `due_date >= today` with the earliest `due_date`: its `outstanding_amount` and `due_date`. `null` if none |
| `contact` | `Customer.customer_primary_contact` → Contact (`first_name` + `last_name`, `designation`, `mobile_no`, `phone`, `email_id`). No primary contact: the first Contact linked through Dynamic Link (`link_doctype='Customer'`). None: `null` |
| `address` | `Customer.customer_primary_address`, else the first linked active Address. Same fallback as the listing; reuse its helper |
| `best_time_to_visit` | New Custom Field, see 2.6 |
| `tax_id` | `Customer.gstin` if that field exists (India Compliance app), else `Customer.tax_id`. Check with `frappe.get_meta("Customer").has_field("gstin")` |
| `price_list` | `Customer.default_price_list`, else the `Selling Settings` default selling price list |
| `payment_terms` | `Customer.payment_terms` (template name); `credit_days` = the largest `credit_days` in that template's `Payment Terms Template Detail` rows. Neither set: `null` |
| `sales_team` | `Customer.sales_team` rows: Sales Person → `employee` → Employee `cell_number`. `role` = "Sales rep". `is_you` = the row's sales person equals `context.sales_person`. Then, for each distinct parent of those sales persons (`Sales Person.parent_sales_person`), add one entry with `role` = "Manager", **unless** the parent is the tree root (no parent itself, e.g. "Sales Team") or is already listed |

Format nothing as text except `address.one_line`: the app formats money and dates. Dates are
`YYYY-MM-DD`. Missing values are `null`, never `""`.

### 2.3 `insights`, as the Insights tab shows it

Design shows: a monthly sales bar chart (5 or 10 months, a selected month's value and a total
"in N months"), "25 days order gap", "16 Jan next order", "₹22,914 average order", "10 days
usually late", "Buys most" (top 3 items with amounts) and "Try to sell" (items with a reason:
"Stopped in October" or "Similar customers buy it", each with "Add to an order").

```json
"insights": {
  "monthly_sales": [
    { "month": "2026-03", "amount": 24200.0, "partial": false },
    { "month": "2026-12", "amount": 17936.0, "partial": true }
  ],
  "sales_total": 257636.0,
  "order_gap_days": 25,
  "next_order_expected": "2027-01-16",
  "average_order_value": 22914.0,
  "average_days_late": 10,
  "top_items": [
    { "item_code": "CW-1.5", "item_name": "Copper wire", "image": null, "qty": 40.0, "amount": 52000.0 }
  ],
  "suggestions": [
    { "item_code": "FAN-CEIL", "item_name": "Ceiling fan", "image": null,
      "reason": "stopped", "last_bought": "2026-10-12" },
    { "item_code": "MCB-16", "item_name": "MCB 16 A", "image": null,
      "reason": "similar_customers", "last_bought": null }
  ]
}
```

Definitions (put them in the file's docstring, like the listing does):

| Field | Definition |
|---|---|
| `monthly_sales` | Exactly `months` entries, oldest first, ending with the current month (`partial: true`). Amount = sum of `base_grand_total` of submitted Sales Invoices by `posting_date` month, **returns included** (they are negative), so the figure is net sales. Months with no sales are `0`, never missing |
| `sales_total` | Sum of `monthly_sales` |
| `order_gap_days` | Average days between consecutive submitted Sales Orders (`transaction_date`) in the last 12 months, rounded. Fewer than 2 orders: `null` |
| `next_order_expected` | Last order date + `order_gap_days`. If that date is already past, it's still returned (the app shows "overdue"). `null` without a gap |
| `average_order_value` | Average `base_grand_total` of submitted Sales Orders in the last 12 months, 2 decimals. None: `null` |
| `average_days_late` | Over submitted, non-return Sales Invoices of the last 12 months that are **fully paid** (`outstanding_amount = 0`): days between `due_date` and the date of the last payment against the invoice, from `Payment Ledger Entry` (`against_voucher_type='Sales Invoice'`, `against_voucher_no=invoice`, `delinked=0`, latest `posting_date`). Early payment counts as 0. Average, rounded. None: `null` |
| `top_items` | Top 3 items by summed `base_net_amount` from `Sales Invoice Item` of submitted, non-return invoices within the chart window (`months`). Include summed `qty` and `Item.image` |
| `suggestions` | At most 3 in total, "stopped" first. **stopped**: items this customer bought (submitted, non-return invoices) in at least 2 different months of the last 12, but not in the last 60 days; newest `last_bought` first. **similar_customers**: the best-selling items (by amount, last 90 days) among other enabled customers in the same `customer_group` that this customer has never bought; fill the remaining slots. Skip disabled items (`Item.disabled=1`) and items with `is_sales_item=0` |

Keep this to a handful of grouped queries (one per block), not a query per month or per item.

### 2.4 Errors

| Case | Status |
|---|---|
| `customer` missing | 417 |
| `customer` doesn't exist | 404 (`frappe.DoesNotExistError`) |
| `months` not an integer 1–12 | 417 |
| Not signed in / not a Sales Rep | 403 / 401 (from `require_sales_rep`) |

### 2.5 Where the code goes

Everything above in `sales_rep/api/customers/customer_details.py`: the whitelisted endpoint
(`@frappe.whitelist(methods=["GET"])`) at the top, then private helpers named by block
(`_header`, `_credit`, `_overdue_and_next_due`, `_contact`, `_sales_team`, `_monthly_sales`,
`_order_rhythm`, `_average_days_late`, `_top_items`, `_suggestions`). Each helper returns a
plain dict or list and runs its own query, so one block can be debugged in
`bench --site <site> console` by calling it directly.

### 2.6 Custom Field: best time to visit

Add a Custom Field on **Customer**: `sales_rep_best_visit_time`, label "Best time to visit",
type Data, length 60, inserted after `territory`. Ship it from the app, not by hand:
create it idempotently in an `after_migrate` hook (`frappe.custom.doctype.custom_field.custom_field.create_custom_fields`,
called from the existing `sales_rep.auth.ensure_role` chain or a new `sales_rep.setup.install`
function registered in `hooks.py`). The API returns its value or `null`.

---

## 3. Endpoint 2: `get_customer_transactions`

`GET /api/method/sales_rep.api.customers.customer_transactions.get_customer_transactions`

One endpoint, two lists. The `type` param picks which; each has its own row shape and summary.

| Param | Required | Rules |
|---|---|---|
| `customer` | yes | Customer ID |
| `type` | no | `orders` (default) or `invoices`; anything else → 417 |
| `page` | no | 1-based, default 1 |
| `page_size` | no | 1–50, default 20 |
| `status` | no | Optional filter on `app_status` (values below). Unknown value → 417 |

Use `sales_rep.utils.pagination` (`parse_page_request`, `build_pagination`) exactly as the
listing does. Order: newest first by date (`transaction_date` / `posting_date`), then `name`
descending as a stable tie-break. Only **submitted** documents (`docstatus = 1`); drafts have
their own screen, and cancelled documents are excluded.

### 3.1 Response shape (`message`)

```json
{
  "type": "orders",
  "summary": { ... per type, below ... },
  "data": [ ...rows... ],
  "pagination": { "page": 1, "page_size": 20, "total": 37, "total_pages": 2,
                  "has_next": true, "has_previous": false },
  "currency": "INR"
}
```

The `summary` covers **all** of the customer's documents of that type (not only the current
page) and is the same on every page. The app shows it on page 1.

### 3.2 `type=orders`

Design shows a header "₹1.13 L since Sep, 1 to deliver" and rows: "Order 1042, Today,
₹17,936, Placed" / "Delivered", plus a Repeat action.

Summary:

```json
"summary": { "amount_since": 113036.0, "since": "2026-09-01", "to_deliver": 1 }
```

- `since` = the first day of the month three months before the current month (in December:
  1 Sep). `amount_since` = sum of `base_grand_total` of submitted orders with
  `transaction_date >= since`.
- `to_deliver` = count of submitted orders with `per_delivered < 100` and `status` not in
  (`Closed`, `Completed`, `On Hold`).

Row:

```json
{
  "name": "SAL-ORD-2026-01042",
  "transaction_date": "2026-12-26",
  "delivery_date": "2026-12-28",
  "grand_total": 17936.0,
  "items_count": 6,
  "per_delivered": 0.0,
  "per_billed": 0.0,
  "status": "To Deliver and Bill",
  "app_status": "placed"
}
```

`grand_total` is `base_grand_total`. `items_count` = number of `Sales Order Item` rows (one
grouped query for the page, never one per row). `status` is ERPNext's own value.
`app_status` maps it for the app:

| `app_status` | When |
|---|---|
| `placed` | `per_delivered = 0` and status is not `Closed` / `On Hold` |
| `partly_delivered` | `0 < per_delivered < 100` |
| `delivered` | `per_delivered >= 100` (or status `Completed`) |
| `on_hold` | status `On Hold` |
| `closed` | status `Closed` and not fully delivered |

### 3.3 `type=invoices`

Design shows a header "₹12,400 overdue, ₹30,250 by 28 Dec" and rows: "Invoice 0467, 3 Nov,
₹12,400 left of ₹24,800, 19 days late" / "Due 28 Dec" / "Paid", plus Statement and Remind
actions.

Summary (same definitions as `about.overdue` and `about.next_due` in endpoint 1; share the code):

```json
"summary": {
  "overdue": { "amount": 12400.0, "days": 19, "invoices": 1 },
  "next_due": { "amount": 30250.0, "due_date": "2026-12-28" },
  "outstanding_total": 42650.0
}
```

`outstanding_total` = sum of `outstanding_amount` over all submitted invoices of the customer.

Row:

```json
{
  "name": "ACC-SINV-2026-00467",
  "posting_date": "2026-11-03",
  "due_date": "2026-12-07",
  "grand_total": 24800.0,
  "outstanding_amount": 12400.0,
  "is_return": false,
  "status": "Overdue",
  "app_status": "overdue",
  "days_late": 19
}
```

`grand_total` is `base_grand_total`; `outstanding_amount` as stored. `app_status`:

| `app_status` | When | `days_late` |
|---|---|---|
| `return` | `is_return = 1` (credit note) | `null` |
| `paid` | `outstanding_amount <= 0` | `null` |
| `overdue` | `outstanding_amount > 0` and `due_date < today` | days since `due_date` |
| `due` | `outstanding_amount > 0` and `due_date >= today` | `null` |

(`partly paid` is visible from `outstanding_amount < grand_total`, so it isn't a separate
status.)

### 3.4 Errors

Same as 2.4, plus `type`, `status`, `page` or `page_size` invalid → 417.

### 3.5 Where the code goes

All of it in `sales_rep/api/customers/customer_transactions.py`: the endpoint first, then
`_orders_summary`, `_orders_page`, `_order_row`, `_invoices_summary`, `_invoices_page`,
`_invoice_row` and the two `app_status` mapping functions. The mapping functions take plain
values (no DB), so they unit-test without a site.

---

## 4. Shared rules for both endpoints

- Validate `customer` once with a small helper (in `sales_rep/utils/` is fine, e.g.
  `get_customer_or_404(name)`) that returns the Customer's needed fields in one query.
- Today's date: `frappe.utils.getdate()`; accept an optional internal `today` argument in the
  helpers so tests can pin the date (the listing already does this).
- Numbers: floats rounded to 2 decimals; counts and days as ints.
- No N+1 queries: everything per page is fetched with `IN (...)` grouped queries.
- Indexes: `Sales Order.customer`, `Sales Invoice.customer`, `Sales Invoice Item.parent` and
  `Payment Ledger Entry.against_voucher_no` are normally indexed in ERPNext. Check with
  `SHOW INDEX`, and if one is missing add it in a patch (`patches.txt`) with
  `frappe.db.add_index`, never by editing core doctypes.

---

## 5. Tests (required)

1. **Pure unit tests** (no site; `python -m unittest`):
   - `test_transaction_status.py`: every row of both `app_status` tables, including edge cases
     (`per_delivered` exactly 100, `outstanding_amount` 0 and negative, `due_date` = today).
   - Month bucketing for `monthly_sales` (fills empty months, `partial` flag, a year boundary
     such as Nov–Feb).
   - Order-gap and average-days-late arithmetic (0, 1 and 2+ orders; early payment counts 0).
2. **Integration tests** (`IntegrationTestCase` from `frappe.tests`, like
   `sales_rep/tests/test_customer_api.py`):
   - Build fixtures with the existing helpers in `sales_rep/setup/demo.py` and with bare
     inserted documents (`frappe.get_doc({...}).db_insert()` with `docstatus=1`), the way the
     listing's figure tests do. Use a unique name prefix, e.g. `SR Detail Test`.
   - Overview: credit (with and without a limit), overdue and next due, contact and address
     fallbacks, sales team with "you" and manager, monthly series length = `months`,
     top items, both suggestion kinds, 404 for an unknown customer, 417 for `months=13`.
   - Transactions: both types, pagination never repeats or skips rows across pages, the
     summary is identical on page 1 and page 2, `status` filter, drafts and cancelled
     documents excluded, 417 for `type=quotes`.
   - Listing regression: the existing listing tests still pass after the move, and
     `sales_rep.api.customer.get_customers` still works.
3. `ruff check sales_rep` and `ruff format --check sales_rep` clean.

Run on the server: `bench --site <site> run-tests --app sales_rep` (needs
`bench --site <site> set-config allow_tests true`).

---

## 6. Docs

- `README.md`: add both endpoints (params, response, definitions) and the new layout.
- `docs/MOBILE_API.md` (the guide the mobile agent uses): add a **"5. Customer detail"**
  section with both endpoints, row and summary field tables, the `app_status` tables, which
  tab triggers which call (open screen → overview; Transactions tab → `type=orders` page 1;
  Orders/Invoices switch → the other `type`, page 1; scroll → next page), and errors.
  Renumber later sections.

---

## 7. Deploy

- Commit in small steps (restructure → overview → transactions → tests → docs) and push to `main`.
- The Railway service pulls `main` on every boot and runs `bench migrate` when the commit
  changes (`EXTRA_APPS` variable and boot script). Redeploying the `erpnext-docker` service is
  the deploy; it restarts the live site for about a minute, so get approval before you do it.
- After deploy, check the boot log for `App sales_rep: code changed (...) running migrate` and
  no traceback, then call both endpoints with a Sales Rep token.

---

## 8. Done when

- [ ] `customers/` package in place; old `sales_rep.api.customer.get_customers` path still works
- [ ] `get_customer_overview` returns every field in 2.2 and 2.3 with the stated definitions
- [ ] `get_customer_transactions` handles `orders` and `invoices`, paginated, with summaries
- [ ] Best-time-to-visit Custom Field created by the app on migrate
- [ ] All unit and integration tests pass on the server; ruff clean
- [ ] README and MOBILE_API.md updated
- [ ] Deployed and both endpoints checked live
