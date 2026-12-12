import json
import os
import re
import secrets
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from flask import current_app

from app.lib import cpr as cpr_lib
from app.lib.model import SimStateModel


ROOM_ID_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # skips 1, I, 0, O
ROOM_ID_RE = re.compile(r"[A-Z0-9]{6}")
PURGE_INTERVAL_SECONDS = 3600
_last_purge = 0.0
LOG_MAX_EVENTS = 5000
LOG_MAX_BYTES = 1_000_000


def is_valid_room_id(sim_room_id) -> bool:
    return isinstance(sim_room_id, str) and bool(
        ROOM_ID_RE.fullmatch(normalise_room_id(sim_room_id))
    )


def sim_room_exists(sim_room_id: str) -> bool:
    if not is_valid_room_id(sim_room_id):
        return False
    sim_room_id = normalise_room_id(sim_room_id)
    sim_path = get_sim_room_path_from_id(sim_room_id)
    return os.path.exists(sim_path)


def open_sim_room() -> str:
    purge_expired_rooms()
    sim_room_id = generate_room_id()
    sim_room_path = get_sim_room_path_from_id(sim_room_id)
    Path(sim_room_path).touch()
    return sim_room_id


def update_sim_room_data_by_id(sim_room_id: str, states: SimStateModel) -> bool:
    sim_path = get_sim_room_path_from_id(sim_room_id)
    # Write to a temp file and swap it in, so readers never see a truncated file
    fd, tmp_path = tempfile.mkstemp(dir=sim_path.parent, prefix=".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(states.model_dump_json())
        os.replace(tmp_path, sim_path)
    except BaseException:
        Path(tmp_path).unlink(missing_ok=True)
        raise
    return True


def get_sim_room_data(sim_room_id: str) -> SimStateModel:
    sim_path: Path = get_sim_room_path_from_id(sim_room_id)
    with open(sim_path, "r") as f:
        data = SimStateModel.model_validate_json(f.read())
    return data


def generate_room_id() -> str:
    while True:
        propsed_id = "".join(secrets.choice(ROOM_ID_ALPHABET) for _ in range(6))
        if not sim_room_exists(propsed_id):
            return propsed_id


def normalise_room_id(sim_room_id):
    return sim_room_id.upper()


def purge_expired_rooms(force: bool = False) -> int:
    """Delete room files untouched for SIM_ROOM_TTL_DAYS. Throttled to once an hour."""
    global _last_purge
    now = time.time()
    if not force and now - _last_purge < PURGE_INTERVAL_SECONDS:
        return 0
    _last_purge = now

    ttl_days = float(current_app.config.get("SIM_ROOM_TTL_DAYS") or 0)
    if ttl_days <= 0:
        return 0
    cutoff = now - ttl_days * 86400
    removed = 0
    for path in Path(current_app.config["SIM_ROOM_STORE"]).glob("*.txt"):
        try:
            if ROOM_ID_RE.fullmatch(path.stem) and path.stat().st_mtime < cutoff:
                path.unlink()
                get_log_path_from_id(path.stem).unlink(missing_ok=True)
                get_cpr_path_from_id(path.stem).unlink(missing_ok=True)
                removed += 1
        except FileNotFoundError:
            pass
    # side files (log, CPR record) whose room is gone
    store = Path(current_app.config["SIM_ROOM_STORE"])
    for pattern, suffix in (("*.log.jsonl", ".log.jsonl"), ("*.cpr.json", ".cpr.json")):
        for side in store.glob(pattern):
            room_id = side.name.removesuffix(suffix)
            if ROOM_ID_RE.fullmatch(room_id) and not sim_room_exists(room_id):
                side.unlink(missing_ok=True)
    return removed


def get_sim_room_path_from_id(sim_room_id: str) -> Path:
    sim_room_id = normalise_room_id(sim_room_id)
    if not ROOM_ID_RE.fullmatch(sim_room_id):
        raise ValueError("Invalid SimCode.")
    path_base: str = str(current_app.config["SIM_ROOM_STORE"])
    path_relative = os.path.join(path_base, sim_room_id + ".txt")
    path_absolute = Path(path_relative).absolute()
    return path_absolute


# ---- scenario log -------------------------------------------------------------


def get_log_path_from_id(sim_room_id: str) -> Path:
    sim_room_id = normalise_room_id(sim_room_id)
    if not ROOM_ID_RE.fullmatch(sim_room_id):
        raise ValueError("Invalid SimCode.")
    return Path(current_app.config["SIM_ROOM_STORE"]) / f"{sim_room_id}.log.jsonl"


def read_log(sim_room_id: str) -> list[dict]:
    path = get_log_path_from_id(sim_room_id)
    if not path.exists():
        return []
    events = []
    with open(path, "r") as f:
        for line in f:
            try:
                events.append(json.loads(line))
            except ValueError:
                continue  # skip a damaged line rather than lose the whole log
    return events


def append_log_event(sim_room_id: str, event_type: str, data: dict | None = None) -> bool:
    """Append one event to the room's log. Stops (with one marker line) at LOG_MAX_EVENTS."""
    path = get_log_path_from_id(sim_room_id)
    count, size = 0, 0
    if path.exists():
        size = path.stat().st_size
        with open(path, "r") as f:
            count = sum(1 for _ in f)
    # full when either cap is reached; one marker line is written, then nothing more
    if count >= LOG_MAX_EVENTS or size >= LOG_MAX_BYTES:
        if _log_ends_with_marker(path):
            return False
        event_type, data = "log_truncated", {}
    event = {
        "t": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "type": event_type,
        "data": data or {},
    }
    with open(path, "a") as f:
        f.write(json.dumps(event) + "\n")
    return event_type != "log_truncated"


def _log_ends_with_marker(path: Path) -> bool:
    with open(path, "rb") as f:
        f.seek(max(0, path.stat().st_size - 300))
        return b'"log_truncated"' in f.read()


def diff_states(old: dict, new: dict) -> dict:
    """Per-field changes between two state dicts: {key: {"from": a, "to": b}}."""
    return {
        key: {"from": old.get(key), "to": value}
        for key, value in new.items()
        if old.get(key) != value
    }


def render_log_markdown(sim_room_id: str, events: list[dict]) -> str:
    lines = [f"# Scenario log {sim_room_id}", ""]
    if not events:
        return "\n".join(lines + ["No events recorded."]) + "\n"
    start = datetime.fromisoformat(events[0]["t"])
    lines += [f"Started {start.astimezone().strftime('%Y-%m-%d %H:%M:%S')}", ""]
    for e in events:
        t = datetime.fromisoformat(e["t"])
        elapsed = int((t - start).total_seconds())
        stamp = f"+{elapsed // 60:02d}:{elapsed % 60:02d}"
        lines.append(f"- `{stamp}` {_describe_event(e)}")
    return "\n".join(lines) + "\n"


def _label(key: str) -> str:
    return key.replace("_", " ").capitalize()


def _describe_event(e: dict) -> str:
    data = e.get("data", {})
    match e["type"]:
        case "update":
            parts = [
                f"{_label(k)} {v['from']} → {v['to']}"
                for k, v in data.get("changes", {}).items()
            ]
            return "; ".join(parts) or "Update"
        case "nibp_run":
            return "NIBP measurement started"
        case "cpr_view":
            return "CPR mode entered" if data.get("view") == "cpr" else "CPR mode left"
        case "cpr_analyse":
            return f"Analysis result: {'shock advised' if data.get('result') == 'shock_advised' else 'no shock advised'}"
        case "cpr_shock":
            return f"Shock delivered ({data.get('energy')} J, shock no. {data.get('count')})"
        case "cpr_reset":
            return "CPR record reset by facilitator"
        case "nibp_auto":
            return f"NIBP auto-cycling {'on' if data.get('on') else 'off'}"
        case "log_truncated":
            return "(log full: later events are not recorded)"
        case other:
            return f"{_label(other)} {json.dumps(data)}" if data else _label(other)


# ---- CPR record ---------------------------------------------------------------


def get_cpr_path_from_id(sim_room_id: str) -> Path:
    sim_room_id = normalise_room_id(sim_room_id)
    if not ROOM_ID_RE.fullmatch(sim_room_id):
        raise ValueError("Invalid SimCode.")
    return Path(current_app.config["SIM_ROOM_STORE"]) / f"{sim_room_id}.cpr.json"


def read_cpr(sim_room_id: str) -> dict:
    path = get_cpr_path_from_id(sim_room_id)
    try:
        record = json.loads(path.read_text())
    except (FileNotFoundError, ValueError):
        return cpr_lib.default_record()
    # tolerate older/damaged files: fill any missing key from the defaults
    return {**cpr_lib.default_record(), **record}


def write_cpr(sim_room_id: str, record: dict) -> None:
    path = get_cpr_path_from_id(sim_room_id)
    fd, tmp_path = tempfile.mkstemp(dir=path.parent, prefix=".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(record, f)
        os.replace(tmp_path, path)
    except BaseException:
        Path(tmp_path).unlink(missing_ok=True)
        raise
