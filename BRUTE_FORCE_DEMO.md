# Bblog Brute-Force Demonstration

This guide explains the current Playwright-based authentication demonstration. It complements the project setup in [README.md](README.md).

The presentation is a localhost teaching environment. It uses synthetic accounts, a disposable SQLite database, and fixed Playwright scenarios. It does not guess real credentials or target external systems.

## Playwright demonstration architecture

Normal startup binds the Bblog user application to `127.0.0.1:5000` and the presenter to `127.0.0.1:5001`.

For the Hacker Simulator, start:

```sh
python run.py --browser-demo
```

The browser-demo startup leaves port 5000 free for the test runner and starts the presenter only on port 5001.

When **Start Attack** is pressed:

1. The lab server reads the current security mode.
2. The panel starts one allowlisted pytest test under `tests/test_login_browser.py`.
3. The test creates a disposable SQLite database containing the seeded users.
4. A temporary Bblog blog server starts on `127.0.0.1:5000`.
5. Playwright opens headed Chromium in a fresh browser context.
6. The test submits the original Bblog login form with fixed control credentials.
7. The panel streams pytest output and structured response measurements as newline-delimited JSON.

The browser process and the presenter remain independent. The disposable test database, browser context, lock state, and isolated login clock do not change the live database used by the ordinary blog process.

The browser runner has no user-supplied target URL, username, or password.

## Hacker Simulator controls

Open:

```text
http://127.0.0.1:5001/lab/attacker?tab=brute-force
```

The Hacker Simulator has:

| Control | Behavior |
| --- | --- |
| Security mode | Copied from the Lab Guide when a run starts |
| Scenario | Brute Force Attack or Extended Account Lockout |
| Start Attack | Starts the allowlisted Chromium scenario |
| Stop | Stops and cleans up the active pytest/browser session |
| Reset | Stops the active session and clears the comparison table |
| Pause | Disabled for the subprocess-based runner |
| Resume | Disabled for the subprocess-based runner |

The panel can show:

- attempts
- failed attempts
- verified sign-ins
- blocked requests
- total browser response time
- authentication status
- account lock kind
- HTTP status
- `Retry-After`
- lock time remaining
- the latest `401`, `429`, or `302` outcomes

The browser window remains open after a verified sign-in or an expected lockout for presentation inspection. **Completed/Viewing** is then displayed until the next run or Stop/Reset action.

## Isolated ports and Alice account

| Port | Component | Lifecycle |
| --- | --- | --- |
| 5000 | Disposable Playwright Bblog instance | Started only while the browser scenario is running |
| 5001 | Lab Guide and Hacker Simulator | Started by `python run.py --browser-demo` |

Each browser scenario uses this seeded account:

| Username | Valid password | Role |
| --- | --- | --- |
| `alice` | `alice123` | Systems engineer |

The known-invalid control is fixed to `browser-fixture-known-invalid`. It is never used as a real-world credential.

The temporary test database also contains the normal seeded users and posts. Its browser context and session cookie are separate from the live presenter database.

## Setup and Chromium

From the project root:

```sh
python -m pip install -r requirements.txt
python -m playwright install --no-shell chromium
python run.py --browser-demo
```

On Linux, add system browser dependencies if Chromium cannot start:

```sh
python -m playwright install --with-deps --no-shell chromium
```

Windows PowerShell uses the same commands with the virtual environment's Python executable if needed:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m playwright install --no-shell chromium
.\.venv\Scripts\python.exe run.py --browser-demo
```

Port 5000 must be free before Start Attack. Ordinary `python run.py` use and other Bblog processes must be stopped first.

## Vulnerable Mode presentation

Prerequisites:

1. Start `python run.py --browser-demo`.
2. Open `http://127.0.0.1:5001/lab/guide`.
3. Set the mode to **Secure Mode (OFF)**.
4. Open `http://127.0.0.1:5001/lab/attacker?tab=brute-force`.

Steps:

1. Select **Brute Force Attack**.
2. Press **Start Attack**.
3. The scenario submits the known-invalid password five times.
4. It then submits the known-valid password `alice123`.
5. Playwright visits `/profile` and verifies the heading and seeded identity for Alice.

Expected result:

- five `401 Unauthorized` responses
- one `302 Found` login redirect
- no `429 Too Many Requests` responses
- one verified sign-in
- the browser remains on `/` with Alice authenticated
- the panel verdict is **Attack Successful**

Vulnerable Mode intentionally does not apply login lockout policy. Argon2id password hashing remains active.

## Secure 60-second lockout presentation

Prerequisites:

1. Start `python run.py --browser-demo`.
2. Open the Lab Guide and set **Secure Mode (ON)**.
3. Open the Hacker Simulator.

Steps:

1. Select **Brute Force Attack**.
2. Press **Start Attack**.
3. Observe five invalid submissions for Alice.
4. The fifth invalid submission creates a temporary lock.
5. The scenario submits Alice's valid password once more.

