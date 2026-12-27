# Sales Rep Mobile App: API Integration Guide

This guide is for building the Sales Rep mobile app against the Plusone ERPNext v16 backend
(Frappe app `sales_rep`). It covers sign-in, device sessions and the Customer List.

## 1. Basics

| | |
|---|---|
| Base URL | `https://erpnext-docker-production-0454b4d0.up.railway.app` |
| Endpoint path | `/api/method/<dotted.method.path>` |
| Request bodies (POST) | `application/x-www-form-urlencoded` (JSON bodies also work) |
| Responses | JSON |
| Authentication | `Authorization: Bearer <token>` on every call except login |

### Response envelope

Frappe wraps every successful result in `message`:

```json
{ "message": { ...the result described below... } }
```

Always read `response.message`. The shapes below show the contents of `message`.

### Errors

Errors come back with a non-2xx status and a body like this:

```json
{
  "exc_type": "AuthenticationError",
  "_server_messages": "[\"{\\\"message\\\": \\\"Invalid login credentials\\\", ...}\"]"
}
```

`_server_messages` is a JSON string containing a list of JSON strings. To show a message to the
user, parse it twice: `JSON.parse(JSON.parse(body._server_messages)[0]).message`. If it's
missing, fall back to a generic message chosen by HTTP status:

| Status | `exc_type` | Meaning | App action |
|---|---|---|---|
| 401 | `AuthenticationError` | Wrong username/password, or the token is invalid, expired or revoked | On login: show the message. On any other call: clear the token, go to the login screen |
| 403 | `PermissionError` | No token sent, or the account doesn't have the **Sales Rep** role | Go to login / show "not allowed" |
| 417 | `ValidationError` | Bad parameter (missing `device_id`, bad `sort`, unknown Sales Person, …) | Show the message; it's a bug in the request |
| 404 | `DoesNotExistError` | e.g. revoking a session that isn't yours | Show the message |
| 429 | `TooManyRequestsError` | More than 10 login attempts in 5 minutes from this IP | Ask the user to wait and retry |

### Money: currency and number format

The app is for any country, so nothing about a currency is built in. After sign-in and on every start, call
`GET /api/method/sales_rep.api.settings.get_app_settings` and write every amount with it:

```json
{"company": "Plusone", "currency": "INR", "symbol": "₹", "symbol_on_right": false,
 "number_format": "#,##,###.##", "decimals": 2, "country": "India"}
```

`currency` is the company's default currency; `number_format` is the currency's own format in ERPNext, else System Settings > Number Format (`#,###.##`, `#.###,##`, `# ###.##`, `#,##,###.##` for Indian grouping ...). Amounts in other responses are in the company currency unless they carry their own `currency`; show those with the currency code (e.g. `USD 1,200`).

## 2. Token and device rules

- Login returns a token of the form `sr_<session>.<secret>`. Treat it as opaque; store it in
  secure storage (Keychain / Android Keystore / EncryptedSharedPreferences), never in plain prefs.
- **One token per device.** Generate a random `device_id` (UUID) on first launch, persist it, and
  send the same value on every login from that install. Signing in again with the same
  `device_id` replaces that device's previous token.
- A user can be signed in on up to **5 devices**. Signing in on a 6th signs out the least
  recently used device (its token then gets 401).
- Tokens expire after **30 days without use**. Each use extends the expiry (sliding window), so
  active users stay signed in.
- The account must have the **Sales Rep** role. Accounts with two-factor authentication enabled
  can't sign in to the app yet (login returns 401 with a message saying so).
- On any 401 from a non-login call: delete the stored token and show the login screen.

## 3. Auth endpoints

### 3.1 Login

`POST /api/method/sales_rep.api.auth.login` (no token)

| Field | Required | Notes |
|---|---|---|
| `usr` | yes | Username, email or mobile number |
| `pwd` | yes | Password. Send it only in the POST body, never in the URL |
| `device_id` | yes | Stable per-install ID, max 140 characters |
| `device_name` | no | e.g. "Pixel 8", shown in the device list |
| `platform` | no | `Android`, `iOS`, `Web` or `Other` (anything else is stored as `Other`) |
| `app_version` | no | e.g. `1.0.3` |

```bash
curl -X POST "$BASE/api/method/sales_rep.api.auth.login" \
  --data-urlencode "usr=Pravas" \
  --data-urlencode "pwd=<password>" \
  --data-urlencode "device_id=6f1c2a9e-4b7d-4e0a-9d51-1f0c7b2e8a44" \
  --data-urlencode "device_name=Pixel 8" \
  --data-urlencode "platform=Android" \
  --data-urlencode "app_version=1.0.0"
```

Response `message`:

```json
{
  "token": "sr_tcj9ras5r9.Zk3...secret...",
  "token_type": "Bearer",
  "expires_on": "2027-01-25 14:20:11.123456",
  "session": "tcj9ras5r9",
  "user": "pravas@example.com",
  "full_name": "Pravas",
  "email": "pravas@example.com",
  "mobile_no": null,
  "user_image": null,
  "employee": "HR-EMP-00002",
  "sales_person": "Pravas",
  "roles": ["Sales Rep", "..."]
}
```

