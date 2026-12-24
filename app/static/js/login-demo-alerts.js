(() => {
    const region = document.querySelector("[data-demo-alerts]");
    let runId;
    let shown = 0;
    let current = [];
    let currentLock;
    function clear(keepLock = false) {
        for (const alert of current) {
            if (!keepLock || alert !== currentLock) alert.remove();
        }
        if (!keepLock) currentLock = undefined;
        current = currentLock ? [currentLock] : [];
        region.hidden = !region.children.length;
    }

    function show(notification) {
        const template = document.createElement("template");
        template.innerHTML = notification.lock_html;
        const lock = template.content.firstElementChild;
        const counter = lock?.querySelector("[data-login-lock]");
        const existing = currentLock?.querySelector("[data-login-lock]");
        const sameLock = counter && existing
            && Number(counter.dataset.unlockAt) === Number(existing.dataset.unlockAt);
        clear(sameLock);
        if (notification.message) {
            const alert = document.createElement("div");
            alert.className = "alert alert-danger";
            const message = document.createElement("span");
            message.textContent = notification.message;
            alert.append(message);
            region.append(alert);
            current.push(alert);
        }
        if (counter && !sameLock) {
            region.append(lock);
            current.push(lock);
            currentLock = lock;
            counter.dispatchEvent(new Event("demo-lock-shown", { bubbles: true }));
        }
        region.hidden = !region.children.length;
    }

    async function refresh() {
        try {
            const response = await fetch(region.dataset.demoAlerts, { cache: "no-store" });
            if (!response.ok) return;
            const { run_id: id, alerts } = await response.json();
            if (!id || id === region.dataset.previousRun) {
                if (runId) clear();
                runId = undefined;
                shown = 0;
                return;
            }
            if (id !== runId) {
                clear();
                runId = id;
                shown = 0;
            }
            if (shown < alerts.length) show(alerts[shown++]);
        } catch {
            // The regular login form remains available if the poll fails.
        } finally {
            window.setTimeout(refresh, 400);
        }
    }

    refresh();
})();
