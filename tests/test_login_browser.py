"""Defensive browser regression tests against a disposable Bblog instance."""

import json
import os
from secrets import token_hex
from threading import Event, Thread
from time import monotonic, time
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import Error, TimeoutError, expect, sync_playwright
from werkzeug.serving import make_server

from app import create_app
from app.browser_demo import require_demo_blog_port
from app.config import DEMO_BLOG_PORT
from app.login_limits import (
    EXTENDED_FAILURE_LIMIT, EXTENDED_LOCK_SECONDS, FAILURE_LIMIT,
    TEMPORARY_LOCK_SECONDS,
)
from app.security import set_security_mode


DEMO_USERNAME = "alice"
VALID_CONTROL = "alice123"
INVALID_CONTROL = "browser-fixture-known-invalid"
PRESENTATION = os.getenv("BBLOG_BROWSER_DEMO") == "1"
FAST = os.getenv("BBLOG_BROWSER_FAST") == "1" and not PRESENTATION
_stop = Event()


def _listen_for_stop():
    os.read(0, 1)
    _stop.set()


def _wait_for_stop(seconds=0):
    if _stop.wait(seconds):
        pytest.exit("Demonstration stopped.", returncode=2)


def _report(response, cumulative, profile_verified=False):
    status = response.status
    elapsed = max(0, response.request.timing["responseStart"])
    cumulative["attempts"] += 1
    cumulative["failures"] += status == 401
    cumulative["blocked"] += status == 429
    cumulative["successes"] += profile_verified
    cumulative["total_ms"] = round(cumulative["total_ms"] + elapsed, 2)
    if PRESENTATION:
        lock = response.headers.get("x-login-lock")
        print("\nBBLOG_CHECK " + json.dumps({
            **cumulative,
            "status": status,
            "lock": lock,
            "retry_after": response.headers.get("retry-after"),
            "lock_remaining": response.headers.get("x-login-lock-remaining"),
            "elapsed_ms": round(elapsed, 2),
            "outcome": (
                "Browser profile verified" if profile_verified
                else "Invalid credentials" if status == 401
                else "Account locked" if lock == "extended"
                else "Rate limited" if status == 429
                else "Unexpected response"
            ),
        }), flush=True)


@pytest.fixture(scope="module")
def browser():
    if PRESENTATION:
        Thread(target=_listen_for_stop, daemon=True).start()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            channel="chromium",
            headless=FAST,
            slow_mo=0 if FAST else 700,
        )
        try:
            yield browser
        finally:
            browser.close()


@pytest.fixture
def local_blog(db_config, request):
    app = create_app(db_config, role="blog")
    clock = SimpleNamespace(now=time() if PRESENTATION else 1000)
    started = monotonic()

    def lock_clock():
        return clock.now + (monotonic() - started if PRESENTATION else 0)

    app.config.update(
        LOGIN_LOCK_CLOCK=lock_clock,
        LOGIN_DEMO_ALERTS_ENABLED=False,
        SECRET_KEY=token_hex(32),
    )
    with app.app_context():
        set_security_mode(request.param)

    require_demo_blog_port()
    with make_server("127.0.0.1", DEMO_BLOG_PORT, app, threaded=True) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", clock
        finally:
            server.shutdown()
            worker.join()


@pytest.fixture
def page(browser):
    context = browser.new_context()
    try:
        page = context.new_page()
        page.set_default_timeout(5000)
        page.set_default_navigation_timeout(5000)
        yield page
    finally:
        context.close()


@pytest.fixture
def counters():
    return dict(attempts=0, failures=0, blocked=0, successes=0, total_ms=0)


def submit_control(page, url, password, counters):
    _wait_for_stop()
    if page.url != f"{url}/login":
        page.goto(f"{url}/login")
    page.get_by_label("Username").fill(DEMO_USERNAME)
    page.get_by_label("Password").fill(password)
    with page.expect_response(
        lambda response: response.url == f"{url}/login"
        and response.request.method == "POST"
    ) as submitted:
        page.get_by_role("button", name="Sign In").click()
    response = submitted.value
    if response.status != 302:
        _report(response, counters)
    if PRESENTATION and response.status == 429:
        _wait_for_stop(2)
    return response


def assert_signed_in(page, url, response, counters):
    expect(page).to_have_url(f"{url}/")
    assert page.goto(f"{url}/profile").status == 200
    expect(page.get_by_role("heading", name=DEMO_USERNAME)).to_be_visible()
    _report(response, counters, profile_verified=True)



def present_outcome(page, verdict):
    if not PRESENTATION:
        return
    print("\nBBLOG_VERDICT " + json.dumps(verdict), flush=True)
    while not _stop.is_set() and not page.is_closed():
        try:
            page.wait_for_event("close", timeout=250)
        except TimeoutError:
            continue
        except Error:
            if not page.is_closed() and page.context.browser.is_connected():
                raise


def verify_vulnerable_login(page, url, counters):
    for _ in range(FAILURE_LIMIT):
        assert submit_control(page, url, INVALID_CONTROL, counters).status == 401
        expect(page.get_by_text("Invalid username or password.")).to_be_visible()
    accepted = submit_control(page, url, VALID_CONTROL, counters)
    assert accepted.status == 302
    assert_signed_in(page, url, accepted, counters)


