// Scenario presets: export the controller's values as a file, import one back.
// Importing only fills the controller (validated by the server); the facilitator still presses Send.
import {
    _applyStateToDomFragment,
    _serialiseStateFromDomFragment,
} from "./sync.js";

const FORMAT = "gasnotes-sim-preset";
const VERSION = 1;

function setStatus(message, isError = false) {
    let el = document.getElementById("preset-status");
    if (!el) return;
    el.textContent = message;
    el.style.color = isError ? "var(--color-red)" : "";
}

function slug(name) {
    return (
        (name || "scenario")
            .toLowerCase()
            .replace(/[^a-z0-9]+/g, "-")
            .replace(/^-+|-+$/g, "") || "scenario"
    );
}

export function buildPreset(name, state) {
    return { format: FORMAT, version: VERSION, name, state };
}

export function parsePreset(text) {
    let preset;
    try {
        preset = JSON.parse(text);
    } catch {
        throw new Error("This file is not valid JSON.");
    }
    if (!preset || preset.format !== FORMAT) {
        throw new Error("This is not a scenario preset file.");
    }
    if (preset.version !== VERSION) {
        throw new Error(`Unsupported preset version (${preset.version}).`);
    }
    if (typeof preset.state !== "object" || preset.state === null) {
        throw new Error("The preset has no state.");
    }
    return preset;
}

async function validateOnServer(state) {
    let response = await fetch("/preset/validate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ state }),
    });
    let body = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(body.error || "The server rejected the preset.");
}

function exportPreset() {
    let name = document.getElementById("preset-name").value.trim();
    let state = _serialiseStateFromDomFragment("#controller", "data-sim-input");
    let blob = new Blob([JSON.stringify(buildPreset(name, state), null, 2)], {
        type: "application/json",
    });
    let a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `${slug(name)}.simpreset.json`;
    a.click();
    URL.revokeObjectURL(a.href);
    setStatus(`Exported "${name || "scenario"}".`);
}

async function importPreset(file) {
    try {
        let preset = parsePreset(await file.text());
        await validateOnServer(preset.state);
        _applyStateToDomFragment("#controller", "data-sim-input", preset.state);
        document.getElementById("preset-name").value = preset.name || "";
        document.dispatchEvent(new Event("input")); // marks the Send button as pending
        setStatus(`Loaded "${preset.name || file.name}". Press Send to apply it to the monitor.`);
    } catch (e) {
        setStatus(e.message, true);
    }
}

window.addEventListener("load", () => {
    let fileInput = document.getElementById("preset-file");
    if (!fileInput) return;
    document.getElementById("preset-export").addEventListener("click", exportPreset);
    document.getElementById("preset-import").addEventListener("click", () => fileInput.click());
    fileInput.addEventListener("change", async () => {
        if (fileInput.files[0]) await importPreset(fileInput.files[0]);
        fileInput.value = "";
    });
});
