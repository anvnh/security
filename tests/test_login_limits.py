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


def test_guide_links_to_simulator_for_active_mode(lab_client):
    guide = lab_client.get("/lab/guide")
    assert b"Hacker Simulator</a>" in guide.data
    assert b"Secure Mode (ON)" in guide.data

    assert lab_client.post(
        "/security/toggle", data={"mode": "vulnerable"}
    ).status_code in (200, 302)
    assert b"Secure Mode (OFF)" in lab_client.get("/lab/guide").data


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
    assert b"<iframe" not in brute.data
    assert b"Start Attack" in brute.data
    assert b'data-limit="5"' in brute.data
    assert b'data-window="60"' in brute.data
    for control in (b"start", b"pause", b"resume", b"stop", b"reset", b"log"):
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



def test_demo_alerts_preserve_original_form_and_browser_session(blog_client, lab_client):
    import json

    alerts_url = "/login/demo-alerts"
    checks_url = "/lab/attacker/login-checks"
    headers = {"X-Lab-Check": "1"}
    login = blog_client.get("/login")
    assert b"Live Authentication Monitor" not in login.data
    assert b'data-demo-alerts="/login/demo-alerts"' in login.data
    assert blog_client.get(alerts_url).json == {"run_id": None, "alerts": []}
    assert blog_client.get(
        alerts_url, environ_overrides={"REMOTE_ADDR": "192.0.2.10"}
    ).status_code == 403

    with lab_client.post(checks_url, headers=headers) as stream:
        for index, line in enumerate(stream.response):
            event = json.loads(line)
            payload = blog_client.get(alerts_url).json
            assert len(payload["alerts"]) == index + 1
            alert = payload["alerts"][-1]
            assert set(alert) == {"message", "lock_html"}
            expected = {
                401: "Invalid username or password.",
                429: "Too many failed login attempts.",
            }.get(event["status"])
            assert alert["message"] == expected
            if event["lock"]:
                assert "Temporary lockout" in alert["lock_html"]

    assert f'data-previous-run="{payload["run_id"]}"'.encode() in blog_client.get("/login").data
    with blog_client.session_transaction() as session:
        assert "user_id" not in session
    signed_in = submit_login(blog_client, "alice123")
    assert signed_in.status_code == 302 and signed_in.location == "/"
    with blog_client.session_transaction() as session:
        assert session["user_id"]

    assert lab_client.post(
        checks_url + "/control", headers=headers, data={"action": "reset"}
    ).status_code == 204
    assert blog_client.get(alerts_url).json == {"run_id": None, "alerts": []}


def _current_run(blog_client):
    from app.login_demo_events import monitor_run

    return monitor_run(blog_client.application.config["DATABASE"])


