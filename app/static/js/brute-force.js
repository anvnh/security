(() => {
    const lab = document.querySelector("#brute-force-lab");
    const get = (name) => document.querySelector(`#brute-${name}`);
    const start = get("start");
    const stop = get("stop");
    const pause = get("pause");
    const resume = get("resume");
    const resetButton = get("reset");
    const log = get("log");
    const result = get("result");
    const scenario = get("scenario");
    const policyFields = get("policy").querySelectorAll("[data-field]");

    function showPolicy(check) {
        for (const field of policyFields) {
            const key = field.dataset.field;
            let value = check?.[key];
            if (key === "lock" && check) value = value ?? "None";
            if ((key === "retry_after" || key === "lock_remaining") && value != null) {
                value += " s";
            }
            field.textContent = value ?? "—";
        }
    }
    let activeRun;
    let controlling = false;
    let displayedState = "Ready";
    const terminalStates = new Set(["Ready", "Stopped", "Failed"]);

    function setState(state) {
        displayedState = state;
        const canStart = terminalStates.has(state) || state === "Completed/Viewing";
        start.disabled = !canStart;
        scenario.disabled = !canStart;
        stop.disabled = state !== "Running" && state !== "Completed/Viewing";
        pause.disabled = resume.disabled = true;
        resetButton.disabled = state === "Cleaning Up";
        result.textContent = state;
    }

    function finish(state) {
        activeRun?.abort();
        activeRun = undefined;
        setState(state);
    }

    function clearDisplay() {
        log.replaceChildren();
        get("verdict").textContent = "\u2014";
        showPolicy(null);
        get("attempts").textContent = "0";
        get("failed").textContent = "0";
        get("successful").textContent = "0";
        get("blocked").textContent = "0";
        get("elapsed").textContent = "0 ms";
    }

    function showMode(value) {
        const secure = value === "secure";
        const mode = get("mode");
        mode.textContent = secure ? "Secure Mode" : "Vulnerable Mode";
        mode.classList.toggle("mode-secure", secure);
        mode.classList.toggle("mode-vuln", !secure);
        get("policy").querySelector('[data-field="failure_threshold"]').textContent = secure
            ? `${lab.dataset.limit} in ${lab.dataset.window} s / ${lab.dataset.extendedLimit} consecutive` : "Disabled";
    }

    function append(text, status) {
        const entry = document.createElement("li");
        entry.textContent = text;
        if (status) entry.dataset.status = status;
        log.append(entry);
    }

    function showCheck(check) {
        const threshold = get("policy").querySelector('[data-field="failure_threshold"]');
        showPolicy({ ...check, failure_threshold: threshold.textContent });
        get("attempts").textContent = check.attempts;
        get("failed").textContent = check.failures;
        get("successful").textContent = check.successes;
        get("blocked").textContent = check.blocked;
        get("elapsed").textContent = `${check.total_ms} ms`;
        append(`Check ${check.attempts} | HTTP ${check.status} | ${check.outcome} | ${check.elapsed_ms} ms`, check.status);
    }

    async function refreshComparison() {
        try {
            const response = await fetch(lab.dataset.checkUrl, { cache: "no-store" });
            if (!response.ok) return;
            const results = await response.json();
            for (const row of get("comparison").querySelectorAll("[data-mode]")) {
                const recorded = results[row.dataset.mode];
                while (row.cells.length > 1) row.deleteCell(-1);
                if (!recorded) {
                    const cell = row.insertCell();
                    cell.colSpan = 6;
                    cell.textContent = "No completed run.";
                    continue;
                }
                const values = [recorded.attempts, recorded.failures, recorded.successes, recorded.blocked,
                    recorded.status, `${recorded.total_ms} ms`];
                for (const value of values) row.insertCell().textContent = value;
            }
        } catch (error) {
            console.warn("Could not load login check comparison", error);
        }
    }

    async function observeCleanup() {
        try {
            const response = await fetch(lab.dataset.stateUrl, { cache: "no-store" });
            if (!response.ok) return;
            const { state } = await response.json();
            if (!activeRun && !controlling) setState(state);
        } catch {
            // The stream still provides lifecycle updates for this tab's run.
        }
        if (!activeRun && !terminalStates.has(displayedState)) {
            window.setTimeout(observeCleanup, 500);
        }
    }

    function showProblem(error) {
        finish(error.state === "Cleaning Up" ? "Cleaning Up" : "Failed");
        append(error.message);
        if (error.state === "Cleaning Up") window.setTimeout(observeCleanup, 500);
    }

    async function responseError(response) {
        const body = await response.json().catch(() => ({}));
        return Object.assign(new Error(body.error || `HTTP ${response.status}`), {
            state: body.state
        });
    }

    refreshComparison();
    observeCleanup();

    start.addEventListener("click", async () => {
        const previous = activeRun;
        const run = new AbortController();
        activeRun = run;
        clearDisplay();
        setState(previous || displayedState === "Completed/Viewing" ? "Cleaning Up" : "Running");
        stop.disabled = true;
        resetButton.disabled = true;
        previous?.abort();
        try {
            const url = new URL(lab.dataset.checkUrl, window.location.href);
            url.searchParams.set("scenario", scenario.value);
            const response = await fetch(url, {
                method: "POST",
                headers: { "X-Lab-Check": "1" },
                signal: run.signal
            });
            if (!response.ok) throw await responseError(response);
            const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
            let pending = "";
            let state;
            while (activeRun === run) {
                const { value, done } = await reader.read();
                if (activeRun !== run) return;
                if (done) break;
                pending += value;
                const lines = pending.split("\n");
                pending = lines.pop();
                for (const line of lines) {
                    const event = JSON.parse(line);
                    if (event.type === "check") showCheck(event.check);
                    if (event.type === "line") append(event.text);
                    if (event.type === "status") {
                        run.id = event.run_id;
                        showMode(event.mode);
                        state = event.state;
                        if (!controlling) setState(state);
                        if (event.verdict) {
                            get("verdict").textContent = event.verdict;
                            if (state === "Completed/Viewing") refreshComparison();
                        }
                    }
                }
            }
            if (activeRun !== run || controlling) return;
            if (!terminalStates.has(state) || pending) {
                throw new Error("Incomplete pytest output");
            }
            finish(state);
            refreshComparison();
        } catch (error) {
            if (activeRun === run && !controlling) showProblem(error);
        }
    });

    async function control(action) {
        const run = activeRun;
        controlling = true;
        setState("Cleaning Up");
        const body = new URLSearchParams({ action });
        if (run?.id) body.set("run_id", run.id);

        try {
            const response = await fetch(lab.dataset.controlUrl, {
                method: "POST",
                headers: { "X-Lab-Check": "1" },
                body
            });
            if (!response.ok) throw await responseError(response);
            if (action === "reset") clearDisplay();
            finish(action === "reset" ? "Ready" : "Stopped");
            refreshComparison();
        } catch (error) {
            showProblem(error);
        } finally {
            controlling = false;
        }
    }

    stop.addEventListener("click", () => control("stop"));
    resetButton.addEventListener("click", () => control("reset"));
})();
