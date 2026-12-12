// CPR / defibrillator view. The server owns the record (shared by every monitor in the room);
// this file renders it, runs the clocks, and sends key presses.
import { getSocket } from "./sockets.js";

const CYCLE_MS = 120_000;
const ENERGY_LADDER = [50, 100, 150, 200, 300, 360];
const RESULT_SHOWN_MS = 10_000;
const SHOCK_SHOWN_MS = 5_000;

export function formatClock(ms) {
    let s = Math.max(0, Math.floor(ms / 1000));
    return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

// What the message line says, from the record and the current server time.
export function cprMessage(rec, nowMs) {
    if (rec.analysis === "analysing") return "Analysiere...";
    let age = nowMs - (rec.analysis_at ?? 0);
    if (rec.analysis === "shock_advised" && age < RESULT_SHOWN_MS) return "Schock empfohlen";
    if (rec.analysis === "no_shock" && age < RESULT_SHOWN_MS) return "Kein Schock empfohlen";
    if (rec.analysis === "shocked" && age < SHOCK_SHOWN_MS) return "Schock abgegeben";
    if (nowMs - rec.cycle_started_at >= CYCLE_MS) return "Analyse durchführen";
    return "HLW durchführen";
}

function roomMessage(extra = {}) {
    return JSON.stringify({ sim_room_id: document.body.dataset.simRoomId, ...extra });
}

// Keeps a server-synced copy of the record and calls onState on every change.
function subscribe(onState) {
    let socket = getSocket();
    let skew = 0;
    let state = null;
    socket.on("sim-cpr-state", (s) => {
        skew = s.server_now - Date.now();
        state = s;
        onState(s);
    });
    let ask = () => socket.emit("sim-cpr-get", roomMessage());
    socket.on("connect", ask);
    if (socket.connected) ask();
    return {
        socket,
        now: () => Date.now() + skew,
        get: () => state,
    };
}

export function initMonitorCpr() {
    let device = document.getElementById("device");
    if (!device) return;
    let $ = (id) => document.getElementById(id);
    let key = (id) => document.querySelector(`[data-testid="${id}"]`);

    let sync = subscribe(render);
    let { socket } = sync;
    let lastView = "standard";

    function render() {
        let rec = sync.get();
        if (!rec) return;
        let cpr = rec.view === "cpr";
        // the 12-lead view is local to each monitor: only leave it for CPR mode
        if (cpr) device.dataset.view = "cpr";
        else if (device.dataset.view === "cpr") device.dataset.view = "standard";
        if (cpr !== (lastView === "cpr")) {
            lastView = rec.view;
            if (cpr) $("nibd-menu")?.setAttribute("hidden", "");
            // traces were laid out while hidden: measure again once the layout has settled
            requestAnimationFrame(() =>
                requestAnimationFrame(() =>
                    document.querySelectorAll("sim-trace").forEach((w) => w.remeasure?.()),
                ),
            );
        }
        key("key-analyse").disabled = !cpr || rec.analysis === "analysing";
        key("key-shock").disabled = !cpr || rec.analysis === "analysing";
        $("df-energy").textContent = rec.energy;
        $("df-shocks").textContent = rec.shocks;
        tick();
    }

    function tick() {
        let rec = sync.get();
        if (!rec || rec.view !== "cpr") return;
        let now = sync.now();
        let left = CYCLE_MS - (now - rec.cycle_started_at);
        $("device-elapsed").textContent = formatClock(now - rec.cpr_started_at);
        $("df-cycle").textContent = formatClock(left);
        $("df-pie").style.setProperty(
            "--p",
            `${Math.min(1, Math.max(0, 1 - left / CYCLE_MS)) * 360}deg`,
        );
        $("df-last").textContent = rec.last_shock_at
            ? formatClock(now - rec.last_shock_at)
            : "--:--";
        $("df-msg").textContent = cprMessage(rec, now);
    }
    setInterval(tick, 250);

    let send = (event, extra) => socket.emit(event, roomMessage(extra));
    key("key-aed").addEventListener("click", () => send("sim-cpr-view", { view: "cpr" }));
    key("key-analyse").addEventListener("click", () => send("sim-cpr-analyse"));
    key("key-shock").addEventListener("click", () => send("sim-cpr-shock"));
    key("softkey-cpr-exit").addEventListener("click", () =>
        send("sim-cpr-view", { view: "standard" }),
    );
    let stepEnergy = (delta) => {
        let rec = sync.get();
        if (!rec) return;
        let i = ENERGY_LADDER.indexOf(rec.energy) + delta;
        if (i >= 0 && i < ENERGY_LADDER.length) send("sim-cpr-energy", { energy: ENERGY_LADDER[i] });
    };
    key("softkey-energy-down").addEventListener("click", () => stepEnergy(-1));
    key("softkey-energy-up").addEventListener("click", () => stepEnergy(1));
}

export function initControllerCpr() {
    let status = document.getElementById("cpr-status");
    if (!status) return;
    let sync = subscribe(render);
    document.getElementById("cpr-reset").addEventListener("click", () => {
        sync.socket.emit("sim-cpr-reset", roomMessage());
    });

    function render() {
        let rec = sync.get();
        if (!rec) return;
        status.textContent = rec.view === "cpr" ? "Active on monitor" : "Not active";
        document.getElementById("cpr-shocks").textContent = rec.shocks;
        tick();
    }
    function tick() {
        let rec = sync.get();
        if (!rec) return;
        document.getElementById("cpr-last").textContent = rec.last_shock_at
            ? formatClock(sync.now() - rec.last_shock_at)
            : "--:--";
    }
    setInterval(tick, 1000);
}
