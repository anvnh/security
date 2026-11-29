"""Regression tests for Secure Mode login throttling."""

from app import authentication, login_limits


def submit_login(client, password, username="alice"):
    return client.post(
        "/login", data={"username": username, "password": password}
    )


def test_secure_login_limit_and_expiry(blog_app, blog_client, monkeypatch):
    now = 1000
    monkeypatch.setattr(login_limits, "time", lambda: now)

    for _ in range(5):
        assert submit_login(blog_client, "invalid").status_code == 401

    another_client = blog_app.test_client()
    now += 59
    blocked = submit_login(another_client, "alice123")
    assert blocked.status_code == 429
    assert blocked.headers["Retry-After"] == "1"
    assert b"Too many failed login attempts" in blocked.data
    assert submit_login(another_client, "bob123", "bob").status_code == 302

    now += 1
    assert submit_login(another_client, "alice123").status_code == 302


def test_secure_success_clears_failures(blog_client):
    for _ in range(4):
        assert submit_login(blog_client, "invalid").status_code == 401
    assert submit_login(blog_client, "alice123").status_code == 302

    for _ in range(5):
        assert submit_login(blog_client, "invalid").status_code == 401
    assert submit_login(blog_client, "alice123").status_code == 429


def test_database_reset_clears_login_failures(blog_client, runner):
    for _ in range(5):
        assert submit_login(blog_client, "invalid").status_code == 401
    assert submit_login(blog_client, "alice123").status_code == 429

    assert runner.invoke(args=["reset-db"]).exit_code == 0
    assert submit_login(blog_client, "alice123").status_code == 302


def test_guide_shows_model_for_active_mode(lab_client):
    guide = lab_client.get("/lab/guide")
    assert b'id="run-login-model"' in guide.data
    assert b'data-secure="true"' in guide.data

    assert lab_client.post(
        "/security/toggle", data={"mode": "vulnerable"}
    ).status_code in (200, 302)
    assert b'data-secure="false"' in lab_client.get("/lab/guide").data


def test_attacker_panel_separates_laboratories(lab_client):
    xss = lab_client.get("/lab/attacker")
    assert xss.status_code == 200
    assert b'aria-current="page">XSS Laboratory' in xss.data
    assert b'id="logsTableBody"' in xss.data
    assert b'id="brute-start"' not in xss.data

    url = "/lab/attacker?tab=brute-force"
    brute = lab_client.get(url)
    assert brute.status_code == 200
    assert b'aria-current="page">Brute Force Laboratory' in brute.data
    assert b'data-secure="true"' in brute.data
    assert b'href="http://localhost:5000/login"' in brute.data
    assert b"Blog Sign In" in brute.data
    assert b'data-limit="5"' in brute.data
    assert b'data-window="60"' in brute.data
    for control in (b"start", b"stop", b"reset", b"log"):
        assert b'id="brute-' + control + b'"' in brute.data
    assert b'id="logsTableBody"' not in brute.data
    assert b"/lab/api/captured-credentials" not in brute.data

    assert lab_client.post(
        "/security/toggle", data={"mode": "vulnerable"}
    ).status_code == 302
    assert b'data-secure="false"' in lab_client.get(url).data


def test_brute_force_tab_requires_loopback(lab_client):
    response = lab_client.get(
        "/lab/attacker?tab=brute-force",
        environ_overrides={"REMOTE_ADDR": "192.0.2.10"},
    )
    assert response.status_code == 403



def test_backend_service_and_login_share_failure_window(blog_app, blog_client):
    for _ in range(login_limits.FAILURE_LIMIT - 1):
        assert submit_login(blog_client, "invalid").status_code == 401

    with blog_app.app_context():
        failed = authentication.authenticate("alice", "invalid")
        assert failed.user is None
        assert failed.retry_after == 0

    assert submit_login(blog_client, "alice123").status_code == 429


