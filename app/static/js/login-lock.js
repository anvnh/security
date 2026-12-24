(() => {
    const initialized = new WeakSet();

    function rememberDeadline(unlockAt, deadline) {
        const key = "bblog-login-lock";
        try {
            const saved = JSON.parse(sessionStorage.getItem(key));
            if (saved?.unlockAt === unlockAt && Number.isFinite(saved.deadline)) {
                deadline = Math.min(deadline, saved.deadline);
            }
            sessionStorage.setItem(key, JSON.stringify({ unlockAt, deadline }));
        } catch {
            // The response still supplies the persisted server deadline.
        }
        return deadline;
    }

    function start(message, arrival, persist = false) {
        if (initialized.has(message)) return;
        initialized.add(message);
        const counter = message.querySelector("[data-seconds]");
        const { unlockAt, observedAt } = message.dataset;
        const timeOrigin = performance.timeOrigin;
        let deadline = timeOrigin + arrival + (Number(unlockAt) - Number(observedAt)) * 1000;
        if (persist) deadline = rememberDeadline(unlockAt, deadline);

        function update() {
            if (!counter.isConnected) return;
            const remaining = Math.max(0, Math.ceil((deadline - timeOrigin - performance.now()) / 1000));
            counter.textContent = remaining;
            if (remaining) window.setTimeout(update, 250);
            else message.textContent = "You can try signing in again.";
        }

        update();
    }

    const navigation = performance.getEntriesByType("navigation")[0];
    const arrival = navigation?.responseStart ?? performance.now();
    for (const message of document.querySelectorAll("[data-login-lock]")) {
        start(message, arrival, true);
    }
    document.addEventListener("demo-lock-shown", (event) => start(event.target, performance.now()));
})();