- Store `token`. Use `user`, `full_name` and `user_image` for the profile header.
- `sales_person` is `null` when the user isn't linked to a Sales Person (User → Employee →
  Sales Person isn't set up in ERPNext). The "My customers" screens will then be empty with a
  warning; show a hint such as "Your account isn't linked to a Sales Person. Contact your admin."
- Dates are server-local strings `YYYY-MM-DD HH:MM:SS[.ffffff]`.

### 3.2 Me (check the token on app start)

`GET /api/method/sales_rep.api.auth.me`

Response `message`: the same user fields as login (no `token`), plus:

```json
"current_session": {
  "session": "tcj9ras5r9",
  "device_id": "6f1c2a9e-...",
  "device_name": "Pixel 8",
  "platform": "Android",
  "app_version": "1.0.0",
  "last_seen": "2026-12-26 14:25:00",
  "expires_on": "2027-01-25 14:25:00",
  "created": "2026-12-26 14:20:11"
}
```

Call this at app start: 200 means stay signed in (refresh the profile); 401 means go to login.

### 3.3 Logout (this device)

`POST /api/method/sales_rep.api.auth.logout` → `{"ok": true}`. Then delete the stored token.

### 3.4 Logout all devices

`POST /api/method/sales_rep.api.auth.logout_all`

| Field | Notes |
|---|---|
| `keep_current` | `1` keeps this device signed in; `0` (default) signs this device out too |

Response: `{"ok": true, "signed_out": 3}`

### 3.5 My devices

`GET /api/method/sales_rep.api.auth.sessions`

Response `message`: list, most recently used first:

```json
[
  { "session": "tcj9ras5r9", "device_id": "...", "device_name": "Pixel 8", "platform": "Android",
    "app_version": "1.0.0", "last_seen": "...", "expires_on": "...", "created": "...",
    "is_current": true }
]
```

### 3.6 Sign out another device

`POST /api/method/sales_rep.api.auth.revoke_session` with `session=<session id from 3.5>`
→ `{"ok": true}`. Returns 404 if the session isn't one of the user's own.

## 4. Customer List

`GET /api/method/sales_rep.api.customers.customer_listing.get_customers`

(The older path `sales_rep.api.customer.get_customers` still works; use the new one in new code.)

### 4.1 Parameters (query string, all optional)

| Param | Default | Values |
|---|---|---|
| `page` | `1` | 1-based page number |
| `page_size` | `20` | 1–50 |
| `search` | – | Matches customer name, customer ID or mobile ("contains"), max 100 chars |
| `sort` | `name` | `name` (A–Z), `recent` (recently modified first), `overdue` (highest overdue amount first) |
| `sales_person` | – | Omit for **all customers**. `me` = the signed-in rep's own customers. Or a Sales Person name, e.g. `Pravas` |
| `overdue` | `0` | `1` = only customers with at least one overdue invoice |

The filters combine (AND). The app's four list screens:

| Screen | Query |
|---|---|
| All customers | `?page=1` |
| My customers | `?sales_person=me&page=1` |
| All overdue customers | `?overdue=1&sort=overdue&page=1` |
| My overdue customers | `?sales_person=me&overdue=1&sort=overdue&page=1` |

`search` and `sort` work on every screen.

### 4.2 Response `message`

```json
{
  "data": [
    {
      "customer": "Raj",
      "customer_name": "Raj",
      "mobile_no": "9876543210",
      "territory": "Vijayawada",
      "address": "1 Main Road, Block A",
      "city": "Vijayawada",
      "pincode": "520001",
      "image": "/files/raj.jpg",
      "overdue_amount": 1500.5,
      "overdue_days": 25,
      "last_order_date": "2026-12-24",
      "days_since_last_order": 2,
      "orders_last_30_days": 3
    }
  ],
  "pagination": {
    "page": 1,
    "page_size": 20,
    "total": 1,
    "total_pages": 1,
    "has_next": false,
    "has_previous": false
  },
  "filters": { "sales_person": "Pravas", "overdue": false }
}
```

Row fields:

| Field | Type | Meaning |
|---|---|---|
| `customer` | string | Customer ID. Use it as the key and for detail calls later |
| `customer_name` | string | Display name |
| `mobile_no` | string \| null | |
| `territory` | string \| null | |
| `address` | string \| null | One line: address line 1, address line 2 |
| `city`, `pincode` | string \| null | |
| `image` | string \| null | Relative path. Prefix with the base URL; send the bearer header if the file is private |
| `overdue_amount` | number | Unpaid amount on submitted invoices past their due date; `0` if none |
| `overdue_days` | int | Days since the oldest overdue invoice was due; `0` if none |
| `last_order_date` | `YYYY-MM-DD` \| null | Date of the latest submitted Sales Order |
| `days_since_last_order` | int \| null | `null` if the customer has never ordered |
| `orders_last_30_days` | int | Submitted Sales Orders in the last 30 days |

Notes:
- Amounts have no currency field; they are in the company's currency (assume INR unless told
  otherwise), e.g. `₹1,500.50`.
- Drafts and cancelled documents are not counted.
- Possible extra key `warning` (string): only with `sales_person=me` when the user isn't linked
  to a Sales Person. `data` is then empty. Show the warning text instead of "No customers".
- `filters` echoes what was applied; `filters.sales_person` is the resolved Sales Person name
  (`me` becomes e.g. `"Pravas"`).

### 4.3 Pagination (infinite scroll)

