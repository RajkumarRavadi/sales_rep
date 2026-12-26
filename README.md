### Sales Rep

Sales rep app for Plusone, built on ERPNext

### Installation

You can install this app using the [bench](https://github.com/frappe/bench) CLI:

```bash
cd $PATH_TO_YOUR_BENCH
bench get-app $URL_OF_THIS_REPO --branch main
bench install-app sales_rep
```

### Contributing

This app uses `pre-commit` for code formatting and linting. Please [install pre-commit](https://pre-commit.com/#installation) and enable it for this repository:

```bash
cd apps/sales_rep
pre-commit install
```

Pre-commit is configured to use the following tools for checking and formatting your code:

- ruff
- eslint
- prettier
- pyupgrade

### License

mit

## Mobile login API (multi-device)

Extends Frappe through the `auth_hooks` hook. Frappe and ERPNext core are not modified.

Only users with the **Sales Rep** role can sign in (the role is created on install/migrate).
Each device gets its own token, so a rep can be signed in on several phones at once and
sign any of them out separately.

### Sign in

```
POST /api/method/sales_rep.api.auth.login
usr=<email | mobile | username>  pwd=<password>
device_id=<stable unique id of this install>  device_name=<optional>
platform=Android|iOS|Web|Other  app_version=<optional>
```

Response (`message`): `token`, `token_type`, `expires_on`, `session`, plus the user,
employee and sales person linked to the account.

### Authenticated requests

Send the token on every request, including normal Frappe/ERPNext APIs:

```
Authorization: Bearer sr_<session>.<secret>
```

| Endpoint | Method | Purpose |
|---|---|---|
| `sales_rep.api.auth.me` | GET | Current user and this device |
| `sales_rep.api.auth.sessions` | GET | All my signed-in devices |
| `sales_rep.api.auth.logout` | POST | Sign out this device |
| `sales_rep.api.auth.logout_all` | POST | Sign out all devices (`keep_current=1` keeps this one) |
| `sales_rep.api.auth.revoke_session` | POST | Sign out one of my other devices (`session=<id>`) |

### Rules

- Tokens are stored only as SHA-256 hashes (`Sales Rep Device Session`).
- Idle timeout: a device unused for 30 days must sign in again (`sales_rep_token_ttl_days`).
- Device limit: 5 per user; the least recently used device is signed out (`sales_rep_max_devices`, 0 = unlimited).
- Signing in again with the same `device_id` replaces that device's old token.
- Login is rate limited (10 attempts per 5 minutes per IP) and uses ERPNext's normal
  password checks, lockouts, disabled-user and login-hour rules.
- Accounts with two-factor authentication enabled are refused for now.
- Admins can see and revoke devices in **Sales Rep Device Session**.

## Customer List API

`GET /api/method/sales_rep.api.customers.customer_listing.get_customers` (Bearer token from login;
the old path `sales_rep.api.customer.get_customers` still works)

| Param | Default | Rules |
|---|---|---|
| `page` | 1 | 1-based |
| `page_size` | 20 | 1–50 |
| `search` | — | name, customer ID or mobile, "contains" |
| `sort` | `name` | `name` (A–Z), `recent` (last modified first), `overdue` (highest overdue amount first) |
| `sales_person` | — | omit = all customers; a Sales Person name (e.g. `Pravas`) = only their customers; `me` = the signed-in rep's own customers |
| `overdue` | `0` | `1` = only customers with an overdue invoice |

Filters combine, so the app's screens are:

| Screen | Query |
|---|---|
| All customers | *(no filter)* |
| My customers | `sales_person=me` |
| All overdue customers | `overdue=1` |
| My overdue customers | `sales_person=me&overdue=1` |

Response (`message`):
- `data`: rows with `customer`, `customer_name`, `mobile_no`, `territory`, `address` (one line),
  `city`, `pincode`, `image`, plus the sales figures below.
- `pagination`: `page`, `page_size`, `total`, `total_pages`, `has_next`, `has_previous`.
- `filters`: the filters that were applied, `{"sales_person": "Pravas" | null, "overdue": true | false}`.

Sales figures per row:

| Field | Meaning |
|---|---|
| `overdue_amount` | Sum of `outstanding_amount` on submitted Sales Invoices whose `due_date` is before today |
| `overdue_days` | Days since the oldest overdue invoice's due date (0 if nothing is overdue) |
| `last_order_date` | Latest `transaction_date` of a submitted Sales Order (null if none) |
| `days_since_last_order` | Days since `last_order_date` (null if no orders) |
| `orders_last_30_days` | Submitted Sales Orders dated today − 30 days or later |

Drafts and cancelled documents are not counted. Amounts are as stored on the invoices (no
currency conversion).

`sales_person` filters on the customer's **Sales Team** table. `me` resolves user → Employee
(`user_id`) → Sales Person (`employee`); if that chain is missing the response is an empty list
plus a `warning`. An unknown Sales Person name, a bad `sort` or a bad `overdue` value returns HTTP 417.

## Customer detail APIs

| Endpoint | Serves |
|---|---|
| `GET sales_rep.api.customers.customer_details.get_customer_overview?customer=&months=` | About + Insights tabs |
| `GET sales_rep.api.customers.customer_transactions.get_customer_transactions?customer=&type=orders\|invoices&page=&page_size=&status=` | Transactions tab, paginated |

Field definitions are in each file's docstring and in `docs/MOBILE_API.md` section 5. The
"Best time to visit" Custom Field on Customer (`sales_rep_best_visit_time`) is created by the
app on install and migrate (`sales_rep/setup/install.py`).

## Home and Results APIs

"Sold" = submitted Sales Orders, credited to a Sales Person through each order's Sales Team rows
(`allocated_amount`, or `base_net_amount x allocated_percentage` for item lines), the same way
ERPNext's Sales Person-wise reports credit sales. All are GET for the signed-in rep unless noted.

| Endpoint | Screen |
|---|---|
| `sales_rep.api.home.home_overview.get_overview` | Home > Overview |
| `sales_rep.api.home.home_targets.get_targets` | Home > Targets |
| `sales_rep.api.home.home_selling.get_selling?item_group=` | Home > Selling |
| `sales_rep.api.home.home_work.get_my_work` | Home > My work |
| `sales_rep.api.results.target_history.get_target_history?months=6` | Target history |
| `sales_rep.api.results.reports.get_report?by=month\|customer\|item_group&months=` | Reports |
| `sales_rep.api.results.reports.send_report` (POST `by`, `months`, `to=me\|me_and_manager`) | Reports > Send report |
| `sales_rep.api.results.incentives.get_incentives?month=YYYY-MM` | Incentives |
| `sales_rep.api.results.leaderboard.get_leaderboard?month=YYYY-MM` | Leaderboard |
| `sales_rep.api.alerts.get_alerts`, `sales_rep.api.alerts.mark_read` (POST) | Bell on Home |

## Transaction APIs (read only)

| Endpoint | Screen |
|---|---|
| `sales_rep.api.transactions.transaction_listing.get_transactions?type=orders\|quotes\|invoices\|deliveries\|payments\|returns&scope=all\|mine&state=submitted\|draft\|cancelled&status=&customer=&search=&from_date=&to_date=&sort=&page=&page_size=` | Transactions tabs, Drafts |
| `sales_rep.api.transactions.transaction_details.get_transaction?doctype=&name=` | Detail page of any transaction |
| `sales_rep.api.transactions.workflow.get_workflow?type=&name=` | Status track alone (ERPNext Workflow, or the document's own progress) |

See `docs/MOBILE_API.md` section 8.

## Cart and order APIs

The cart is a draft Quotation marked `sales_rep_is_cart` (one per rep per customer). Prices come from
ERPNext on every save; a rate the rep types (`sales_rep_rate` on the line) is kept by the
`validate` hook in `api/cart/rates.py` on Quotation and Sales Order.

| Endpoint | Screen |
|---|---|
| `GET sales_rep.api.cart.cart.get_cart?customer=` | Cart, order preview |
| `POST sales_rep.api.cart.cart.update_cart` (`customer`, `changes` JSON) | Add / change / remove lines |
| `POST sales_rep.api.cart.cart.clear_cart` (`customer`) | Empty the cart |
| `GET sales_rep.api.cart.my_carts.get_my_carts` | Open carts across customers |
| `POST sales_rep.api.cart.checkout.place_order` (`customer`, `place_as=order\|quote`, `delivery_date`, `note`) | Place order / save as quote |

Item lists and item details take `customer` for that customer's prices and return `units[]`.
See `docs/MOBILE_API.md` section 9.

Data they read, and where to set it up in ERPNext:

| What | Where |
|---|---|
| Monthly sales target, per item group | Sales Person > Targets (fiscal year, item group, amount, Monthly Distribution) |
| Visits per month, new customers per month, target bonus, new-customer bonus | Sales Person > "Sales Rep app: monthly goals and bonuses" (custom fields added by this app) |
| Commission % | Sales Person > Commission Rate |
| Team for the leaderboard | The Sales Person's parent in the Sales Person tree |
| Visits | **Sales Rep Visit** (new doctype: planned time, check-in, check-out) |
| Incentive payouts | **Sales Rep Incentive Payout** (new doctype) |
| Started today / days worked | HRMS Employee Checkin if installed and used, else visit check-ins |

Field definitions are in each endpoint file's docstring and in `docs/MOBILE_API.md` section 6.
Shared queries live in `sales_rep/utils/sales.py` (sold), `utils/targets.py` and `utils/visits.py`.
A patch adds an index on Sales Team `(sales_person, parenttype)` so these stay fast.

## Item APIs

One file per page in `sales_rep/api/items/`, plus `common.py` (row shape, price, stock, pack and
offer lookups shared by all of them). Lists pick and order item codes in one paginated SQL query and
then load prices, stock, pack size and offers for that page only.

| Endpoint | Page | Sorts | Filters |
|---|---|---|---|
| `items.all_items.get_all_items` | All items, a category, search / barcode | name, price_low, price_high, stock, newest | search, item_group, in_stock, with_offer |
| `items.top_selling.get_top_selling` | Top | qty, amount | period (month, 30, 90), item_group, search, in_stock |
| `items.overstock.get_overstock` | Overstock | stock, cover | cover_days, item_group, search, with_offer |
| `items.low_stock.get_low_stock` | Low | stock, name | low_qty, include_out, item_group, search |
| `items.coming_soon.get_coming_soon` | Soon | arrival, name | item_group, search |
| `items.item_categories.get_categories` | Categories | | parent |
| `items.item_details.get_item_details` | Item detail | | item_code, customer, price_list |

All lists take `page`, `page_size` (1-50, default 20) and `price_list` (default: Selling Settings).
Definitions are in each file's docstring and `docs/MOBILE_API.md` section 7.

See [docs/MOBILE_API.md](docs/MOBILE_API.md) for the mobile app integration guide.

## Code layout

```
sales_rep/
  api/            HTTP endpoints; each file holds all the code for its endpoints
    auth.py         login / logout / me / sessions
    customer.py     old path alias for customers/customer_listing.get_customers
    customers/
      customer_listing.py       get_customers (list, filters, sort, overdue / order figures)
      customer_details.py       get_customer_overview (About + Insights)
      customer_transactions.py  get_customer_transactions (orders / invoices)
    home/           Home tabs: header.py (shared), home_overview, home_targets, home_selling, home_work
    results/        target_history, reports (+ send_report), incentives, leaderboard
    alerts.py       notification bell
    items/          common.py, all_items, top_selling, overstock, low_stock, coming_soon,
                    item_categories, item_details
    cart/           common.py, cart (get / update / clear), my_carts, checkout (place_order),
                    rates.py (validate hook keeping rates the rep typed)
    transactions/   common.py (kinds, scope, status rules), transaction_listing, transaction_details,
                    workflow (status track from ERPNext Workflow or the document's progress)
  utils/          shared helpers
    pagination.py         page/page_size parsing + pagination block (pure Python)
    rep.py                user -> Employee -> Sales Person, role checks
    customer.py           customer look-up (404), default company, currency
    text.py               search cleaning, LIKE escaping, short address, flags (pure Python)
    dates.py              day/month helpers, order gap, days late (pure Python)
    transaction_status.py order / invoice app_status mapping (pure Python)
    sales.py              "sold" queries (Sales Team on submitted Sales Orders), receivables
    targets.py            monthly targets from Sales Person > Targets
    visits.py             Sales Rep Visit queries, work start / days worked
  setup/
    demo.py         demo data + test fixtures
    install.py      Custom Fields created on install / migrate
  tests/          unit tests (pure) and integration tests (need a site)
  auth.py         bearer-token validation (auth_hooks)
```

## Tests

```
# everything, inside the bench
bench --site <site> set-config allow_tests true
bench --site <site> run-tests --app sales_rep

# pure unit tests only, no site needed
python -m unittest sales_rep.tests.test_pagination sales_rep.tests.test_text sales_rep.tests.test_dates sales_rep.tests.test_transaction_status
```

## Demo data

```
bench --site <site> execute sales_rep.setup.demo.create_demo_data --kwargs "{'user': 'pravas@example.com'}"
bench --site <site> execute sales_rep.setup.demo.delete_demo_data
```
