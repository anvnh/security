# Web Security Demonstration Laboratory

A minimal blog-style web application built to demonstrate common web security vulnerabilities and their production-grade countermeasures:

- **SQL Injection (SQLi) — Full Attack Chain**:
  - Phase 1: Data Exfiltration via Search (`/?q=`)
  - Phase 2: Authentication Bypass via Login (`/login`)
- **Stored Cross-Site Scripting (XSS)**: Unescaped user-controlled content vs Context-aware output encoding

---

## Technology Stack

- **Language**: Python 3.13+
- **Backend Framework**: Flask
- **Frontend**: HTML5, CSS3, Vanilla JavaScript, Jinja2
- **Database**: SQLite (Python's built-in `sqlite3`)
- **Password Hashing**: Argon2id (`argon2-cffi`)
- **Testing**: Pytest

---

## Architecture Overview

```
security/
├── app/
│   ├── __init__.py          # Flask application factory (create_app)
│   ├── config.py            # App configuration with pathlib support
│   ├── security.py          # Centralized security mode management & Argon2id
│   ├── db.py                # Database connection, init, reset, and CLI commands
│   ├── schema.sql           # Database schema definition
│   ├── seed.sql             # Predictable demonstration seed data (8 users)
│   ├── routes/
│   │   ├── auth.py          # Register, login (SQLi Auth Bypass target), logout
│   │   ├── blog.py          # Post list, search (SQLi Data Exfiltration target), comments (XSS target)
│   │   ├── security_mode.py # Security mode toggle endpoint
│   │   └── lab.py           # Demonstration guide (/lab/guide) and reset endpoint
│   ├── static/
│   │   ├── css/
│   │   │   ├── style.css    # Minimal GitHub-dark inspired theme
│   │   │   └── lab.css      # Lab guide specific styling
│   │   └── js/
│   │       ├── main.js      # Vanilla JS for toggle
│   │       └── lab.js       # Copy-to-clipboard functionality
│   └── templates/
│       ├── base.html        # Base layout with floating security toggle
│       ├── auth/            # Sign in and registration templates
│       ├── blog/            # Feed, search, and post detail templates
│       └── lab/
│           └── guide.html   # Presenter demonstration guide
├── tests/                   # Pytest test suite (100% vulnerability coverage)
├── requirements.txt         # Pinned production dependencies
├── run.py                   # Application launch script (binds to 127.0.0.1)
├── init_db.py               # Cross-platform database initialization and reset script
└── README.md                # Project documentation and setup instructions
```

---

## Setup Instructions

### Prerequisites
- Python 3.13 or newer installed.
- Git.

### Linux Setup
```bash
# 1. Clone repository (if not already done)
git clone https://github.com/anvnh/security.git
cd security

# 2. Create virtual environment
python3 -m venv .venv

# 3. Activate virtual environment
source .venv/bin/activate

# 4. Install pinned dependencies
pip install -r requirements.txt

# 5. Initialize database
python init_db.py init

# 6. Run the application
python run.py
```

### Windows Setup (Command Prompt or PowerShell)
```cmd
:: 1. Navigate to directory
cd security

:: 2. Create virtual environment
python -m venv .venv

:: 3. Activate virtual environment
:: Command Prompt:
.venv\Scripts\activate.bat
:: Or PowerShell:
.venv\Scripts\Activate.ps1

:: 4. Install pinned dependencies
pip install -r requirements.txt

:: 5. Initialize database
python init_db.py init

:: 6. Run the application
python run.py
```

The application runs two local servers simultaneously:
- **User Blog (`http://127.0.0.1:5000/`)**: Clean user-facing blog without lab controls or security toggle UI.
- **Lab Guide (`http://127.0.0.1:5001/lab/guide`)**: Presenter demonstration guide with the global security mode toggle and lab reset control.
- **Attacker C2 Panel (`http://127.0.0.1:5001/lab/attacker`)**: XSS Laboratory listener and Brute Force Laboratory simulator.

---

## Security Mode Toggle

The security mode toggle is exclusively available on the presenter guide (`http://127.0.0.1:5001/lab/guide`):
- **Default State**: **Secure Mode** (`ON`).
- **Toggle**: Switch between **Secure Mode** and **Vulnerable Mode** without restarting the servers.
- **Global SQLite State**: Mode is stored in SQLite (`lab_settings`) so changes made on `:5001/lab/guide` immediately apply across all clients visiting `:5000`.
- **Isolated Controls**: Neither `:5000` (User Blog) nor `:5001/lab/attacker` exposes the security toggle.
- **Password Hashing**: Argon2id password hashing remains active in both modes.

---

## Demonstration Guide (`http://127.0.0.1:5001/lab/guide`)

Visit `http://127.0.0.1:5001/lab/guide` for full presenter instructions, copyable payloads, and expected outputs.

### Password Guessing and Rate Limiting

Keep local `/login` open before starting a run. **Live Authentication Monitor**
stays hidden until a run starts and shows only isolated test checks. The open view keeps results after completion
or Stop. Reset clears the test results and hides the monitor. It displays the
outcome, failed checks, HTTP status, processing time, and Retry-After from the
backend. The failure count is for the current check run.

The Attacker Panel compares the latest completed run in each mode. Run the
check suite, switch Security Mode in the Lab Guide, then run it again. The
comparison and isolated monitor use in-memory results shared by the two Flask
apps when started together with `python run.py`. Reset clears the lab results.

The local Lab Guide includes a browser-only model that compares six synthetic
login outcomes in both security modes. It reports submissions, password checks,
virtual elapsed time, and whether the final submission would be accepted.

Open **Brute Force Laboratory** at
`http://127.0.0.1:5001/lab/attacker?tab=brute-force`. **Start** reads the
current Security Mode from SQLite and runs fixed regression checks against
`/login` through Flask's test client and a disposable SQLite database. The
suite checks a known valid credential, repeats a known invalid credential
five times, then rechecks the valid credential. The log shows actual HTTP
status, Retry-After, backend processing time, and stored failure counts.
**Stop** cancels the remaining checks and retains results. A check already
in progress can finish in its disposable database. **Reset** also clears
the results in the Attacker Panel. The check session and disposable database
are separate from the browser session and live database.

In the scenario selector, **Mode comparison** follows the currently selected
mode. In Secure Mode, **Temporary lockout and expiry** verifies HTTP 429
(`Rate Limited`) immediately after lockout and one second before expiry,
then checks that the same valid credential signs in at 60 seconds.
**Extended account lockout and expiry** verifies HTTP 429 (`Account Locked`)
after the tenth failure and a successful sign-in at the 24-hour boundary.
Only the isolated app uses a test clock. The UI reports backend lock time
remaining at each check and measures actual processing time separately.
Reset discards the latest check, the last blocked observation, completed
comparisons, and any active test run.

In Secure Mode, five failures in a rolling 60-second window trigger a new
60-second lock from the fifth failure. Ten consecutive failures on an existing
account trigger a 24-hour lock, including failures made across temporary
lockouts. The triggering failed authentication returns HTTP 401; later blocked
requests return HTTP 429 with Retry-After, skip password verification, and
neither count as failures nor extend the deadline. Both modes use Argon2id.

A successful Secure Mode login, extended lock expiry, or operator recovery
clears the consecutive count. For recovery, verify the owner's identity through
a trusted channel, then run `python -m flask --app run:app unlock-account USERNAME`
from an authorized local shell. The command clears only that account's lock
and failure history and does not sign anyone in. The lab reset clears all locks.
Existing databases create the lock table on their next Secure Mode login.

Account-level lockout still permits a denial of service against a known username.
Blocked requests cannot keep extending a lock, and unknown usernames cannot
receive a 24-hour lock. The longer response on known usernames can reveal
account existence in this local lab. Login lock state and monitor events never
include submitted passwords.

### Pre-seeded Accounts
| Username | Password | Role |
| --- | --- | --- |
| `admin` | `admin123` | System Administrator |
| `alice` | `alice123` | Security Analyst |
| `bob` | `bob123` | Software Engineer |
| `john` | `H3FDWr_WgR7p6LVC` | Distributed Systems Developer |
| `sarah` | `iUXPrZ00FLZCfVzI` | Frontend Developer |
| `david` | `KFwzi5tZyl1RsYu0` | DevOps Engineer |
| `emily` | `IAcRKMR-D-FKtyyJ` | Data Scientist |
| `alex` | `BhGAFzQZOXKF39Ch` | CS Student |

### Database Reset
To restore all demonstration data to its pristine initial state, click **"Reset Laboratory State"** on `/lab/guide` or run:
```bash
python init_db.py reset
```
or via Flask CLI:
```bash
flask --app run:app reset-db
```

---

## Running the Test Suite

Run pytest to verify vulnerabilities and defenses across both security modes:

```bash
pytest
```