1. Load `page=1`.
2. When the user nears the end of the list and `pagination.has_next` is `true`, load `page + 1`
   with the same filters and append.
3. Changing search, sort or any filter resets to `page=1` and clears the list.
4. Debounce search input (~300 ms) and cancel the previous request.
5. A page past the end returns `data: []` with the real `total`; treat it as the end.

Results are ordered with a stable tie-breaker, so pages never repeat or skip rows while the
data doesn't change.

### 4.4 Errors specific to this endpoint

| Case | Status |
|---|---|
| No token | 403 |
| Expired / revoked token | 401 |
| `page`/`page_size` not a number, `sort` not one of the values, `overdue` not 1/0 | 417 |
| `sales_person` name that doesn't exist | 417 |

## 5. Customer detail

The detail screen uses two endpoints, so it opens fast and loads transactions only when needed:

| User action | Call |
|---|---|
| Opens a customer (About and Insights tabs) | `get_customer_overview?customer=<id>` once |
| Insights: switches 5 months / 10 months | Nothing: the overview returns 10 months; show the last 5 or all 10 |
| Opens the Transactions tab | `get_customer_transactions?customer=<id>&type=orders&page=1` |
| Switches Orders / Invoices | Same endpoint with the other `type`, `page=1` |
| Scrolls to the end of the list | Same call with `page + 1` while `pagination.has_next` |
| Pull to refresh | Repeat the current call(s) with `page=1` |

`customer` is the `customer` field from a list row.

### 5.1 Overview (About + Insights)

`GET /api/method/sales_rep.api.customers.customer_details.get_customer_overview`

| Param | Required | Values |
|---|---|---|
| `customer` | yes | Customer ID |
| `months` | no | 1–12, default 10: months of sales for the chart |

Response `message`:

```json
{
  "customer": {
    "customer": "Raj", "customer_name": "Raj", "image": null,
    "customer_group": "Retail", "territory": "Vijayawada",
    "customer_since": "2021", "disabled": false
  },
  "company": "Plusone Demo",
  "currency": "INR",
  "about": {
    "credit": { "limit": 100000.0, "used": 42650.0, "available": 57350.0, "used_percent": 43 },
    "overdue": { "amount": 12400.0, "days": 19, "invoices": 1 },
    "next_due": { "amount": 30250.0, "due_date": "2026-12-28" },
    "contact": { "name": "Durga Prasad", "designation": "Owner", "mobile_no": "+919000000001",
                 "phone": null, "email": null },
    "address": { "address_line1": "12 Eluru Road", "address_line2": "Benz Circle",
                 "city": "Vijayawada", "state": "Andhra Pradesh", "pincode": "520010",
                 "country": "India", "one_line": "12 Eluru Road, Benz Circle, Vijayawada 520010" },
    "best_time_to_visit": "After 11:00",
    "tax_id": "37ABCDE0000F1Z0",
    "price_list": "Standard Selling",
    "payment_terms": { "template": "30 Days", "credit_days": 30 },
    "sales_team": [
      { "sales_person": "Pravas", "employee": "HR-EMP-00002", "mobile_no": null,
        "role": "Sales rep", "is_you": true, "allocated_percentage": 100.0 },
      { "sales_person": "Lakshmi Rao", "employee": "HR-EMP-00001", "mobile_no": "+91...",
        "role": "Manager", "is_you": false, "allocated_percentage": null }
    ]
  },
  "insights": {
    "monthly_sales": [ { "month": "2026-03", "amount": 24200.0, "partial": false },
                       { "month": "2026-12", "amount": 17936.0, "partial": true } ],
    "sales_total": 257636.0,
    "order_gap_days": 25,
    "next_order_expected": "2027-01-16",
    "average_order_value": 22914.0,
    "average_days_late": 10,
    "top_items": [ { "item_code": "CW-1.5", "item_name": "Copper wire", "image": null,
                     "qty": 40.0, "amount": 52000.0 } ],
    "suggestions": [
      { "item_code": "FAN-CEIL", "item_name": "Ceiling fan", "image": null,
        "reason": "stopped", "last_bought": "2026-10-12" },
      { "item_code": "MCB-16", "item_name": "MCB 16 A", "image": null,
        "reason": "similar_customers", "last_bought": null }
    ]
  }
}
```

How to show it (About tab):

| UI element | Field | When it's null |
|---|---|---|
| "₹42,650 of ₹1,00,000 credit" bar | `credit.used`, `credit.limit`, `credit.used_percent` | `limit` null: hide the bar, show only "₹42,650 outstanding" |
| "₹12,400 overdue" | `overdue.amount` (and `overdue.days`) | `amount` 0: hide |
| "₹30,250 by 28 Dec" | `next_due.amount`, `next_due.due_date` | null: hide |
| Contact card, Call, WhatsApp | `contact.name`, `contact.designation`, `contact.mobile_no` | null: hide the card |
| Address, Directions | `address.one_line` (send it to the maps app as a search query) | null: hide |
| Best time to visit | `best_time_to_visit` | null: hide the row |
| GSTIN | `tax_id` | null: hide |
| Price list, "30 days to pay" | `price_list`, `payment_terms.credit_days` | null: hide |
| Sales team | `sales_team[]`: name, `role`, add ", you" when `is_you`; Call when `mobile_no` | empty: hide the section |
| "Customer since 2021" | `customer.customer_since` | |

