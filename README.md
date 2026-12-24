# Bblog Web Security Laboratory

Bblog is a local blog-style Flask application for demonstrating common web security vulnerabilities and their countermeasures. It includes a normal user interface and a separate presenter interface, with intentionally vulnerable behavior isolated behind a globally synchronized security mode.

The laboratory demonstrates:

- SQL injection in post search and login authentication.
- Stored and reflected cross-site scripting (XSS).
- Brute-force authentication failures, temporary lockout, and extended account lockout.

The application is intended for localhost demonstrations only. It uses synthetic accounts and seeded data.

## Technology stack

| Area | Implementation |
| --- | --- |
| Language | Python 3.13 or newer |
| Web framework | Flask 3.1 |
| Templates | Jinja2 |
| Frontend | HTML, CSS, and vanilla JavaScript |
| Database | SQLite through Python's `sqlite3` module |
| Password hashing | Argon2id through `argon2-cffi` |
| Browser demonstration | Python Playwright with Chromium |
| Testing | Pytest |
| Filesystem paths | `pathlib` |

Runtime dependencies and test dependencies are pinned in `requirements.txt`. The project does not require Docker, WSL, or an external database.

## System architecture

`run.py` creates two Flask application roles:

| Role | Port | Responsibilities |
| --- | --- | --- |
| Blog | `127.0.0.1:5000` | Registration, login, logout, profile, posts, search, comments |
| Lab/presenter | `127.0.0.1:5001` | Security mode, demonstration guide, attacker panel, reset controls |

Both roles share the SQLite database in `instance/app.db` when running normally. The application factory in `app/__init__.py` registers blog blueprints only for the blog role and presenter blueprints only for the lab role.

`run.py --browser-demo` is different: it starts only the presenter on port 5001 and reserves port 5000 for an isolated Playwright process. Each browser scenario creates a temporary seeded SQLite database and serves a disposable blog instance on port 5000.

Security mode defaults to Secure Mode. The mode is stored in the `lab_settings` table and is read by both application roles, so changing it on the Lab Guide affects the blog without restarting the servers. Login, logout, and registration do not clear or change the selected mode.

## Project structure

```text
.
├── app/
│   ├── __init__.py              # Flask application factory
│   ├── authentication.py        # Login verification and SQLi/secure policy dispatch
│   ├── browser_demo.py          # Playwright subprocess lifecycle
│   ├── config.py                # Paths, loopback ports, and app configuration
│   ├── db.py                    # SQLite connections and Flask CLI commands
│   ├── login_limits.py          # Temporary and extended login lockout policy
│   ├── security.py              # Security mode and Argon2id helpers
│   ├── routes/
│   │   ├── auth.py              # Register, login, logout, profile
│   │   ├── blog.py              # Posts, search, comments
│   │   ├── lab.py               # Guide, attacker panel, reset, demo APIs
│   │   └── security_mode.py     # Security mode toggle endpoint
│   ├── static/                  # CSS and browser JavaScript
│   ├── templates/               # Blog, authentication, and lab templates
│   ├── schema.sql               # Database schema
│   └── seed.sql                 # Predictable demonstration data
├── tests/
│   ├── test_app_flows.py        # Normal application behavior
│   ├── test_sqli.py             # SQL injection demonstrations
│   ├── test_xss.py              # Stored and reflected XSS demonstrations
│   ├── test_login_limits.py     # Authentication lockout backend behavior
│   ├── test_login_browser.py    # Chromium login demonstrations
│   ├── test_browser_demo.py     # Presenter subprocess lifecycle
│   └── test_security_mode.py    # Mode isolation and server-role behavior
├── init_db.py                   # Cross-platform database reset script
├── run.py                       # Normal and browser-demonstration startup
├── requirements.txt             # Pinned Python dependencies
├── README.md
└── BRUTE_FORCE_DEMO.md
```

## Installation

Use Python 3.13 or newer.

### Linux

```sh
git clone https://github.com/anvnh/security.git
cd security
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python init_db.py init
```

### Windows PowerShell

```powershell
git clone https://github.com/anvnh/security.git
cd security
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe init_db.py init
```

Virtual-environment activation is optional because the commands above invoke the environment's Python executable directly.

## Database setup and reset

Initialize or recreate and reseed the database:

```sh
python init_db.py init
```

Reset it to the predictable demonstration state:

```sh
python init_db.py reset
```

The equivalent Flask CLI commands require a running or initialized application environment:

```sh
python -m flask --app run:app init-db
python -m flask --app run:app reset-db
python -m flask --app run:app unlock-account alice
```

Database operations use `pathlib` and create `instance/` automatically. The database, virtual environment, and generated files should not be committed.

## Startup modes

### Normal laboratory

```sh
python run.py
```

This starts:

- the user blog on `127.0.0.1:5000`
- the presenter/lab server on `127.0.0.1:5001`

Stop it with `Ctrl+C`.

### Playwright browser demonstration

```sh
python run.py --browser-demo
```

This starts only the presenter/lab server on port 5001. Port 5000 must be free because the selected Hacker Simulator scenario starts a separate disposable Bblog server on port 5000 with a fresh SQLite database.

Stop the browser demonstration with the Hacker Simulator's **Stop** or **Reset** control, then stop the presenter with `Ctrl+C`. To return to the full normal laboratory, run `python run.py` after all port 5000 processes have stopped.

