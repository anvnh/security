"""Run allowlisted browser regressions for the local presenter panel."""

import json
import os
import socket
import subprocess
import sys
from queue import Queue
from threading import Event, Lock, Thread
from uuid import uuid4

from app.config import BASE_DIR, DEMO_BLOG_PORT

TESTS = {
    ("standard", "vulnerable"): "test_demo_browser_vulnerable_profile",
    ("standard", "secure"): "test_demo_browser_temporary_lockout_stays_locked",
    ("extended", "secure"): "test_demo_browser_extended_lockout_stays_locked",
}

_lock = Lock()
_operations = Lock()
_active = None
_completed = {}


class DemoPortBusy(OSError):
    """The fixed browser demonstration port already has a listener."""


def require_demo_blog_port():
    try:
        connection = socket.create_connection(("127.0.0.1", DEMO_BLOG_PORT), timeout=0.25)
    except OSError:
        return
    with connection:
        raise DemoPortBusy(
            f"Port {DEMO_BLOG_PORT} is already in use. Stop the running Bblog "
            "server and start the presenter with python run.py --browser-demo."
        )


class BrowserRun:
    def __init__(self, scenario, mode):
        self.id = uuid4().hex
        self.scenario = scenario
        self.mode = mode
        self.state = "Running"
        self.stopped = Event()
        self.finished = Event()
        self.output = Queue()
        self.stdin_lock = Lock()
        env = os.environ.copy()
        for name in ("PYTEST_ADDOPTS", "PYTEST_PLUGINS", "BBLOG_BROWSER_FAST"):
            env.pop(name, None)
        env.update(BBLOG_BROWSER_DEMO="1", PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8")
        test = TESTS[scenario, mode]
        self.process = subprocess.Popen(
            [sys.executable, "-m", "pytest", f"tests/test_login_browser.py::{test}",
             "-v", "-s", "--color=no"],
            cwd=BASE_DIR,
            shell=False,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )

    def emit(self, kind, **data):
        self.output.put(json.dumps({"type": kind, "run_id": self.id, **data}) + "\n")

    def emit_status(self, verdict=None):
        self.emit("status", state=self.state, mode=self.mode, verdict=verdict)

    def request_stop(self):
        with _lock:
            if self.finished.is_set():
                return
            self.stopped.set()
            if self.state != "Cleaning Up":
                self.state = "Cleaning Up"
                self.emit_status()
        with self.stdin_lock:
            if not self.process.stdin.closed:
                self.process.stdin.close()
        if not self.finished.wait(8):
            if self.process.poll() is None:
                self.process.kill()
            if not self.finished.wait(8):
                raise TimeoutError("The browser demonstration is still cleaning up.")

    def collect_output(self):
        """Own the subprocess streams independently of HTTP subscribers."""
        global _active
        check = None
        verdict = None
        expected = "Attack Successful" if self.mode == "vulnerable" else "Attack Blocked"
        exit_code = None
        try:
            for line in self.process.stdout:
                line = line.rstrip()
                if line.startswith("BBLOG_CHECK "):
                    check = json.loads(line.removeprefix("BBLOG_CHECK "))
                    self.emit("check", check=check)
                elif line.startswith("BBLOG_VERDICT "):
                    candidate = json.loads(line.removeprefix("BBLOG_VERDICT "))
                    with _lock:
                        if candidate == expected and self.state == "Running":
                            verdict = candidate
                            self.state = "Completed/Viewing"
                            if check and self.scenario == "standard":
                                _completed[self.mode] = check
                            self.emit_status(verdict)
                else:
                    self.emit("line", text=line)
            exit_code = self.process.wait()
        except (OSError, ValueError):
            self.emit("line", text="The pytest output stream ended unexpectedly.")
        finally:
            with _lock:
                if self.state != "Cleaning Up":
                    self.state = "Cleaning Up"
                    self.emit_status()
            if self.process.poll() is None:
                self.process.kill()
                self.process.wait()
            with self.stdin_lock:
                self.process.stdin.close()
            self.process.stdout.close()
            with _lock:
                if self.stopped.is_set():
                    self.state = "Stopped"
                elif exit_code == 0 and verdict == expected:
                    self.state = "Ready"
                else:
                    self.state = "Failed"
                if _active is self:
                    _active = None
                self.emit_status(verdict)
                self.output.put(None)
                self.finished.set()

    def events(self):
        while (event := self.output.get()) is not None:
            yield event


def start_run(scenario, mode):
    global _active
    with _operations:
        with _lock:
            previous = _active
            phase = previous.state if previous else "Ready"
            if phase == "Running":
                return None
        if phase == "Cleaning Up":
            if not previous.finished.wait(8):
                raise TimeoutError("The browser demonstration is still cleaning up.")
        elif previous:
            previous.request_stop()
        require_demo_blog_port()
        run = BrowserRun(scenario, mode)
        with _lock:
            _active = run
            run.emit_status()
        Thread(target=run.collect_output, daemon=True).start()
        return run


def control_run(reset=False, run_id=None):
    with _operations:
        with _lock:
            active = _active
            if run_id and active and active.id != run_id:
                return False
        if active:
            active.request_stop()
        if reset:
            with _lock:
                _completed.clear()
        return True


def browser_comparison():
    with _lock:
        return dict(_completed)



def browser_state():
    with _lock:
        return _active.state if _active else "Ready"