Insights tab:

| UI element | Field |
|---|---|
| Bar chart | `monthly_sales` (oldest first; the last month is `partial`: "December so far"). For "5 months" take the last 5 entries |
| Total "in N months" | Sum of the shown entries (`sales_total` is the sum of all returned months) |
| "25 days order gap" | `order_gap_days` (null: "Not enough orders yet") |
| "16 Jan next order" | `next_order_expected` (in the past: show it as overdue) |
| "₹22,914 average order" | `average_order_value` |
| "10 days usually late" | `average_days_late` (0: "Pays on time"; null: hide) |
| Buys most | `top_items` (up to 3) |
| Try to sell | `suggestions` (up to 3). `reason` `stopped` → "Stopped in October" (month of `last_bought`); `similar_customers` → "Similar customers buy it" |

Amounts can be negative in `monthly_sales` when returns outweigh sales in a month.

### 5.2 Transactions (orders or invoices)

`GET /api/method/sales_rep.api.customers.customer_transactions.get_customer_transactions`

| Param | Required | Values |
|---|---|---|
| `customer` | yes | Customer ID |
| `type` | no | `orders` (default) or `invoices` |
| `page`, `page_size` | no | As in the customer list (1-based; 1–50, default 20) |
| `status` | no | Filter by `app_status` (values below) |

Response `message`:

```json
{
  "type": "orders",
  "summary": { ... },
  "data": [ ... ],
  "pagination": { "page": 1, "page_size": 20, "total": 37, "total_pages": 2,
                  "has_next": true, "has_previous": false },
  "currency": "INR"
}
```

Only submitted documents, newest first. `summary` is the same on every page; read it from page 1.

**`type=orders`**: summary `{"amount_since": 113036.0, "since": "2026-09-01", "to_deliver": 1}`
("₹1.13 L since Sep, 1 to deliver"). Rows:

```json
{ "name": "SAL-ORD-2026-01042", "transaction_date": "2026-12-26", "delivery_date": "2026-12-28",
  "grand_total": 17936.0, "items_count": 6, "per_delivered": 0.0, "per_billed": 0.0,
  "status": "To Deliver and Bill", "app_status": "placed" }
```

| `app_status` | Show as |
|---|---|
| `placed` | Placed |
| `partly_delivered` | Partly delivered (`per_delivered`%) |
| `delivered` | Delivered |
| `on_hold` | On hold |
| `closed` | Closed |

**`type=invoices`**: summary
`{"overdue": {"amount": 12400.0, "days": 19, "invoices": 1}, "next_due": {"amount": 30250.0, "due_date": "2026-12-28"}, "outstanding_total": 42650.0}`
("₹12,400 overdue, ₹30,250 by 28 Dec"). Rows:

```json
{ "name": "ACC-SINV-2026-00467", "posting_date": "2026-11-03", "due_date": "2026-12-07",
  "grand_total": 24800.0, "outstanding_amount": 12400.0, "is_return": false,
  "status": "Overdue", "app_status": "overdue", "days_late": 19 }
```

| `app_status` | Show as |
|---|---|
| `overdue` | "`days_late` days late", red; if `outstanding_amount < grand_total` also "₹X left" |
| `due` | "Due `due_date`" (and "₹X left" when part paid) |
| `paid` | Paid |
| `return` | Return / credit note (amount is negative) |

### 5.3 Errors

| Case | Status |
|---|---|
| `customer` missing, bad `months`, `type`, `status`, `page` or `page_size` | 417 |
| Customer doesn't exist | 404 |
| No token / expired token | 403 / 401 |

## 6. Home and results

"Sold" everywhere means **submitted Sales Orders** credited to the rep (their share of each order's
Sales Team). Amounts are in company currency (INR). Each tab is its own call, made when the tab opens.
Every response may carry `warning` (string) when the user is not linked to a Sales Person; then the
data parts are empty or null: show the warning.

`header` (in all four Home responses):
`{ "full_name": "Pravas Kumar", "first_name": "Pravas", "month": "2026-12", "days_left": 5, "alerts_unread": 3 }`
→ "Hello, Pravas", "December, 5 days left", bell badge.

### 6.1 Home > Overview: `GET sales_rep.api.home.home_overview.get_overview`

```json
{
  "header": { ... },
  "sold": { "amount": 620000.0, "target": 800000.0, "percent": 78, "plan_to_date": 670967.74, "status": "behind" },
  "counters": { "visits": 84, "orders": 61, "to_collect": 480000.0, "new_customers": 3, "new_customer_target": 5 },
  "today": { "visits_left_today": 4,
             "next_visit": { "visit": "a1b2c3", "customer": "Sai Durga Electricals", "customer_name": "Sai Durga Electricals", "planned_at": "2026-12-26 11:15:00" } },
  "suggestions": [
    { "kind": "push_item_group", "item_group": "Fans", "change": -23, "compared_with": "2026-11" },
    { "kind": "visit_customer", "customer": "Vasavi Traders", "customer_name": "Vasavi Traders", "days": 45 }
  ],
  "currency": "INR"
}
```