def test_monitor_start_and_stop_preserve_only_current_run(blog_client, lab_client, monkeypatch):
    from app import login_checks

    checks_url = "/lab/attacker/login-checks"
    headers = {"X-Lab-Check": "1"}
    lab_client.post(checks_url, headers=headers, buffered=True)
    previous = _current_run(blog_client)
    original = login_checks.stream_login_checks

    def observe_before_first_check(*args):
        pending = _current_run(blog_client)
        assert pending["id"] != previous["id"]
        assert pending["phase"] == "running"
        assert pending["check"] is None
        yield from original(*args)

    monkeypatch.setattr(login_checks, "stream_login_checks", observe_before_first_check)
    with lab_client.post(checks_url, headers=headers) as stream:
        running = _current_run(blog_client)
        assert running["phase"] == "running"
        assert running["check"]["attempts"] == 1
        assert lab_client.post(
            checks_url + "/control", headers=headers, data={"action": "stop"}
        ).status_code == 204

    stopped = _current_run(blog_client)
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
    headers = {"X-Lab-Check": "1"}

    # Reject unsupported scenarios
    assert lab_client.post(
        base + "?scenario=custom",
        headers=headers
    ).status_code == 400

    assert lab_client.post(
        base + "?scenario=temporary",
        headers=headers
    ).status_code == 400

    # Extended account lockout scenario
    scenario = "extended"
    lock_seconds = 86400
    failures = 10
    outcome = "Account Locked"

    result = lab_client.post(
        base + f"?scenario={scenario}",
        headers=headers,
        buffered=True
    )

    assert result.status_code == 200

    checks = [
        json.loads(line)
        for line in result.data.splitlines()
    ]

    blocked, before_expiry, expired = checks[-3:]
    trigger = checks[-4]

    # Verify extended account lockout activation
    assert trigger["status"] == 401
    assert trigger["lock"] == scenario
    assert trigger["lock_remaining"] == lock_seconds
    assert trigger["retry_after"] is None

    # Verify authentication is blocked during lockout
    assert blocked["status"] == before_expiry["status"] == 429
    assert blocked["outcome"] == before_expiry["outcome"] == outcome
    assert blocked["retry_after"] == str(lock_seconds)
    assert before_expiry["retry_after"] == "1"
    assert before_expiry["lock_remaining"] == 1
    assert blocked["failures"] == before_expiry["failures"] == failures

    # Verify authentication after lockout expiration
    assert expired["status"] == 302
    assert expired["authenticated"] is True
    assert expired["homepage_status"] == 200
    assert expired["verdict"] == "Attack Blocked"

    assert expired["attempts"] == (
        expired["failures"]
        + expired["successes"]
        + expired["blocked"]
    )

    assert expired["lock"] is None
    assert expired["lock_remaining"] == 0

    assert (
        expired["simulated_elapsed_seconds"]
        - blocked["simulated_elapsed_seconds"]
    ) == lock_seconds

    assert expired["failure_threshold"] == (
        "5 in 60 s / 10 consecutive"
    )

    # Verify monitor state
    run = _current_run(blog_client)

    assert run["check"] == expired
    assert run["last_block"] == before_expiry

    # Verify monitor reset
    assert lab_client.post(
        base + "/control",
        headers=headers,
        data={"action": "reset"}
    ).status_code == 204

    assert lab_client.get(base).json == {}
    assert _current_run(blog_client) is None

    # Verify vulnerable mode
    lab_client.post(
        "/security/toggle",
        data={"mode": "vulnerable"}
    )

    assert lab_client.post(
        base + "?scenario=extended",
        headers=headers
    ).status_code == 409

    result = lab_client.post(
        base,
        headers=headers,
        buffered=True
    )

    last = json.loads(result.data.splitlines()[-1])

    assert last["failure_threshold"] == "Disabled"
    assert last["lock_remaining"] == 0
    assert last["status"] == 302
    assert last["homepage_status"] == 200
    assert last["verdict"] == "Backend control accepted"
    assert last["successes"] == 2
    assert "profile_url" not in blog_client.get("/login/demo-alerts").json
    assert "profile_html" not in _current_run(blog_client)
    assert blog_client.get("/profile").status_code == 302
    assert blog_client.get("/login/demo-profile/removed").status_code == 404


def test_simulator_pause_resume_and_login_event_history(blog_client, lab_client):
    import json

    url = "/lab/attacker/login-checks"
    headers = {"X-Lab-Check": "1"}
    with lab_client.post(url, headers=headers) as response:
        stream = iter(response.response)
        first = json.loads(next(stream))
        assert lab_client.post(
            url + "/control", headers=headers, data={"action": "pause"}
        ).status_code == 204
        paused = _current_run(blog_client)
        assert paused["phase"] == "paused" and paused["events"] == [first]
        assert lab_client.post(
            url + "/control", headers=headers, data={"action": "resume"}
        ).status_code == 204
        recorded = [first, *(json.loads(line) for line in stream)]

    completed = _current_run(blog_client)
    assert completed["events"] == recorded
    assert completed["phase"] == "completed"
    assert "profile_url" not in blog_client.get("/login/demo-alerts").json
    assert recorded[-1]["verdict"] == "Attack Blocked"
    assert all(
        item["attempts"] == item["successes"] + item["failures"] + item["blocked"]
        for item in recorded
    )