def test_backend_skips_password_verification_when_limited(
    blog_app, blog_client, monkeypatch
):
    for _ in range(login_limits.FAILURE_LIMIT):
        assert submit_login(blog_client, "invalid").status_code == 401

    def unexpected_verification(*_args):
        raise AssertionError("A blocked login must not verify a password")

    monkeypatch.setattr(authentication, "verify_password", unexpected_verification)
    with blog_app.app_context():
        result = authentication.authenticate("alice", "alice123")

    assert result.user is None
    assert result.retry_after > 0



def test_attacker_checks_use_real_login_and_isolated_database(
    lab_app, lab_client, blog_client
):
    import json

    from app.db import get_db

    url = "/lab/attacker/login-checks"
    headers = {"X-Lab-Check": "1"}
    assert lab_client.post(url).status_code == 400
    assert lab_client.post(url, headers=headers, json={"username": "alice"}).status_code == 400
    assert lab_client.post(
        url, headers=headers, environ_overrides={"REMOTE_ADDR": "192.0.2.10"}
    ).status_code == 403

    for mode, final_status, stored in (("secure", 429, 5), ("vulnerable", 302, 0)):
        lab_client.post("/security/toggle", data={"mode": mode})
        response = lab_client.post(url, headers=headers, buffered=True)
        assert response.status_code == 200
        checks = [json.loads(line) for line in response.data.splitlines()]
        assert [check["status"] for check in checks] == [302] + [401] * 5 + [final_status]
        assert all(check["mode"] == mode and check["elapsed_ms"] > 0 for check in checks)
        assert checks[0]["authenticated"] is True
        assert all(not check["authenticated"] for check in checks[1:-1])
        assert checks[-1]["authenticated"] == (mode == "vulnerable")
        assert checks[-1]["attempts"] == 7
        assert checks[-1]["failures"] == 5
        assert checks[-1]["stored_failures"] == stored
        assert bool(checks[-1]["retry_after"]) == (mode == "secure")

    with lab_app.app_context():
        assert get_db().execute("SELECT COUNT(*) FROM login_failures").fetchone()[0] == 0
        assert get_db().execute(
            "SELECT COUNT(*) FROM users WHERE username = 'login-check-fixture'"
        ).fetchone()[0] == 0
    assert submit_login(blog_client, "alice123").status_code == 302



def test_login_checks_stop_without_changing_browser_session(blog_client, lab_client):
    checks_url = "/lab/attacker/login-checks"
    headers = {"X-Lab-Check": "1"}

    with lab_client.post(checks_url, headers=headers) as run:
        events = iter(run.response)
        assert b'"status": 302' in next(events)
        stopped = lab_client.post(
            checks_url + "/control", headers=headers, data={"action": "stop"}
        )
        assert stopped.status_code == 204
        assert list(events) == []

    login = blog_client.get("/login")
    assert b'id="demo-login-status"' not in login.data
    with blog_client.session_transaction() as session:
        assert "user_id" not in session

    invalid = submit_login(blog_client, "invalid")
    assert invalid.status_code == 401
    assert b"Invalid username or password." in invalid.data

    valid = submit_login(blog_client, "alice123")
    assert valid.status_code == 302
    with blog_client.session_transaction() as session:
        assert session["user_id"]



def test_login_does_not_embed_lab_controls(blog_client):
    login = blog_client.get("/login")
    assert login.status_code == 200
    assert b"Brute Force Laboratory" not in login.data
    assert b"id=\"brute-start\"" not in login.data
    assert b"brute-force.js" not in login.data