- `sold.status`: `ahead` | `behind` | `no_target` (then `target`, `percent`, `plan_to_date` are null).
- `today.next_visit` is null when nothing is planned for the rest of today.
- Suggestions: `push_item_group` → "Push Fans · Down 23% from November"; `visit_customer` → "Visit Vasavi Traders · No order for 45 days".

### 6.2 Home > Targets: `GET sales_rep.api.home.home_targets.get_targets`

```json
{
  "header": { ... }, "month": "2026-12",
  "sold": 620000.0, "target": 800000.0, "still_to_sell": 180000.0, "per_day_needed": 36000.0,
  "plan_to_date": 670967.74, "status": "behind",
  "groups": [ { "item_group": "Lighting", "image": null, "target": 260000.0, "sold": 240000.0, "to_go": 20000.0 } ],
  "visits": { "done": 84, "target": 104 },
  "new_customers": { "count": 3, "target": 5 },
  "currency": "INR"
}
```

`plan_to_date` is the black "plan for today" line on the progress bar. Targets are null when not set.

### 6.3 Home > Selling: `GET sales_rep.api.home.home_selling.get_selling?item_group=`

```json
{
  "header": { ... },
  "period": { "from": "2026-12-01", "to": "2026-12-26", "compare_from": "2026-11-01", "compare_to": "2026-11-26" },
  "groups": [ { "item_group": "Lighting", "image": null, "amount": 240000.0, "before": 200000.0, "change": 20 } ],
  "items": { "item_group": null, "total": null,
             "rows": [ { "item_code": "EL-LED-09", "item_name": "LED bulb 9 W", "item_group": "Lighting", "image": null,
                         "amount": 138000.0, "before": 117000.0, "change": 18 } ] },
  "currency": "INR"
}
```

Tap a group → call again with `item_group=<name>` (tap again to clear). `change` is null when nothing was
sold in the comparison period. Header subtitle: "Compared with 1 to 26 November".

### 6.4 Home > My work: `GET sales_rep.api.home.home_work.get_my_work`

```json
{
  "header": { ... }, "period": { "from": "2026-12-01", "to": "2026-12-26" },
  "visits_by_day": [ { "date": "2026-12-21", "visits": 7 }, { "date": "2026-12-26", "visits": 2 } ],
  "visit_conversion": 73, "average_order": 10200.0,
  "customers": { "visited": 38, "assigned": 52 }, "open_leads": 5,
  "receivables": { "total": 480000.0, "overdue": 96000.0, "not_due": 384000.0 },
  "days_worked": 18, "started_at": "2026-12-26 09:05:00", "currency": "INR"
}
```

`visits_by_day` has 6 entries (Sundays skipped), the last is today. `visit_conversion`, `average_order`,
`started_at` can be null.

### 6.5 Target history: `GET sales_rep.api.results.target_history.get_target_history?months=6`

```json
{
  "months": [ { "month": "2026-12", "target": 800000.0, "sold": 620000.0, "on_target": null, "current": true, "last_day": "2026-12-31" },
              { "month": "2026-11", "target": 750000.0, "sold": 730000.0, "on_target": false, "current": false, "last_day": "2026-11-30" } ],
  "finished_on_target": 2, "finished_with_target": 5, "days_left": 5, "currency": "INR"
}
```

Newest first. `on_target` is null for the current month and for months without a target (show orange when false).

### 6.6 Reports: `GET sales_rep.api.results.reports.get_report?by=month|customer|item_group&months=`

`months` defaults to 6 for `month` and to 1 (this month) for the other two.

- `by=month`: `{ "rows": [ { "month": "2026-07", "amount": 700000.0 } ], "total": 4220000.0, "best": { "month": "2026-10", "amount": 820000.0 }, "average": 703333.33 }` (oldest first)
- `by=customer`: `{ "rows": [ { "customer": "Krishna Traders", "customer_name": "Krishna Traders", "amount": 86000.0, "orders": 3 } ], "total": ... }` (top 10)
- `by=item_group`: `{ "rows": [ { "item_group": "Lighting", "amount": 240000.0, "share": 39 } ], "total": ... }`

All include `by`, `period` `{from, to, months}` and `currency`.

**Send report**: `POST sales_rep.api.results.reports.send_report` with `by`, `months`, `to` (`me` default, or
`me_and_manager`) → `{ "sent_to": ["pravas@example.com"], "total": "₹6,20,000" }`. Emails go out only if the
ERPNext site has outgoing email set up; show "Sent" on success.

### 6.7 Incentives: `GET sales_rep.api.results.incentives.get_incentives?month=YYYY-MM`

```json
{
  "month": "2026-12", "current": true, "sold": 620000.0, "earned": 6200.0,
  "parts": [
    { "kind": "commission", "rate": 1.0, "base": 620000.0, "amount": 6200.0, "earned": true },
    { "kind": "target_bonus", "at": 800000.0, "amount": 4000.0, "earned": false },
    { "kind": "new_customer_bonus", "goal": 5, "have": 3, "amount": 1000.0, "earned": false }
  ],
  "next_step": { "kind": "target_bonus", "amount": 4000.0, "sell_more": 180000.0 },
  "payouts": [ { "month": "2026-11", "amount": 7300.0, "status": "Paid", "paid_on": "2026-12-05" } ],
  "currency": "INR"
}
```

`next_step` → "Sell ₹1.8 L more for the ₹4,000 bonus" (or `customers_more` for the new-customer bonus); null
when everything is earned. Parts not set up on the Sales Person are left out.

