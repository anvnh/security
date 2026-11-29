# Bblog Brute Force Laboratory

## Project overview and architecture

Bblog is a local web security lab built with Python, Flask, Jinja2, vanilla JavaScript, SQLite, and Argon2id. The blog supports registration, sign-in, posts, search, profiles, and comments. The presenter application provides a Lab Guide and an Attacker Panel for the project's SQL injection, stored and reflected XSS, and password-guessing demonstrations. This guide covers the fixed authentication checks and their defensive controls.

- `run.py` starts two threaded Flask applications in one process. The blog listens on port `5000` and the presenter app on port `5001`. Both bind to `127.0.0.1` and share the live SQLite file, `instance/app.db`.
- The Lab Guide changes the global Security Mode in SQLite. A fresh seed uses Secure Mode. The live blog reads the current mode, and each isolated run copies the selected mode at Start.
- Brute Force Laboratory accepts a fixed scenario selection. The server creates a separate blog app with a disposable SQLite database and the fixture account `login-check-fixture`. It uses Flask Test Client to call the same `POST /login` route and checks the resulting test session. Each check gets a fresh test client while the fixture database persists across the checks in that run.
- The Attacker Panel streams those results as newline-delimited JSON. The monitor on the actual blog login page polls an in-process snapshot. Neither view needs the fixture password as an input. The run does not sign in a browser, send login requests over the network, or change live account locks.

## Setup

Use Python 3.13 or newer, a terminal, and a browser. Start in the directory containing `run.py` and `requirements.txt`. The commands below invoke the virtual environment directly, so activation is optional. Use a clean local checkout for a fresh demo. The explicit `init` command recreates and reseeds the database, so omit it if you need to keep existing data. Startup initializes a missing database automatically.

### Linux

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python init_db.py init
.venv/bin/python run.py
```

### Windows PowerShell

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe init_db.py init
.\.venv\Scripts\python.exe run.py
```

## Local URLs and accounts