@pytest.mark.parametrize("local_blog", ["vulnerable"], indirect=True)
def test_demo_browser_vulnerable_profile(page, local_blog, counters):
    url, _ = local_blog
    verify_vulnerable_login(page, url, counters)
    present_outcome(page, "Attack Successful")


@pytest.mark.parametrize("local_blog", ["vulnerable"], indirect=True)
def test_vulnerable_browser_accepts_valid_control_after_failures(page, local_blog, browser, counters):
    url, _ = local_blog
    verify_vulnerable_login(page, url, counters)
    with browser.new_context() as unrelated:
        other_page = unrelated.new_page()
        other_page.goto(f"{url}/profile")
        expect(other_page.get_by_role("button", name="Sign In")).to_be_visible()


def trigger_temporary_lock(page, url, counters):
    for _ in range(FAILURE_LIMIT):
        trigger = submit_control(page, url, INVALID_CONTROL, counters)
        assert trigger.status == 401
    expect(page.get_by_text("Temporary lockout", exact=True)).to_be_visible()
    blocked = submit_control(page, url, VALID_CONTROL, counters)
    assert blocked.status == 429
    assert_same_lock(trigger, blocked, TEMPORARY_LOCK_SECONDS)
    expect(page.get_by_text("Too many failed login attempts.")).to_be_visible()


def trigger_extended_lock(page, url, clock, counters):
    trigger_temporary_lock(page, url, counters)
    clock.now += TEMPORARY_LOCK_SECONDS
    for _ in range(EXTENDED_FAILURE_LIMIT - FAILURE_LIMIT):
        trigger = submit_control(page, url, INVALID_CONTROL, counters)
        assert trigger.status == 401
    expect(page.get_by_text("Extended account lockout", exact=True)).to_be_visible()

    blocked = submit_control(page, url, VALID_CONTROL, counters)
    assert blocked.status == 429
    assert_same_lock(trigger, blocked, EXTENDED_LOCK_SECONDS)


def assert_same_lock(trigger, blocked, duration):
    assert trigger.headers["x-login-lock-remaining"] == str(duration)
    assert blocked.headers["x-login-lock-expires-at"] == trigger.headers[
        "x-login-lock-expires-at"
    ]
    retry_after = int(blocked.headers["retry-after"])
    assert 0 < retry_after <= duration
    if PRESENTATION:
        assert retry_after < duration
    else:
        assert retry_after == duration


def assert_locked_without_session(page, url, label, duration):
    expect(page).to_have_url(f"{url}/login")
    expect(page.get_by_text(label, exact=True)).to_be_visible()
    counter = page.locator("[data-login-lock] [data-seconds]")
    expect(counter).to_have_count(1)
    remaining = int(counter.get_attribute("data-seconds"))
    assert 0 < remaining <= duration
    if PRESENTATION:
        expect(counter).not_to_have_text(str(remaining), timeout=4000)
    # This request shares the page's cookies without navigating away.
    profile = page.request.get(f"{url}/profile", max_redirects=0)
    assert profile.status == 302
    assert urlsplit(profile.headers["location"]).path == "/login"
    expect(page).to_have_url(f"{url}/login")


@pytest.mark.parametrize("local_blog", ["secure"], indirect=True)
def test_demo_browser_temporary_lockout_stays_locked(page, local_blog, counters):
    url, _ = local_blog
    trigger_temporary_lock(page, url, counters)
    assert_locked_without_session(page, url, "Temporary lockout", TEMPORARY_LOCK_SECONDS)
    present_outcome(page, "Attack Blocked")


@pytest.mark.parametrize("local_blog", ["secure"], indirect=True)
def test_demo_browser_extended_lockout_stays_locked(page, local_blog, counters):
    url, clock = local_blog
    trigger_extended_lock(page, url, clock, counters)
    assert_locked_without_session(page, url, "Extended account lockout", EXTENDED_LOCK_SECONDS)
    present_outcome(page, "Attack Blocked")


@pytest.mark.parametrize("local_blog", ["secure"], indirect=True)
def test_browser_temporary_lockout(page, local_blog, counters):
    url, clock = local_blog
    trigger_temporary_lock(page, url, counters)
    clock.now += TEMPORARY_LOCK_SECONDS
    accepted = submit_control(page, url, VALID_CONTROL, counters)
    assert accepted.status == 302
    assert_signed_in(page, url, accepted, counters)


@pytest.mark.parametrize("local_blog", ["secure"], indirect=True)
def test_browser_extended_lockout(page, local_blog, counters):
    url, clock = local_blog
    trigger_extended_lock(page, url, clock, counters)
    clock.now += EXTENDED_LOCK_SECONDS - 1
    assert submit_control(page, url, VALID_CONTROL, counters).headers["retry-after"] == "1"

    clock.now += 1
    accepted = submit_control(page, url, VALID_CONTROL, counters)
    assert accepted.status == 302
    assert_signed_in(page, url, accepted, counters)