### 6.8 Leaderboard: `GET sales_rep.api.results.leaderboard.get_leaderboard?month=YYYY-MM`

```json
{
  "month": "2026-12", "team": "Vijayawada team", "rank": 3, "size": 9, "gap_to_next": 70000.0,
  "rows": [ { "rank": 1, "sales_person": "Anil K", "sold": 740000.0, "target": 800000.0, "percent": 93, "is_you": false } ],
  "currency": "INR"
}
```

Ranked by percent of each rep's own target. `gap_to_next` is null for first place; `percent` null without a target.

### 6.9 Alerts (bell)

- `GET sales_rep.api.alerts.get_alerts?page=1&page_size=20&unread=0` →
  `{ "data": [ { "name": "...", "subject": "Order SO-0042 approved", "type": "Alert", "document_type": "Sales Order", "document_name": "SO-0042", "read": false, "created": "..." } ], "unread": 3, "pagination": { ... } }`
- `POST sales_rep.api.alerts.mark_read` with `names` (JSON list or comma separated) or `all=1` → `{ "unread": 0 }`

### 6.10 All tools

No API: a fixed menu.

## 7. Items

Five lists share one row shape and paging. Each is its own endpoint because each has its own filters
and sorts. Prices come from `price_list` (default: Selling Settings > Default Price List).

Common list params: `page`, `page_size` (1-50, default 20), `price_list`. Common response:
`{ "data": [rows], "pagination": { page, page_size, total, total_pages, has_next, has_previous }, "price_list": "Standard Selling" }`.

**List row** (minimal):

```json
{
  "item_code": "EL-LED-09", "item_name": "LED bulb 9 W", "item_group": "Lighting", "image": null,
  "uom": "Nos", "pack": { "uom": "Box", "factor": 10 },
  "price": 65.0, "price_uom": "Nos", "offer_price": 58.5,
  "offer": { "kind": "discount", "label": "10% off", "discount_percentage": 10, "discount_amount": null, "rate": null, "min_qty": 0, "title": "Lighting offer", "until": "2026-12-31" },
  "stock": 240.0
}
```

- `pack` is the sales UOM ("Box of 10"); null when the item sells in its stock UOM.
- `price` is per `price_uom`; null when the item has no price in that list.
- `offer_price` is set only for a plain discount with no minimum quantity; show it with the list price struck out.
- `offer.kind`: `discount` (label like "10% off", "₹50 off on 10+", "Special price") or `free_item` ("Buy 10, get 1 free").
- `stock` is in the stock UOM, all warehouses.

| Page | Endpoint | Params | Extra row fields |
|---|---|---|---|
| All / category / search | `sales_rep.api.items.all_items.get_all_items` | `search` (name/code contains, or exact barcode), `item_group`, `sort` = `name` \| `price_low` \| `price_high` \| `stock` \| `newest`, `in_stock=1`, `with_offer=1` | — |
| Top | `sales_rep.api.items.top_selling.get_top_selling` | `period` = `month` (this month) \| `30` \| `90`, `sort` = `qty` \| `amount`, `item_group`, `search`, `in_stock` | `sold_qty`, `sold_amount`, `orders`; response has `period: {from, to}` |
| Overstock | `sales_rep.api.items.overstock.get_overstock` | `cover_days` (30-365, default 90), `sort` = `stock` \| `cover`, `item_group`, `search`, `with_offer` | `sold_90_days`, `days_of_cover` (null = nothing sold in 90 days) |
| Low | `sales_rep.api.items.low_stock.get_low_stock` | `low_qty` (default 20, used when no re-order level), `include_out` (default 1), `sort` = `stock` \| `name`, `item_group`, `search` | `reorder_level`, `out_of_stock`, `incoming_qty` |
| Soon | `sales_rep.api.items.coming_soon.get_coming_soon` | `sort` = `arrival` \| `name`, `item_group`, `search` | `arriving_on`, `incoming_qty`, `late` |

Tags to show on a row (as in the design): Soon → "Arrives 5 Jan"; Low → "Only 6 left" (or "Out of stock");
Top → "410 sold"; with an offer → `offer.label`; otherwise "240 in stock".

**Categories**: `GET sales_rep.api.items.item_categories.get_categories?parent=` →
`{ "parent": "All Item Groups", "data": [ { "item_group": "Lighting", "image": null, "is_group": true, "item_count": 42, "sub_groups": ["Bulbs", "Battens"] } ], "offers_running": 4 }`.
Tap a category → `get_all_items?item_group=Lighting`.

**Item detail**: `GET sales_rep.api.items.item_details.get_item_details?item_code=&customer=&price_list=`

