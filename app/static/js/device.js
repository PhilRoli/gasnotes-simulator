// Device-style monitor: day/night theme, status-bar clock, soft keys, NIBD menu.

import { setNibpIntervalMs, getNibpIntervalMs } from "./nibp.js";

const THEME_KEY = "sim-theme";

export function getTheme() {
    return localStorage.getItem(THEME_KEY) === "day" ? "day" : "night";
}

export function setTheme(name) {
    let theme = name === "day" ? "day" : "night";
    localStorage.setItem(THEME_KEY, theme);
    let device = document.getElementById("device");
    if (device) device.dataset.theme = theme;
}

function startElapsedClock() {
    let el = document.getElementById("device-elapsed");
    if (!el) return;
    let started = Date.now();
    let tick = () => {
        // in CPR mode the clock shows the time in CPR mode (cpr.js writes it)
        if (document.getElementById("device")?.dataset.view === "cpr") return;
        let s = Math.floor((Date.now() - started) / 1000);
        el.textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
    };
    tick();
    setInterval(tick, 1000);
}

const INTERVALS_MIN = [1, 2, 3, 5, 10, 15, 30];

function readoutText(readout) {
    if (!readout || readout.hasAttribute("hidden")) return "--";
    let txt = readout.querySelector(".readout-value")?.innerText ?? "--";
    return txt.replace(/^[\s/(]+|[\s)]+$/g, "") || "--";
}

function initNibdMenu() {
    let menu = document.getElementById("nibd-menu");
    if (!menu) return;

    // open / close
    document
        .querySelector('[data-testid="softkey-nibd"]')
        ?.addEventListener("click", () => menu.removeAttribute("hidden"));
    document
        .getElementById("nibd-close")
        ?.addEventListener("click", () => menu.setAttribute("hidden", ""));

    // mirror the (delayed) NIBP readouts into the menu
    let sources = document.querySelectorAll("#nibp [data-sim-delayed-datasource]");
    let targets = ["nibd-sbp", "nibd-dbp", "nibd-map"].map((id) =>
        document.getElementById(id),
    );
    let mirror = () => {
        sources.forEach((src, i) => {
            let v = readoutText(src);
            targets[i].textContent = i == 2 ? `(${v})` : v;
        });
    };
    let observer = new MutationObserver(mirror);
    sources.forEach((src) =>
        observer.observe(src, {
            subtree: true,
            childList: true,
            characterData: true,
            attributes: true,
        }),
    );
    mirror();

    // timer text
    let widget = document.getElementById("nibp-timer-widget");
    let timerEl = document.getElementById("nibd-timer");
    let mirrorTimer = () => {
        let on = widget.getAttribute("data-sim-enabled") != "true";
        timerEl.textContent = on ? widget.textContent : "";
    };
    new MutationObserver(mirrorTimer).observe(widget, {
        subtree: true,
        childList: true,
        characterData: true,
        attributes: true,
    });
    mirrorTimer();

    // last measurement (stars + time)
    document.addEventListener("sim:nibp-measured", () => {
        let now = new Date();
        let hh = String(now.getHours()).padStart(2, "0");
        let mm = String(now.getMinutes()).padStart(2, "0");
        document.getElementById("nibd-last").textContent = `${hh}:${mm}`;
        let stars = "\u2605\u2605\u2605";
        document.getElementById("nibd-stars").textContent = stars;
        document.getElementById("nibp-stars").textContent = stars;
    });

    // interval key (only while auto-cycling is on)
    let intervalKey = document.getElementById("nibd-interval");
    let autoSwitch = menu.querySelector("[sim-nibp-cycle-switch]");
    let syncIntervalKey = () => {
        let on = autoSwitch.checked;
        intervalKey.setAttribute("aria-disabled", on ? "false" : "true");
        intervalKey.textContent = on
            ? `Interv. ${getNibpIntervalMs() / 60000}'`
            : "Interv.";
    };
    autoSwitch.addEventListener("input", syncIntervalKey);
    autoSwitch.addEventListener("sim:nibp-cycling-set", syncIntervalKey);
    intervalKey.addEventListener("click", () => {
        if (!autoSwitch.checked) return;
        let current = getNibpIntervalMs() / 60000;
        let next =
            INTERVALS_MIN[(INTERVALS_MIN.indexOf(current) + 1) % INTERVALS_MIN.length];
        setNibpIntervalMs(next * 60000);
        syncIntervalKey();
    });
    syncIntervalKey();
}