def test_monitor_separates_browser_and_test_events(blog_app, blog_client, lab_client):
    import json

    monitor = "/login/monitor"
    checks = "/lab/attacker/login-checks"
    headers = {"X-Lab-Check": "1"}
    login = blog_client.get("/login").data
    assert b'id="login-monitor" hidden' in login
    assert b"Isolated Lab Check" in login
    assert b"Browser Sign-in" not in login
    assert login.count(b'data-field="outcome"') == 1
    assert blog_client.get(monitor).json == {"browser": None, "run": None}
    assert blog_client.get(
        monitor, environ_overrides={"REMOTE_ADDR": "192.0.2.10"}
    ).status_code == 403

    assert submit_login(blog_client, "invalid").status_code == 401
    browser = blog_client.get(monitor).json["browser"]
    assert browser["status"] == 401 and browser["failures"] == 1
    assert browser["elapsed_ms"] > 0 and browser["retry_after"] is None

    with lab_client.post(checks, headers=headers) as response:
        for line in response.response:
            observed = blog_client.get(monitor).json
            assert observed["run"]["check"] == json.loads(line)
            assert observed["browser"] == browser

    completed = blog_client.get(monitor).json["run"]
    assert completed["phase"] == "completed"
    run_id = completed["id"]
    assert f'data-previous-run="{run_id}"'.encode() in blog_client.get("/login").data

    secure = lab_client.get(checks).json["secure"]
    assert secure["status"] == 429 and secure["blocked"] == 1
    assert secure["retry_after"] is not None
    lab_client.post("/security/toggle", data={"mode": "vulnerable"})
    lab_client.post(checks, headers=headers, buffered=True)
    comparison = lab_client.get(checks).json
    assert comparison["secure"] == secure
    assert comparison["vulnerable"]["status"] == 302
    assert comparison["vulnerable"]["blocked"] == 0

    assert submit_login(blog_client, "alice123").status_code == 302
    observed = blog_client.get(monitor).json
    assert observed["browser"]["status"] == 302
    assert observed["browser"]["failures"] == 0
    assert blog_app.test_client().get(monitor).json["browser"] is None

    reset = lab_client.post(
        checks + "/control", headers=headers, data={"action": "reset"}
    )
    assert reset.status_code == 204
    assert lab_client.get(checks).json == {}
    assert blog_client.get(monitor).json["run"] is None



def test_monitor_start_and_stop_preserve_only_current_run(blog_client, lab_client, monkeypatch):
    from app import login_checks

    monitor_url = "/login/monitor"
    checks_url = "/lab/attacker/login-checks"
    headers = {"X-Lab-Check": "1"}
    lab_client.post(checks_url, headers=headers, buffered=True)
    previous = blog_client.get(monitor_url).json["run"]
    original = login_checks.stream_login_checks

    def observe_before_first_check(*args):
        pending = blog_client.get(monitor_url).json["run"]
        assert pending["id"] != previous["id"]
        assert pending["phase"] == "running"
        assert pending["check"] is None
        yield from original(*args)

    monkeypatch.setattr(login_checks, "stream_login_checks", observe_before_first_check)
    with lab_client.post(checks_url, headers=headers) as stream:
        running = blog_client.get(monitor_url).json["run"]
        assert running["phase"] == "running"
        assert running["check"]["attempts"] == 1
        assert lab_client.post(
            checks_url + "/control", headers=headers, data={"action": "stop"}
        ).status_code == 204

    stopped = blog_client.get(monitor_url).json["run"]
    assert stopped == {**running, "phase": "stopped"}



def test_temporary_lock_starts_at_fifth_failure(blog_client, monkeypatch):
    now = 1000
    monkeypatch.setattr(login_limits, "time", lambda: now)

    for offset in (0, 2, 4, 6, 11):
        now = 1000 + offset
        failed = submit_login(blog_client, "invalid")
        assert failed.status_code == 401
    assert failed.headers["X-Login-Lock"] == "temporary"
    assert b'data-seconds="60"' in failed.data

    blocked = submit_login(blog_client, "alice123")
    assert blocked.status_code == 429
    assert blocked.headers["Retry-After"] == "60"
    now += 59
    assert submit_login(blog_client, "invalid").headers["Retry-After"] == "1"
    now += 1
    assert submit_login(blog_client, "alice123").status_code == 302


