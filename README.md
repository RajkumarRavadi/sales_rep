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