```json
{
  "item": { "item_code": "EL-LED-09", "item_name": "LED bulb 9 W", "item_group": "Lighting", "brand": "Havells",
            "description": "Cool white, B22 base", "image": null, "stock_uom": "Nos", "sales_uom": "Box",
            "is_stock_item": true, "has_batch_no": false, "has_serial_no": false, "min_order_qty": null,
            "disabled": false, "barcodes": ["8901234567890"] },
  "price": { "rate": 65.0, "uom": "Nos", "price_list": "Retail", "offer_price": 58.5, "offer": { ... } },
  "prices": [ { "price_list": "Retail", "uom": null, "rate": 65.0, "currency": "INR", "customer": null, "valid_upto": null },
              { "price_list": "Wholesale", "uom": "Box", "rate": 585.0, "currency": "INR", "customer": null, "valid_upto": null } ],
  "uoms": [ { "uom": "Nos", "factor": 1, "is_stock_uom": true, "is_sales_uom": false },
            { "uom": "Box", "factor": 10, "is_stock_uom": false, "is_sales_uom": true } ],
  "stock": { "total": 240.0, "reserved": 20.0, "projected": 300.0,
             "by_warehouse": [ { "warehouse": "Main Store - PS", "warehouse_name": "Main Store", "actual": 168.0, "reserved": 20.0, "projected": 228.0, "ordered": 80.0 } ] },
  "incoming": [ { "purchase_order": "PUR-ORD-2026-00012", "expected_on": "2027-01-05", "qty": 80.0, "late": false } ],
  "offers": [ { "kind": "discount", "label": "10% off", ... } ],
  "specs": [ { "label": "Colour", "value": "Cool white" }, { "label": "Brand", "value": "Havells" }, { "label": "Warranty", "value": "730 days" } ],
  "sales": { "sold_this_month": 410.0, "my_sold_this_month": 120.0, "last_sold_on": "2026-12-26" },
  "customer": { "customer": "Sai Durga Electricals", "last_bought": { "date": "2026-11-28", "qty": 12, "uom": "Box", "rate": 650.0 } },
  "similar": [ list rows ]
}
```

- Pass `customer` while taking an order: the price list becomes the customer's and `customer.last_bought` shows "Bought 12 last time, on 28 Nov at ₹650". Without it, `customer` is null.
- `stock.by_warehouse` is the "Stock" card ("Main store 168"); `specs` is the "Details" card; `similar` the "Similar items" row.
- Errors: missing `item_code` 417; unknown item or customer 404.

## 8. Transactions

Read only for now: lists, a detail page for every kind, and the status track. Editing comes later with its own endpoints.

Kinds (the tabs): `orders` (Sales Order), `quotes` (Quotation), `invoices` (Sales Invoice), `deliveries` (Delivery Note), `payments` (Payment Entry, money received from customers), `returns` (Sales Invoice returns, i.e. credit notes).

### 8.1 List: `GET /api/method/sales_rep.api.transactions.transaction_listing.get_transactions`

| Param | Values |
|---|---|
| `type` (required) | orders, quotes, invoices, deliveries, payments, returns |
| `scope` | `all` (default, the whole company) or `mine` (made by me, or my Sales Person is in the document's Sales Team) |
| `state` | `submitted` (default), `draft` (the Drafts screen), `cancelled` |
| `status` | one app status of the tab (the response's `statuses` lists them with label and tone) |
| `customer`, `search` | customer ID; document number or customer name contains |
| `from_date`, `to_date` | YYYY-MM-DD |
| `sort` | newest (default), oldest, amount_high, amount_low |
| `page`, `page_size` | as everywhere (max 50) |

Row: `doctype, name, customer, customer_name, date, amount, currency, app_status, label, tone, workflow_state` plus per tab: orders `delivery_date, per_delivered`; quotes `valid_till`; invoices `due_date, outstanding`; deliveries `total_qty`; payments `mode_of_payment, unallocated`; returns `return_against`.

App statuses (label, tone):

| Tab | Statuses |
|---|---|
| orders | draft, placed (Placed), partly_delivered (Part sent), delivered, on_hold, closed, cancelled |
| quotes | draft, open (Sent), partly_ordered, ordered, expired, lost, cancelled |
| invoices | draft, due (To be paid), part_paid, overdue, paid, cancelled |
| deliveries | draft (Being packed), delivered, part_billed, billed, returned, closed, cancelled |
| payments | draft, received, unlinked (Not linked to an invoice yet), cancelled |
| returns | draft, issued (Credit note), settled, cancelled |

Tones: `blue` in progress, `orange` needs attention, `green` done, `grey` finished or not started, `red` cancelled.

### 8.2 Detail: `GET /api/method/sales_rep.api.transactions.transaction_details.get_transaction?doctype=&name=`

`doctype` is the ERPNext doctype (`Sales Order` ...) or the tab name (`orders` ...). Returns everything for the page:
`label/tone`, `customer {id, name, mobile, email, contact, image}`, `track` (below), `items[]`, `totals {total, discount, taxes[], rounding, grand_total, amount, in_words}`, `info` (per tab: delivery date, valid till, due date, outstanding, transport, payment mode/reference ...; empty keys left out), `payment_schedule[]`, `references[]` (payments), `addresses {billing, shipping}`, `terms`, `links[]` (connected transactions with their status, grouped by kind, oldest first) and `actions[]` (`share`, `whatsapp`, `call`, `customer`). 404 for an unknown document; payments that are not from a customer are refused.

### 8.3 Status track (`track` in the detail, or `GET .../transactions.workflow.get_workflow?type=&name=`)

Fetched live for each document:

- **source `workflow`**: the doctype has an active ERPNext Workflow. `steps` are its states in their configured order with the document's position (`done` / `current` / `todo`) and the state's colour as `tone`. States styled *Danger* or that cancel the document are side exits: when the document is in one, `stopped` holds it. `next[]` lists the transitions from the current state (`action`, `next_state`, `role`, `mine` = I have the role), for information only.
- **source `lifecycle`**: no workflow, so the steps come from the document's own progress: orders Placed, Sent, Delivered, Billed; quotes Made, Sent, Ordered; invoices Raised, Part paid, Paid (with an `alert` when overdue); deliveries Packed, Sent, Billed; payments Entered, Received, Linked to invoices; returns Entered, Credit note issued, Settled. `stopped` covers cancelled, closed, on hold, lost and expired.

Draw `steps` as the stepper; when `stopped` is set, show it as a card instead of the stepper.

## 9. Cart and placing orders

The cart is a draft Quotation for one customer, marked as the rep's cart (custom field `sales_rep_is_cart`), so it stays out of the Quotes tab. One open cart per rep per customer; it is created by the first item and deleted when the last one is removed. Prices are always ERPNext's: the customer's price list (or their customer group's, else the default), pricing rules (discounts and free items), taxes and rounding are worked out on every save.

### 9.1 Prices for the customer in item lists and item detail

Every item list and `get_item_details` take `customer`: prices then come from that customer's price list and offers include their pricing rules. Each list row and the item detail have `units[]`: `{uom, factor, rate, default}`, every unit the item is sold in with its price (the unit's own Item Price, else the stock price × factor). `default` is the unit to start with (Sales UOM, else stock UOM). The exact price after quantity-based rules comes back from the cart.

