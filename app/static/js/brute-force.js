(() => {
    const lab = document.querySelector("#brute-force-lab");
    const get = (name) => document.querySelector(`#brute-${name}`);
    const start = get("start");
    const stop = get("stop");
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

    function finish(message) {
        activeRun?.abort();
        activeRun = undefined;
        start.disabled = false;
        scenario.disabled = false;
        stop.disabled = true;
        resetButton.disabled = false;
        result.textContent = message;
    }

    function reset() {
        finish("Ready.");
        log.replaceChildren();
        showPolicy(null);
        get("attempts").textContent = "0";
        get("failed").textContent = "0";
        get("blocked").textContent = "0";
        get("elapsed").textContent = "0 ms";
    }

    function showCheck(check) {
        showPolicy(check);
        const secure = check.mode === "secure";
        const mode = get("mode");
        mode.textContent = secure ? "Secure Mode" : "Vulnerable Mode";
        mode.classList.toggle("mode-secure", secure);
        mode.classList.toggle("mode-vuln", !secure);
        get("attempts").textContent = check.attempts;
        get("failed").textContent = check.failures;
        get("blocked").textContent = check.blocked;
        get("elapsed").textContent = `${check.total_ms} ms`;
        const retry = check.retry_after ? ` | Retry-After ${check.retry_after} s` : "";
        const entry = document.createElement("li");
        entry.textContent = `+${check.simulated_elapsed_seconds} s test clock | ${check.label} | HTTP ${check.status} | ${check.outcome}`
            + ` | ${check.elapsed_ms} ms | Stored failures ${check.stored_failures}${retry}`;
        if (check.lock) entry.textContent += ` | ${check.lock} lock: ${check.lock_remaining} s remaining`;
        if (check.authenticated) entry.textContent += " | Test session created";
        log.append(entry);
    }

    async function refreshComparison() {
        try {
            const response = await fetch(lab.dataset.checkUrl);
            if (!response.ok) return;
            const results = await response.json();
            for (const row of get("comparison").querySelectorAll("[data-mode]")) {
                const recorded = results[row.dataset.mode];
                while (row.cells.length > 1) row.deleteCell(-1);
                if (!recorded) {
                    const cell = row.insertCell();
                    cell.colSpan = 5;
                    cell.textContent = "No completed run.";
                    continue;
                }
                const values = [recorded.attempts, recorded.failures, recorded.blocked,
                    recorded.status, `${recorded.total_ms} ms`];
                for (const value of values) row.insertCell().textContent = value;
            }
        } catch (error) {
            console.warn("Could not load login check comparison", error);
        }
    }

    refreshComparison();

    start.addEventListener("click", async () => {
        reset();
        const run = new AbortController();
        activeRun = run;
        start.disabled = true;
        resetButton.disabled = true;
        scenario.disabled = true;
        result.textContent = "Running...";
        try {
            const url = new URL(lab.dataset.checkUrl, window.location.href);
            url.searchParams.set("scenario", scenario.value);
            const response = await fetch(url, {
                method: "POST",
                headers: { "X-Lab-Check": "1" },
                signal: run.signal
            });
            if (response.status === 409) {
                throw new Error("This scenario requires Secure Mode");
            }
            if (!response.ok || !response.body) {
                throw new Error(`HTTP ${response.status}`);
            }

            stop.disabled = false;
            resetButton.disabled = false;
            const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
            let pending = "";
            let lastCheck;
            while (activeRun === run) {
                const { value, done } = await reader.read();
                if (activeRun !== run) return;
                if (done) break;
                pending += value;
                const lines = pending.split("\n");
                pending = lines.pop();
                for (const line of lines) {
                    lastCheck = JSON.parse(line);
                    showCheck(lastCheck);
                }
            }
            if (!lastCheck || pending) throw new Error("Incomplete check results");
            finish(lastCheck.outcome + ".");
            refreshComparison();
        } catch (error) {
            if (activeRun === run) finish(`Check failed: ${error.message}`);
        }
    });

    async function control(action) {
        start.disabled = true;
        stop.disabled = true;
        resetButton.disabled = true;
        const run = activeRun;
        activeRun = undefined;
        try {
            const response = await fetch(lab.dataset.controlUrl, {
                method: "POST",
                headers: { "X-Lab-Check": "1" },
                body: new URLSearchParams({ action })
            });
            if (!response.ok) throw new Error(`HTTP ${response.status}`);
            if (action === "reset") {
                reset();
                refreshComparison();
            } else {
                finish("Stopped.");
            }
        } catch (error) {
            finish(`Control failed: ${error.message}`);
        } finally {
            run?.abort();
            resetButton.disabled = false;
        }
    }

    stop.addEventListener("click", () => control("stop"));
    resetButton.addEventListener("click", () => control("reset"));
})();
