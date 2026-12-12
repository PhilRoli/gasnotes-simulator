import os
import re
import secrets
import tempfile
import time
from pathlib import Path

from flask import current_app

from app.lib.model import SimStateModel


ROOM_ID_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # skips 1, I, 0, O
ROOM_ID_RE = re.compile(r"[A-Z0-9]{6}")
PURGE_INTERVAL_SECONDS = 3600
_last_purge = 0.0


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
                removed += 1
        except FileNotFoundError:
            pass
    return removed


def get_sim_room_path_from_id(sim_room_id: str) -> Path:
    sim_room_id = normalise_room_id(sim_room_id)
    if not ROOM_ID_RE.fullmatch(sim_room_id):
        raise ValueError("Invalid SimCode.")
    path_base: str = str(current_app.config["SIM_ROOM_STORE"])
    path_relative = os.path.join(path_base, sim_room_id + ".txt")
    path_absolute = Path(path_relative).absolute()
    return path_absolute
