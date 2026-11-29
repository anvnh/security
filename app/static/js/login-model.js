const runLoginModel = document.querySelector("#run-login-model");
const loginModelResult = document.querySelector("#login-model-result");

runLoginModel.addEventListener("click", () => {
    const secure = runLoginModel.dataset.secure === "true";
    const limit = Number(runLoginModel.dataset.limit);
    const windowSeconds = Number(runLoginModel.dataset.window);
    const lockSeconds = Number(runLoginModel.dataset.lockSeconds);
    const submitted = 6;
    const elapsed = submitted - 1;
    const blocked = secure && submitted > limit && (limit - 1) < windowSeconds;
    const checked = blocked ? limit : submitted;
    const outcome = blocked
        ? `Sixth submission blocked. Retry in ${lockSeconds - (elapsed - (limit - 1))} seconds.`
        : "Final submission accepted.";
    loginModelResult.textContent = `${submitted} submitted, ${checked} checked, `
        + `${elapsed} virtual seconds elapsed. ${outcome}`;
});
