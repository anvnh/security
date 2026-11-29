(() => {
    const monitor = document.querySelector("#login-monitor");
    const phase = monitor.querySelector("[data-phase]");
    const lastBlock = monitor.querySelector("[data-last-block]");
    const conclusion = monitor.querySelector("[data-conclusion]");
    const modeLabels = { secure: "Secure", vulnerable: "Vulnerable" };
    const lockLabels = { temporary: "Temporary", extended: "Extended" };
    const phases = { running: "Running", stopped: "Stopped", completed: "Completed" };

    const fields = monitor.querySelectorAll("[data-field]");

    function render(event) {
        const status = event?.status;
        monitor.dataset.tone = status === 302 ? "success"
            : status === 429 ? "limited" : status >= 400 ? "failure" : "";
        for (const field of fields) {
            const key = field.dataset.field;
            let value = event?.[key];
            if (key === "mode") value = modeLabels[value];
            if (key === "lock" && status != null) value = lockLabels[value] ?? "None";
            if ((key === "retry_after" || key === "lock_remaining") && value != null) value += " s";
            if (key === "elapsed_ms" && value != null) value += " ms";
            const text = String(value ?? "—");
            if (field.textContent !== text) field.textContent = text;
        }
    }

    function hide() {
        monitor.hidden = true;
        render(null);
        phase.textContent = "";
        conclusion.textContent = "";
        lastBlock.textContent = "";
        lastBlock.hidden = true;
    }

    async function refresh() {
        try {
            const response = await fetch(monitor.dataset.url, { cache: "no-store" });
            if (!response.ok) throw new Error("Monitor unavailable");
            const { run } = await response.json();
            if (!run || run.id === monitor.dataset.previousRun) {
                if (!monitor.hidden) hide();
                return;
            }

            render({ ...run.check, mode: run.mode });
            const blocked = run.last_block;
            lastBlock.hidden = !blocked;
            lastBlock.textContent = blocked
                ? `Last block: ${blocked.outcome}, HTTP ${blocked.status}, Retry-After ${blocked.retry_after} s at test clock +${blocked.simulated_elapsed_seconds} s.`
                : "";
            const label = phases[run.phase];
            if (phase.textContent !== label) phase.textContent = label;
            conclusion.textContent = run.mode === "secure"
                ? "Secure Mode uses a 60-second temporary lock and a 24-hour extended lock. HTTP 429 means the password was not checked."
                : "Vulnerable Mode keeps checking passwords after repeated failures.";
            monitor.hidden = false;
        } catch {
            if (!monitor.hidden) phase.textContent = "Waiting for backend updates.";
        } finally {
            window.setTimeout(refresh, 400);
        }
    }

    refresh();
})();