def test_demo_homepage_handles_relative_and_absolute_redirects(blog_app):
    from flask import redirect, request

    from app.login_checks import _homepage_status

    client = blog_app.test_client()
    with blog_app.test_request_context("/login"):
        for location in ("/", "http://localhost/"):
            response = redirect(location)
            response.request = request
            assert _homepage_status(client, response) == 200

        response = redirect("http://example.test/")
        response.request = request
        assert _homepage_status(client, response) is None



def test_browser_runner_routes_reject_nonlocal_and_concurrent_requests(
    lab_client, monkeypatch
):
    import json
    from app import browser_demo

    class FakeRun:
        def events(self):
            yield json.dumps({"type": "status", "state": "Running"}) + "\n"
            yield json.dumps({"type": "status", "state": "Stopped"}) + "\n"

    started = []
    controls = []

    def start_once(scenario, mode):
        started.append((scenario, mode))
        return FakeRun() if len(started) == 1 else None

    monkeypatch.setattr(browser_demo, "start_run", start_once)
    def record_control(reset=False, run_id=None):
        controls.append((reset, run_id))
        return True

    monkeypatch.setattr(browser_demo, "control_run", record_control)
    url = "/lab/attacker/browser-checks"
    headers = {"X-Lab-Check": "1"}
    assert lab_client.post(url).status_code == 400
    assert lab_client.post(url + "?username=alice", headers=headers).status_code == 400
    assert lab_client.post(url, headers=headers, json={"password": "invalid"}).status_code == 400
    assert lab_client.post(
        url, headers=headers, environ_overrides={"REMOTE_ADDR": "192.0.2.10"}
    ).status_code == 403

    with lab_client.post(url, headers=headers) as stream:
        assert next(iter(stream.response)).startswith(b'{"type": "status"')
        assert lab_client.post(url, headers=headers).status_code == 409
        assert lab_client.post(
            url + "/control", headers=headers, data={"action": "stop", "run_id": "current-run"}
        ).status_code == 204

    assert started == [("standard", "secure"), ("standard", "secure")]
    assert controls == [(False, "current-run")]
    assert lab_client.post(
        url + "/control", headers=headers, data={"action": "reset"}
    ).status_code == 204
    assert controls == [(False, "current-run"), (True, None)]



def test_browser_runner_refuses_to_replace_an_active_listener(lab_client, monkeypatch):
    import socket

    from app import browser_demo

    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        monkeypatch.setattr(browser_demo, "DEMO_BLOG_PORT", listener.getsockname()[1])
        response = lab_client.post(
            "/lab/attacker/browser-checks", headers={"X-Lab-Check": "1"}
        )
        assert response.status_code == 409
        assert "already in use" in response.json["error"]
        assert "--browser-demo" in response.json["error"]



def test_blocked_requests_keep_lock_deadline_and_failure_count(
    blog_app, blog_client, monkeypatch
):
    from app.db import get_db

    now = 1000
    monkeypatch.setattr(login_limits, "time", lambda: now)
    for _ in range(5):
        trigger = submit_login(blog_client, "invalid")
        assert trigger.status_code == 401
    deadline = trigger.headers["X-Login-Lock-Expires-At"]
    assert float(deadline) == 1060
    assert b'data-demo-alerts=' not in trigger.data

    for offset in (1, 17, 59):
        now = 1000 + offset
        blocked = submit_login(blog_client, "alice123")
        assert blocked.status_code == 429
        assert blocked.headers["X-Login-Lock-Expires-At"] == deadline
        assert blocked.headers["Retry-After"] == str(60 - offset)
        assert b'data-demo-alerts=' not in blocked.data
        assert blocked.data.count(b"data-login-lock") == 1

    with blog_app.app_context():
        db = get_db()
        row = db.execute(
            "SELECT consecutive_failures, unlock_at FROM login_locks WHERE username = ?",
            ("alice",),
        ).fetchone()
        assert tuple(row) == (5, 1060)
        assert db.execute(
            "SELECT COUNT(*) FROM login_failures WHERE username = ?", ("alice",)
        ).fetchone()[0] == 5

    now = 1060
    assert submit_login(blog_client, "alice123").status_code == 302
