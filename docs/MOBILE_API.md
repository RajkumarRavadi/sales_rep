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

## 6. Suggested app flow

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

## 7. Test account

A test Sales Rep user exists (`Pravas`, linked to Sales Person `Pravas`). Get the password from
the backend team; never commit it to the app repo. A Postman collection, "Sales Rep API", has
ready-made requests for every call above.
