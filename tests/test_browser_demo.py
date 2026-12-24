"""Regression coverage for presenter-owned subprocess lifecycles."""

import json
from queue import Queue
from threading import Event, Thread

import pytest

from app import browser_demo


class OutputPipe:
    def __init__(self):
        self.lines = Queue()
        self.closed = False

    def __iter__(self):
        while (line := self.lines.get(timeout=5)) is not None:
            yield line

    def close(self):
        self.closed = True


class InputPipe:
    def __init__(self, process):
        self.process = process
        self.closed = False

    def close(self):
        if not self.closed:
            self.closed = True
            self.process.stop_requested.set()
            if not self.process.defer_stop:
                self.process.exit(0)


class MockProcess:
    def __init__(self):
        self.stdout = OutputPipe()
        self.stdin = InputPipe(self)
        self.stop_requested = Event()
        self.exited = Event()
        self.returncode = None
        self.defer_stop = False

    def send(self, prefix, value):
        self.stdout.lines.put(f"{prefix} {json.dumps(value)}")

    def exit(self, returncode):
        if not self.exited.is_set():
            self.returncode = returncode
            self.exited.set()
            self.stdout.lines.put(None)

    def poll(self):
        return self.returncode

    def wait(self):
        assert self.exited.wait(5)
        return self.returncode

    def kill(self):
        self.exit(1)


@pytest.fixture
def processes(monkeypatch):
    created = []
    monkeypatch.setattr(browser_demo, "_active", None)
    monkeypatch.setattr(browser_demo, "_completed", {})

    def free_port():
        assert all(
            process.exited.is_set() and process.stdout.closed for process in created
        )

    def popen(*args, **kwargs):
        process = MockProcess()
        created.append(process)
        return process

    monkeypatch.setattr(browser_demo, "require_demo_blog_port", free_port)
    monkeypatch.setattr(browser_demo.subprocess, "Popen", popen)
    yield created
    for process in created:
        process.exit(0)
    browser_demo.control_run(reset=True)


def next_event(run):
    return json.loads(run.output.get(timeout=5))


def verify_run(run, process):
    assert next_event(run)["state"] == "Running"
    process.send("BBLOG_CHECK", {"attempts": 6})
    process.send("BBLOG_VERDICT", "Attack Successful")
    assert next_event(run)["type"] == "check"
    event = next_event(run)
    assert event["state"] == "Completed/Viewing"
    assert event["verdict"] == "Attack Successful"


def test_start_replaces_viewing_session_after_cleanup(processes):
    first = browser_demo.start_run("standard", "vulnerable")
    assert browser_demo.start_run("standard", "secure") is None
    old_process = processes[0]
    verify_run(first, old_process)
    old_process.defer_stop = True
    replacement = []
    worker = Thread(
        target=lambda: replacement.append(browser_demo.start_run("standard", "secure"))
    )
    worker.start()
    assert old_process.stop_requested.wait(5)
    assert next_event(first)["state"] == "Cleaning Up"
    assert browser_demo.browser_state() == "Cleaning Up"
    assert len(processes) == 1
    old_process.exit(0)
    worker.join(5)

    second = replacement[0]
    assert first.finished.is_set()
    assert old_process.stdin.closed and old_process.stdout.closed
    assert next_event(first)["state"] == "Stopped"
    assert second is not first
    assert next_event(second)["state"] == "Running"
    assert browser_demo.browser_comparison() == {"vulnerable": {"attempts": 6}}
    assert browser_demo.control_run(run_id=first.id) is False
    assert processes[1].poll() is None


def test_stop_releases_active_session_and_reset_clears_comparison(processes):
    run = browser_demo.start_run("standard", "vulnerable")
    process = processes[0]
    verify_run(run, process)
    assert browser_demo.control_run(run_id=run.id)
    assert run.finished.is_set() and browser_demo._active is None
    assert process.stdin.closed and process.stdout.closed
    assert next_event(run)["state"] == "Cleaning Up"
    assert next_event(run)["state"] == "Stopped"
    assert browser_demo.browser_comparison() == {"vulnerable": {"attempts": 6}}

    next_run = browser_demo.start_run("standard", "secure")
    assert browser_demo.control_run(reset=True, run_id=next_run.id)
    assert next_run.finished.is_set() and browser_demo._active is None
    assert processes[1].stdin.closed and processes[1].stdout.closed
    assert browser_demo.browser_comparison() == {}


@pytest.mark.parametrize(
    ("verdict", "exit_code", "expected"),
    [("Attack Blocked", 0, "Ready"), ("Attack Successful", 0, "Failed"),
     (None, 0, "Failed"), (None, 1, "Failed")],
)
def test_exit_releases_process_without_an_http_subscriber(
    processes, verdict, exit_code, expected
):
    run = browser_demo.start_run("extended", "secure")
    process = processes[0]
    if verdict:
        process.send("BBLOG_VERDICT", verdict)
    process.exit(exit_code)
    assert run.finished.wait(5)

    statuses = [event["state"] for raw in run.events()
                if (event := json.loads(raw))["type"] == "status"]
    assert statuses == (
        ["Running", "Completed/Viewing", "Cleaning Up", "Ready"]
        if expected == "Ready" else ["Running", "Cleaning Up", "Failed"]
    )
    assert browser_demo._active is None
    assert process.stdin.closed and process.stdout.closed