### 9.2 Cart: `sales_rep.api.cart.cart`

| Call | |
|---|---|
| `GET get_cart?customer=` | the cart plus `customer` (address, credit limit, outstanding, credit left, over_credit_by) |
| `POST update_cart` `customer`, `changes` | change lines, one save per call |
| `POST clear_cart` `customer` | delete the cart |

`changes` is a JSON list; each change sets one line's **final state**, keyed by `item_code` + `uom`:
```json
[{"item_code": "LED9", "uom": "Box", "qty": 3},
 {"item_code": "WIRE", "uom": "Nos", "qty": 4, "rate": 1700, "note": "Cut in 10 m pieces"},
 {"item_code": "MCB16", "uom": "Nos", "qty": 0}]
```
`qty` 0 removes the line; `rate` is a price the rep typed (any price above 0; `null` goes back to the list price and pricing rules); `note` is the line's note. Changing a line's unit = `qty: 0` on the old unit and the qty on the new one.

The response is the whole cart: `cart` (null when empty), `count`, `currency`, `price_list`, `note`, `lines[]` (`line, item_code, item_name, image, uom, qty, conversion_factor, stock_uom, price_list_rate, rate, amount, discount_percentage, rep_rate, note, is_free_item, offer, stock, short_by`), `totals` (same as the transaction detail), `warnings[]` (`kind: stock | credit`, `text`).

**Making it feel instant:** update the screen straight away from your own state (qty × the unit price you know), send the latest state of every changed line about 300 ms after the last tap (one `update_cart` at a time, the next batch waits for the reply), and replace your numbers with the response: it has the real rate after pricing rules, free items, taxes and totals. Because changes are final states, a retry never doubles a quantity.

### 9.3 Open carts: `GET sales_rep.api.cart.my_carts.get_my_carts`

`data[]`: `cart, customer, customer_name, count, amount, currency, updated_on`, newest first.

### 9.4 Place: `POST sales_rep.api.cart.checkout.place_order`

`customer`, `place_as` = `order` (default) or `quote`, `delivery_date` (YYYY-MM-DD, default tomorrow, orders only), `note` (for the office / warehouse).

- **order**: the cart Quotation is submitted and a **draft Sales Order** (docstatus 0, for review) is made from it with ERPNext's mapping, so the order shows which quote it came from. Typed rates carry over. If the customer has no Sales Team, the rep's Sales Person gets 100%.
- **quote**: the cart becomes a normal draft Quotation.

Returns `{doctype, name, quotation, amount}`: open it with `transaction_details.get_transaction`. Stock and credit only warn.

## 10. Suggested app flow

1. **First launch:** create and persist a UUID `device_id`.
2. **App start:** token stored? → `GET me` → 200: home screen; 401: login screen.
3. **Login screen:** `POST login` → store token and profile → home.
4. **Customers tab:** segmented control *Mine / All* (opens on *Mine*, so the first load sends
   `sales_person=me`), plus an *Overdue* toggle that maps to the four queries in 4.1. Search bar
   on top, sort menu (Name / Recent / Overdue).
5. **Row layout:** name, city, overdue badge (`overdue_amount` with `overdue_days` days, red
   when > 0), "Last order: N days ago" (or "No orders yet"), "N orders in 30 days".
   Tapping a row opens the customer detail screen (section 5).
6. **Customer detail:** overview on open, transactions per tab and page (5, table at the top).
7. **Settings:** "My devices" (3.5, with revoke via 3.6), "Log out" (3.3), "Log out everywhere" (3.4).
8. **Global HTTP layer:** add the bearer header; on 401 from any non-login call, clear the token
   and route to login.

## 11. Test account

A test Sales Rep user exists (`Pravas`, linked to Sales Person `Pravas`). Get the password from
the backend team; never commit it to the app repo. A Postman collection, "Sales Rep API", has
ready-made requests for every call above.
