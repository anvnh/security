(() => {
    const message = document.querySelector("[data-login-lock]");
    const counter = message.querySelector("[data-seconds]");
    const deadline = performance.now() + Number(counter.dataset.seconds) * 1000;

    function update() {
        const remaining = Math.max(0, Math.ceil((deadline - performance.now()) / 1000));
        counter.textContent = remaining;
        if (remaining) window.setTimeout(update, 250);
        else message.textContent = "You can try signing in again.";
    }

    update();
})();