| URL | Purpose |
| --- | --- |
| [Blog home](http://127.0.0.1:5000/) | Browse the seeded blog. |
| [Sign in](http://127.0.0.1:5000/login) | Sign in manually and observe the Live Authentication Monitor during a lab run. |
| [Register](http://127.0.0.1:5000/register) | Create a local account. |
| [Profile](http://127.0.0.1:5000/profile) | View the signed-in user's profile. Signed-out visitors are redirected to sign-in. |
| [Lab Guide](http://127.0.0.1:5001/lab/guide) | Change Security Mode or reset the full lab. |
| [Attacker Panel](http://127.0.0.1:5001/lab/attacker) | Open the panel, which defaults to its XSS Laboratory tab. |
| [Brute Force Laboratory](http://127.0.0.1:5001/lab/attacker?tab=brute-force) | Run the fixed authentication checks and view the log and comparison. |

The default ports can be changed through `BLOG_PORT` and `LAB_PORT`. Adjust the URLs accordingly.

| Seeded browser account | Demo password |
| --- | --- |
| `admin` | `admin123` |
| `alice` | `alice123` |
| `bob` | `bob123` |

These are the three primary demo accounts listed in [app/seed.sql](app/seed.sql). The seed also defines `john`, `sarah`, `david`, `emily`, and `alex`. The isolated fixture is created by [app/login_checks.py](app/login_checks.py) in its temporary database. Use `alice` for an optional manual sign-in on the blog. A successful manual sign-in creates a real browser session and returns a redirect, normally to the home page.

## Run the demonstration

1. Open the **Lab Guide**, **Brute Force Laboratory**, and **Sign in** in separate tabs. Keep the sign-in page open before starting a run. Use a separate browser window if you want to watch the monitor and panel side by side.
2. Use the guide's **Secure Mode (ON/OFF)** button to select the mode. Toggle before pressing **Start**. The panel's run display updates to the mode captured by the backend.
3. Select a fixed scenario and press **Start**. Use **Login Check Log** for the complete sequence. The login monitor shows the latest check and the most recent blocked check.

### Vulnerable Mode

1. Set the guide to **Secure Mode (OFF)**.
2. Select **Mode comparison (Vulnerable or Secure)** and press **Start**.
3. Verify the sequence starts with `302` for the known-valid control, continues with five `401` responses for the known-invalid control, and ends with `302` for the known-valid control. The panel reports seven attempts, five failures, zero blocked requests, and no `Retry-After`.

### Secure Mode

1. Set the guide to **Secure Mode (ON)**. Keep the Vulnerable Mode result by leaving **Reset** untouched.
2. Select **Mode comparison (Vulnerable or Secure)** and press **Start** again. This time the final control returns `429 Rate Limited` with `Retry-After: 60`. The two completed comparison runs appear side by side.
3. Select **Temporary lockout and expiry (Secure)** and run it. The fifth failed check starts the lock. The immediate valid control gets `429` with 60 seconds remaining. At test-clock +59 seconds, it still gets `429` with one second remaining. At +60 seconds, it gets `302`.
4. Select **Extended account lockout and expiry (Secure)** and run it. The scenario first encounters the temporary lock. At +60 seconds it resumes checks, and the tenth consecutive failure starts the 24-hour lock. The immediate valid control gets `429 Account Locked` with 86,400 seconds remaining. One second before the extended deadline it still gets `429`. At that deadline, the control gets `302`. The deadline occurs at +86,460 seconds on the test clock because the extended scenario first advances through the temporary lock.

The isolated clock advances only at predefined steps. The presenter never waits 24 hours. Both expiry scenarios require Secure Mode.

### Expected results

| Fixed scenario | Requests | Failed checks | Blocked requests | Final response |
| --- | ---: | ---: | ---: | --- |
| Mode comparison, Vulnerable | 7 | 5 | 0 | `302`. The known-valid credential is accepted. |
| Mode comparison, Secure | 7 | 5 | 1 | `429 Rate Limited`. The temporary lock has 60 seconds remaining. |
| Temporary expiry, Secure | 9 | 5 | 2 | `302` at the 60-second boundary. |
| Extended expiry, Secure | 15 | 10 | 3 | `302` at the 24-hour boundary measured from the extended lock trigger. |

The comparison table records the latest completed **Mode comparison** result for each mode. Expiry runs appear in the log and monitor without replacing those two rows.

## Security policy comparison

| Behavior | Vulnerable Mode | Secure Mode |
| --- | --- | --- |
| Password verification | Argon2id for an available account record. | Argon2id for an available account record when the request is allowed to proceed. |
| Rate limiting | The authentication path applies no lockout policy. The lab still counts `401` outcomes in its own run totals. | The backend stores rolling failure observations and lock state in SQLite by username. |
| Temporary lock | Disabled. | Five failures within a rolling 60-second window start a full 60-second lock at the fifth failure. |
| Extended account lock | Disabled. | Ten consecutive failures on an existing account start a 24-hour lock. The streak survives temporary locks and takes precedence over a new temporary lock. Unknown usernames can receive a temporary lock only. |
| Request during a lock | The authentication path does not enforce the stored lock. | Returns `429` before checking the password. Blocked requests neither increase the failure count nor extend the deadline. |
| Clearing Secure Mode state | The Vulnerable Mode path does not update the lockout counters. | A successful Secure Mode login clears the account's lock and failures. The extended lock's expiry clears its streak. An operator can also clear the account's state. |

## Read the results

| Metric | Meaning |
| --- | --- |
| Security Mode | The global policy copied into the fixture database at the start of the run. |
| Attempts | The number of submitted `POST /login` requests in the run, including successes and blocked requests. |
| Failed Attempts | The cumulative number of `401` responses in the run. It can include failures that have already aged out of the SQLite rolling window. |
| Stored failures | The number of fixture rows in `login_failures` after the current request. Secure Mode prunes old rolling observations and clears them on successful sign-in. The extended streak is stored separately in `login_locks`, so this value can differ from both the run total and the streak. |
| Blocked Requests | The cumulative number of `429` responses in the run. These requests did not reach password verification. |
| Failure Threshold | The policy shown by the backend. Secure Mode reports five failures within 60 seconds or ten consecutive failures for the extended lock. Vulnerable Mode reports **Disabled**. |
| Authentication Status | The backend-derived outcome. **Authenticated** indicates an accepted redirect, and the log also reports when a test session was created. **Invalid credentials** maps to `401`. **Rate Limited** and **Account Locked** identify temporary and extended `429` responses, respectively. |
| Lockout Type and duration | Temporary locks last 60 seconds. Extended locks last 24 hours. The server can report the newly created lock on the triggering `401` response. |
| Lock Time Remaining | Seconds remaining at the request's test-clock step. The test runner reads the backend's `X-Login-Lock-Remaining` header. An unlocked response is reported as zero seconds. |
| Retry-After | The server's `429` response header, in whole seconds rounded up. The triggering `401` has lock metadata and no `Retry-After` header. |
| Processing Time and test clock | The log measures each Flask Test Client request using `perf_counter()` and the panel totals those durations in milliseconds. The test-clock offset advances independently and represents simulated policy time. |

| HTTP status | Where to expect it |
| --- | --- |
| `302 Found` | A successful `POST /login`, normally redirecting to the blog home page. |
| `401 Unauthorized` | Invalid credentials, including the failed submission that first starts a lock. |
| `429 Too Many Requests` | A login submission blocked by an active temporary or extended lock. |
| `400 Bad Request` | An invalid or incomplete login submission, or rejected lab request input. |
| `403 Forbidden` | A request from outside loopback to a loopback-only lab route or monitor. |
| `409 Conflict` | An expiry scenario was requested while Vulnerable Mode was active. This is a lab endpoint response rather than a login result. |

## Live Authentication Monitor and real sign-in

The monitor is embedded in the localhost sign-in page and hidden until a new lab run is observed. It polls `/login/monitor` about every 400 milliseconds. An already open page keeps the result after completion or **Stop**. A newly opened page suppresses a run that had already ended. **Reset** removes the test snapshot and hides the monitor. Fast runs can move between polls, so use the panel log for every request. For an expiry scenario the monitor retains the latest blocked observation beside the final authentication result.

The monitor displays **Isolated Lab Check** only. A normal browser submission still uses the regular sign-in form, alerts, and redirects. If a live account is locked, the sign-in response shows the lock type and a countdown for the actual browser request. The monitor's `302` and **Test session created** refer to the fixture in Flask Test Client, while the seeded browser accounts use the live database and normal session cookie.

## Reset, recovery, and troubleshooting

- **Stop** cancels the remaining isolated checks and keeps the collected results. A request already in progress can finish in the disposable database.
- **Reset** in Brute Force Laboratory clears the active or latest run, its last blocked observation, and the scenario comparison results. It does not clear live account locks or change the Security Mode.
- **Reset Lab State** in the Lab Guide recreates the live schema and seed data, clears the lab results, and restores Secure Mode. This removes changes to demo accounts, posts, and comments. The command-line equivalents for restoring the database are `python init_db.py reset` and `python -m flask --app run:app reset-db`. Use the virtual environment interpreter. Restart the running process after a CLI reset if you also want to discard its in-memory observations.
- To recover one live account, first verify the owner's identity through a trusted channel. In an authorized local shell, run `python -m flask --app run:app unlock-account alice`. Replace `alice` with the account being recovered. The command clears that account's lock and failures without signing anyone in.
- If only one app responds or the monitor stays hidden, check both port bindings, use `127.0.0.1`, and start both apps together with `python run.py`. Separate processes cannot share the in-memory monitor. Open the login page before pressing **Start**.
- If a scenario fails with `409`, switch to Secure Mode in the guide and launch a new expiry run. If a comparison row is empty, finish **Mode comparison** in that mode. **Stop** and the two expiry scenarios do not populate comparison rows.
- If manual sign-in fails, check the seeded credentials and any live lock on that username. Resetting the panel cannot unlock the browser account. A jump in the test clock has no effect on the live clock.

For a short presentation, lead with the two comparison rows, then run the extended expiry scenario. Point to the triggering `401`, the later `429`, and the final `302`. Explain that `Retry-After` is the backend's value at the moment of the request, and that real processing milliseconds are separate from the accelerated policy clock. Return the guide to Secure Mode when finished.

## Source and automated tests

| File | Relevance |
| --- | --- |
| [run.py](run.py), [app/__init__.py](app/__init__.py), [app/config.py](app/config.py) | Startup, app roles, ports, and configuration. |
| [app/routes/lab.py](app/routes/lab.py), [app/login_checks.py](app/login_checks.py), [app/login_demo_events.py](app/login_demo_events.py) | Fixed scenarios, temporary database, NDJSON results, cancellation, monitor snapshots, and comparison storage. |
| [app/routes/auth.py](app/routes/auth.py), [app/authentication.py](app/authentication.py), [app/security.py](app/security.py) | Login responses, monitor endpoint, mode state, Argon2id, and session creation. |
| [app/login_limits.py](app/login_limits.py), [app/schema.sql](app/schema.sql), [app/db.py](app/db.py), [app/seed.sql](app/seed.sql) | Failure windows, lock storage, recovery, database reset, and seeded users. |
| [app/templates/lab/brute_force.html](app/templates/lab/brute_force.html), [app/static/js/brute-force.js](app/static/js/brute-force.js) | The Attacker Panel's Brute Force Laboratory UI, stream consumer, and comparison. |
| [app/templates/auth/login.html](app/templates/auth/login.html), [app/static/js/login-monitor.js](app/static/js/login-monitor.js), [app/static/js/login-lock.js](app/static/js/login-lock.js) | The sign-in page, isolated-run monitor, and live lock countdown. |
| [tests/test_login_limits.py](tests/test_login_limits.py) | Verifies fixed runs, exact expiry boundaries, blocked-request accounting, loopback restrictions, isolation, monitor lifecycle, and operator recovery. |
| [tests/conftest.py](tests/conftest.py), [tests/test_security_mode.py](tests/test_security_mode.py), [tests/test_app_flows.py](tests/test_app_flows.py), [tests/test_sqli.py](tests/test_sqli.py), [tests/test_xss.py](tests/test_xss.py) | Disposable test databases and regression coverage for modes, app behavior, SQL injection, and XSS. |

From an activated virtual environment, run the focused checks or the full suite.

```sh
python -m pytest -q tests/test_login_limits.py
python -m pytest -q -p no:cacheprovider
```

The full suite was run on Windows with Python 3.14.0 using `python -m pytest -q -p no:cacheprovider`. **43 tests passed in 11.58 seconds.** This verifies the test-client behavior. Browser rendering and Linux setup were not independently exercised for this document.

## Limitations

- The suite uses a known fixture and a fixed set of checks. Its results measure authentication behavior, not password-guessing success rates, browser automation, or network performance.
- The panel and monitor share the latest run and comparison rows in memory. They do not provide a durable audit history. A process restart clears them.
- The account lockout policy is scoped to a username. It can still deny service to a known account, and the extended-lock response can reveal account existence. This is a localhost teaching environment using synthetic data.
- The login lockout tables and Brute Force Laboratory events do not record submitted passwords. The XSS Laboratory is a separate demonstration with its own synthetic credential-capture flow.