def test_extended_lock_counts_only_verified_failures_and_expires(
    blog_app, blog_client, monkeypatch
):
    from app.db import get_db

    now = 1000
    monkeypatch.setattr(login_limits, "time", lambda: now)
    for _ in range(5):
        assert submit_login(blog_client, "invalid").status_code == 401
    for _ in range(5):
        assert submit_login(blog_client, "invalid").status_code == 429
    now += 60
    for _ in range(5):
        trigger = submit_login(blog_client, "invalid")
        assert trigger.status_code == 401
    assert trigger.headers["X-Login-Lock"] == "extended"
    assert b"Extended account lockout" in trigger.data

    now += 1
    blocked = submit_login(blog_client, "alice123")
    assert blocked.status_code == 429 and blocked.headers["Retry-After"] == "86399"
    assert blocked.headers["X-Login-Lock"] == "extended"
    assert submit_login(blog_client, "bob123", "bob").status_code == 302
    with blog_app.app_context():
        assert get_db().execute(
            "SELECT consecutive_failures FROM login_locks WHERE username = ?",
            ("alice",),
        ).fetchone()[0] == 10

    now += 86399
    assert submit_login(blog_client, "invalid").status_code == 401
    assert submit_login(blog_client, "alice123").status_code == 302


def test_operator_recovery_and_unknown_account_policy(
    blog_client, runner, monkeypatch
):
    now = 1000
    monkeypatch.setattr(login_limits, "time", lambda: now)
    for cycle in range(2):
        for _ in range(5):
            submit_login(blog_client, "invalid")
            submit_login(blog_client, "invalid", "unknown")
        assert submit_login(blog_client, "invalid", "unknown").headers[
            "X-Login-Lock"
        ] == "temporary"
        if cycle == 0:
            now += 60

    assert submit_login(blog_client, "alice123").headers["X-Login-Lock"] == "extended"
    assert runner.invoke(args=["unlock-account", "unknown"]).exit_code != 0
    assert runner.invoke(args=["unlock-account", "alice"]).exit_code == 0
    assert submit_login(blog_client, "invalid").status_code == 401
    assert submit_login(blog_client, "alice123").status_code == 302



def test_fixed_expiry_scenarios_and_monitor_reset(lab_client, blog_client):
    import json

    base = "/lab/attacker/login-checks"
    monitor = "/login/monitor"
    headers = {"X-Lab-Check": "1"}
    assert lab_client.post(base + "?scenario=custom", headers=headers).status_code == 400

    for scenario, lock_seconds, failures, outcome in (
        ("temporary", 60, 5, "Rate Limited"),
        ("extended", 86400, 10, "Account Locked"),
    ):
        result = lab_client.post(
            base + f"?scenario={scenario}", headers=headers, buffered=True
        )
        assert result.status_code == 200
        checks = [json.loads(line) for line in result.data.splitlines()]
        blocked, before_expiry, expired = checks[-3:]
        trigger = checks[-4]
        assert trigger["status"] == 401
        assert trigger["lock"] == scenario
        assert trigger["lock_remaining"] == lock_seconds
        assert trigger["retry_after"] is None

        assert blocked["status"] == before_expiry["status"] == 429
        assert blocked["outcome"] == before_expiry["outcome"] == outcome
        assert blocked["retry_after"] == str(lock_seconds)
        assert before_expiry["retry_after"] == "1"
        assert before_expiry["lock_remaining"] == 1
        assert blocked["failures"] == before_expiry["failures"] == failures

        assert expired["status"] == 302 and expired["authenticated"] is True
        assert expired["lock"] is None and expired["lock_remaining"] == 0
        assert expired["simulated_elapsed_seconds"] - blocked[
            "simulated_elapsed_seconds"
        ] == lock_seconds
        assert expired["failure_threshold"] == "5 in 60 s / 10 consecutive"

        run = blog_client.get(monitor).json["run"]
        assert run["check"] == expired and run["last_block"] == before_expiry

    assert lab_client.post(
        base + "/control", headers=headers, data={"action": "reset"}
    ).status_code == 204
    assert lab_client.get(base).json == {}
    assert blog_client.get(monitor).json["run"] is None

    lab_client.post("/security/toggle", data={"mode": "vulnerable"})
    assert lab_client.post(base + "?scenario=extended", headers=headers).status_code == 409
    result = lab_client.post(base, headers=headers, buffered=True)
    last = json.loads(result.data.splitlines()[-1])
    assert last["failure_threshold"] == "Disabled"
    assert last["lock_remaining"] == 0 and last["status"] == 302