## Application URLs

| URL | Purpose |
| --- | --- |
| `http://127.0.0.1:5000/` | Blog feed, pagination, and post search |
| `http://127.0.0.1:5000/register` | Create a local account |
| `http://127.0.0.1:5000/login` | Login page |
| `http://127.0.0.1:5000/profile` | Authenticated user profile |
| `http://127.0.0.1:5000/posts/<post_id>` | Read a post and view or add comments |
| `http://127.0.0.1:5001/lab/guide` | Presenter guide and security mode control |
| `http://127.0.0.1:5001/lab/attacker` | Credential-exfiltration listener demonstration |
| `http://127.0.0.1:5001/lab/attacker?tab=brute-force` | Hacker Simulator for Playwright authentication demonstrations |

The lab routes are not registered on the blog server. The normal blog does not render a security toggle.

The presenter guide also exposes reset and XSS/SQLi test payloads. Resetting the laboratory recreates the schema and seed data, restores Secure Mode, and clears lab-run observations.

## Demonstrations

### SQL injection

The search route at `/` constructs SQL directly from the `q` parameter in Vulnerable Mode. It can exfiltrate seeded user records and password hashes with a UNION payload.

Secure Mode binds search text as parameters and also paginates normally. The same payload is treated as literal text.

The login route in Vulnerable Mode constructs SQL directly from the submitted username. A UNION payload can select another user's row, and Argon2id verifies the submitted password against that selected row. Secure Mode uses a parameterized username lookup and Argon2id verification.

Legitimate credentials work in both modes. Password hashes remain Argon2id in both modes.

### Stored and reflected XSS

Stored XSS is demonstrated through authenticated post comments. Vulnerable Mode renders stored comment HTML with Jinja's `safe` filter. Secure Mode allows Jinja2 auto-escaping to render payloads as text.

Reflected XSS is demonstrated by rendering the search `q` parameter in the search banner. Vulnerable Mode uses `safe`; Secure Mode encodes the query as HTML text. The guide documents both the stored and reflected payload chains.

### Brute force and account lockout

The Hacker Simulator runs fixed Playwright tests against an isolated Bblog instance:

- **Brute Force Attack** in Vulnerable Mode: five known-invalid submissions plus one valid login for Alice. The valid sign-in succeeds.
- **Brute Force Attack** in Secure Mode: five failures trigger a 60-second temporary lock. The sixth valid credential submission receives `429` and cannot create a session.
- **Extended Account Lockout** in Secure Mode: ten consecutive failures trigger a 24-hour lock, with the temporary lock crossed using an accelerated test clock.

For complete presentation steps and troubleshooting, see [BRUTE_FORCE_DEMO.md](BRUTE_FORCE_DEMO.md).

## Security mode and account controls

- Secure Mode is the default.
- The Lab Guide toggle persists the mode in SQLite.
- The toggle is available only on `127.0.0.1:5001/lab/guide`.
- The blog server, XSS listener, and attacker views do not expose the toggle UI.
- Password hashing and verification remain enabled in both modes.
- Secure login uses a 60-second rolling observation window.
- Five failures in that window trigger a 60-second temporary lock.
- Ten consecutive failures on an existing account trigger a 24-hour lock.
- Requests blocked during a lock return `429`; they do not recheck a password or extend the deadline.
- A successful login, an operator account recovery, or an applicable lock expiry clears account lock state.

Recover a live account only after verifying the owner through a trusted channel:

```sh
python -m flask --app run:app unlock-account alice
```

This command clears only that account's lock and failure history; it does not create a login session.

## Playwright and Chromium installation

Python Playwright is pinned in `requirements.txt`.

```sh
python -m pip install -r requirements.txt
python -m playwright install --no-shell chromium
```

On Linux, install browser system dependencies if Chromium reports missing libraries:

```sh
python -m playwright install --with-deps --no-shell chromium
```

The Chromium browser is separate from the Flask process. Playwright browser demonstrations require port 5000 to be available.

## Automated testing

Run the complete suite:

```sh
python -m pytest
```

The suite contains 60 collected tests. It covers application flows, SQL injection, stored and reflected XSS, security-mode isolation, login lockouts, Playwright browser behavior, and presenter process lifecycle.

Run focused suites:

```sh
python -m pytest -q tests/test_sqli.py
python -m pytest -q tests/test_xss.py
python -m pytest -q tests/test_security_mode.py
python -m pytest -q tests/test_login_limits.py
python -m pytest -q tests/test_browser_demo.py
```

Run the Chromium login suite:

```sh
python -m pytest -q tests/test_login_browser.py
```

Port 5000 must be free before the Chromium suite starts. Set `BBLOG_BROWSER_FAST=1` only for fast local headless runs:

```sh
BBLOG_BROWSER_FAST=1 python -m pytest -q tests/test_login_browser.py
```

On Windows PowerShell:

```powershell
$env:BBLOG_BROWSER_FAST="1"
python -m pytest -q tests/test_login_browser.py
Remove-Item Env:BBLOG_BROWSER_FAST
```

For backend-only checks when Chromium is unavailable:

```sh
python -m pytest -q --ignore=tests/test_login_browser.py
```