Expected result:

- five `401` responses
- one `429` response for the valid credential after the fifth failure
- zero verified sign-ins
- `Retry-After: 60` on the triggering temporary lockout request
- no login session or profile access
- the browser remains on `/login`
- the Temporary lockout alert remains visible
- the panel verdict is **Attack Blocked**

In Secure Mode, one 60-second temporary lock starts after five failures in a rolling 60-second window. Requests that arrive during the active lock are blocked before password verification.

## Extended 24-hour lockout presentation

Prerequisites:

1. Start `python run.py --browser-demo`.
2. Set Secure Mode to **ON** in the Lab Guide.
3. Open the Hacker Simulator.

Steps:

1. Select **Extended Account Lockout**.
2. Press **Start Attack**.
3. The scenario creates a temporary lock after five failures.
4. It advances the isolated test clock by 60 seconds.
5. It submits five more failures.
6. The tenth consecutive failure creates a 24-hour extended lock.
7. The scenario submits the valid Alice password once more.

Expected result:

- ten `401` responses across the scenario
- two `429` responses: one during the temporary lock and one during the extended lock
- zero verified sign-ins
- the final valid credential receives `429` with an extended-lock `Retry-After`
- the browser remains on `/login`
- the Extended account lockout alert remains visible
- the panel verdict is **Attack Blocked**

The consecutive-failure streak spans temporary lockouts. The tenth failure on an existing account takes precedence and creates a 24-hour lock. The isolated test clock advances 60 seconds for this presentation and is separate from real wall-clock time.

## HTTP response meanings

| Status | Meaning in this laboratory |
| --- | --- |
| `302 Found` | Successful login; redirects to the requested page or blog home |
| `401 Unauthorized` | Invalid credentials; in Secure Mode this may also trigger or update lock state |
| `429 Too Many Requests` | Credential submission blocked by an active temporary or extended lock |
| `400 Bad Request` | Missing login fields or invalid lab/API request |
| `403 Forbidden` | Loopback-only lab endpoint contacted from outside loopback |
| `409 Conflict` | Simulator cannot run the requested mode/scenario or port 5000 is busy |
| `503 Service Unavailable` | The presenter could not start the local pytest process |

The triggering fifth or tenth failed credential normally receives `401` and creates lock metadata. Later submissions receive `429` and a `Retry-After` header. A blocked request:

- does not run Argon2id verification
- does not increase the rolling or consecutive failure counters
- does not move or extend the existing lock deadline

On a valid login in Secure Mode, the rolling failures and consecutive lock state are cleared.

## Authentication statistics

The panel combines the following counters:

| Metric | Meaning |
| --- | --- |
| Attempts | Submitted `POST /login` requests |
| Failed Attempts | `401` responses in the run |
| Verified Sign-ins | Responses whose `302` redirect was followed and `/profile` confirmed Alice |
| Blocked | `429` responses in the run |
| Response time | Sum of Playwright `response.request.timing["responseStart"]` values, reported in milliseconds |

The 60-second and 24-hour values are policy durations in the authentication implementation. Playwright response time measures actual browser response latency in milliseconds and is not the lockout clock.

The Security Mode Comparison table retains the latest completed standard Brute Force run for each mode. It does not add an extended-lockout row. The extended scenario is a locked presentation rather than a separate mode-comparison run.

## Lockout countdown and simulated time

For a live `401` or `429` response, the login page receives lock metadata through:

- `X-Login-Lock`
- `X-Login-Lock-Remaining`
- `X-Login-Lock-Expires-At`
- `X-Login-Lock-Observed-At`

The browser countdown uses the server's unlock timestamp and page navigation timing. It updates every 250 ms and is clamped to zero. The countdown can persist between matching lock pages using `sessionStorage`.

The Playwright presentation fixture uses an isolated clock:

- presentation runs advance the lock clock for the 24-hour scenario
- the browser countdown still uses the response-provided deadline
- the ordinary live application uses wall-clock time
- backend expiry tests also use a fixture clock

The standard Secure presentation ends before its 60-second lock expires. The extended Secure presentation ends before its 24-hour lock expires.

## Security comparison

| Behavior | Vulnerable Mode | Secure Mode |
| --- | --- | --- |
| Password verification | Argon2id for a matching account row | Argon2id only after lock checks and only for allowed requests |
| Invalid credentials | Recorded in presentation totals only | Recorded as `401` and stored for rolling/consecutive policy |
| Temporary lock | Disabled | Five failures in 60 seconds create a 60-second lock |
| Extended lock | Disabled | Ten consecutive failures create a 24-hour lock |
| Requests during lock | Not blocked | `429` before password verification |
| Valid credential during lock | Still accepted | Blocked if the lock is active |
| Blocked request accounting | No lockout | Does not add failures or extend the deadline |
| Recovery | No lock state | Successful login or operator recovery clears account state |
| Session verification | Alice profile proves a real session | Alice profile access remains denied |

