// Device-style monitor: day/night theme and status-bar clock.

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
        let s = Math.floor((Date.now() - started) / 1000);
        el.textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
    };
    tick();
    setInterval(tick, 1000);
}

export function initDevice() {
    setTheme(getTheme());
    document.getElementById("theme-toggle")?.addEventListener("click", () => {
        setTheme(getTheme() === "day" ? "night" : "day");
    });
    startElapsedClock();
}