function initQrsKey() {
    let key = document.querySelector('[data-testid="softkey-qrs"]');
    if (!key) return;
    window.simQrsTone = true;
    key.addEventListener("click", () => {
        window.simQrsTone = !window.simQrsTone;
        key.setAttribute("aria-pressed", String(window.simQrsTone));
    });
}

function initServiceMenu() {
    let dialog = document.getElementById("service-menu");
    if (!dialog) return;
    // tap the status bar (not the theme toggle) to open the hidden menu
    document.getElementById("statusbar")?.addEventListener("click", (e) => {
        if (e.target.closest("#theme-toggle")) return;
        dialog.showModal();
    });
    document.getElementById("svc-connect")?.addEventListener("click", () => {
        dialog.close();
        document.getElementById("connect-modal")?.showModal();
    });
}

const AMPLITUDES_MM = [5, 10, 20];
const FILTERS = ["Filter 150 Hz", "Filter 40 Hz"];

function remeasureTraces() {
    requestAnimationFrame(() =>
        requestAnimationFrame(() =>
            document.querySelectorAll("sim-trace").forEach((w) => {
                w.remeasure?.();
                w.forceNewline?.();
            }),
        ),
    );
}

// 12-lead ECG view: local to this monitor (leads attached is a controller setting)
function initEcg12() {
    let device = document.getElementById("device");
    let key = (id) => document.querySelector(`[data-testid="${id}"]`);
    if (!device || !key("softkey-r-ekg")) return;
    let ampIndex = 1;
    let filterIndex = 0;
    let show = (view) => {
        device.dataset.view = view;
        document.getElementById("nibd-menu")?.setAttribute("hidden", "");
        remeasureTraces();
    };
    // status line follows the controller's "leads attached" switch (set on data-leads by sync)
    let state = document.getElementById("ecg12-state");
    let renderState = () => {
        state.textContent =
            state.dataset.leads === "true" ? "Vorschau..." : "Bereit für R-EKG";
    };
    renderState();
    new MutationObserver(renderState).observe(state, {
        attributes: true,
        attributeFilter: ["data-leads"],
    });
    key("softkey-r-ekg").addEventListener("click", () => show("ecg12"));
    key("softkey-ecg12-exit").addEventListener("click", () => show("standard"));
    let applyAmp = () => {
        let mm = AMPLITUDES_MM[ampIndex];
        document.getElementById("ecg12-ampl").textContent = `${mm} mm/mV`;
        document
            .querySelectorAll("sim-trace.lead-trace")
            .forEach((el) => (el.ampFactor = mm / 10));
    };
    key("softkey-ampl-up").addEventListener("click", () => {
        ampIndex = Math.min(AMPLITUDES_MM.length - 1, ampIndex + 1);
        applyAmp();
    });
    key("softkey-ampl-down").addEventListener("click", () => {
        ampIndex = Math.max(0, ampIndex - 1);
        applyAmp();
    });
    // label only: the simulated traces are not filtered
    key("softkey-filter").addEventListener("click", () => {
        filterIndex = (filterIndex + 1) % FILTERS.length;
        document.getElementById("ecg12-filter").textContent = FILTERS[filterIndex];
    });
}

export function initDevice() {
    initEcg12();
    initServiceMenu();
    initQrsKey();
    initNibdMenu();
    setTheme(getTheme());
    document.getElementById("theme-toggle")?.addEventListener("click", () => {
        setTheme(getTheme() === "day" ? "night" : "day");
    });
    startElapsedClock();
}