## Browser lifecycle

Start Attack launches a subprocess and opens Chromium. The presenter owns the process, streams the output, and closes the browser context after the scenario.

| Action | Result |
| --- | --- |
| Start Attack | Starts a run after any previous viewing/finished session has cleaned up |
| Stop | Closes the test session and retains comparison results |
| Reset | Closes the test session and clears comparison results |
| Pause/Resume | Disabled |
| Closing Chromium | Allows the test to finish or be detected as stopped |

The `Cleaning Up` state disables Start until port 5000 and process streams are released. A run that remains open as **Completed/Viewing** can be replaced by pressing Start Attack again.

Browser windows and process state are memory-backed. Presenter restart clears active-run and comparison state.

## Reset and session cleanup

Use the following controls to clean a presentation:

- **Stop**: stop the current browser demonstration and keep the latest comparison row.
- **Reset**: stop the current run and clear all comparison rows.
- **Reset Lab State** on the Lab Guide: recreate and reseed the live database, restore Secure Mode, and clear live lab run observations.

The Reset Lab State operation does not by itself close an active Playwright process. Stop or Reset the browser run first when port 5000 is in use.

For one live account, verify the owner's identity through a trusted channel before recovery:

```sh
python -m flask --app run:app unlock-account alice
```

The recovery command clears the account's lock and failure history but does not authenticate or sign in anyone.

## Troubleshooting

### Port 5000 is occupied

Stop ordinary Bblog startup and any earlier browser test:

```sh
python run.py
```

Stop that process with `Ctrl+C`, then start:

```sh
python run.py --browser-demo
```

Do not use the browser demo while another process owns port 5000. The runner detects the listener and returns a conflict response.

### A demonstration session is active

Wait for **Cleaning Up** to finish or press **Stop**. Start Attack is disabled while a run is active or replacing a previous viewing session.

If a browser window is closed, Stop or Start Attack again only after the run has released port 5000.

### Chromium is missing or cannot launch

Install Chromium and retry:

```sh
python -m pip install -r requirements.txt
python -m playwright install --no-shell chromium
```

On Linux:

```sh
python -m playwright install --with-deps --no-shell chromium
```

Verify Playwright directly with:

```sh
python -m pytest -q tests/test_login_browser.py
```

### Authentication errors or unexpected lock state

Use a disposable reset between presentations:

```sh
python init_db.py reset
```

For the live account, verify Alice's credentials are `alice123`. If only one account is locked, use the verified operator recovery command:

```sh
python -m flask --app run:app unlock-account alice
```

If the simulator returns `409` while selecting Extended Account Lockout, switch to Secure Mode on the Lab Guide and start a new run.

If manual sign-in appears locked, reset or recover the live account. Resetting the Hacker Simulator does not reset the live blog database or unlock a live account.

## Presentation scenarios versus regression tests

The Hacker Simulator maps fixed mode/scenario choices directly to three Chromium tests:

| Simulator choice | Playwright test |
| --- | --- |
| Vulnerable Brute Force Attack | `test_demo_browser_vulnerable_profile` |
| Secure Brute Force Attack | `test_demo_browser_temporary_lockout_stays_locked` |
| Secure Extended Account Lockout | `test_demo_browser_extended_lockout_stays_locked` |

These are presentation tests. They keep the Chromium window open and advance the isolated clock where needed.

Backend and expiry coverage remains in:

- `tests/test_login_limits.py`
- `tests/test_login_browser.py::test_browser_temporary_lockout`
- `tests/test_login_browser.py::test_browser_extended_lockout`
- `tests/test_security_mode.py`

Run backend lockout checks without Chromium:

```sh
python -m pytest -q tests/test_login_limits.py
```

Run the complete Chromium login suite, with port 5000 free:

```sh
python -m pytest -q tests/test_login_browser.py
```

Run the full suite:

```sh
python -m pytest
```

The presentation suite and backend suite verify different concerns: the former demonstrates browser and UI behavior; the latter verifies exact counters, lock deadlines, expiry boundaries, recovery, loopback restrictions, and session isolation.

## Recommended presentation sequence

1. Open the Lab Guide and show that Secure Mode is ON by default.
2. Start the Hacker Simulator in Vulnerable Mode.
3. Run Brute Force Attack and identify the valid Alice profile verification.
4. Switch to Secure Mode.
5. Run Brute Force Attack and point out five `401` responses followed by `429`, no profile session, and the 60-second countdown.
6. Run Extended Account Lockout and point out the temporary lock, clock advancement, ten-failure threshold, and 24-hour lock.
7. Show the HTTP status and response-time log for the comparison.
8. Use Stop or Reset between runs, then leave Secure Mode ON and reset the laboratory before ending the session.
