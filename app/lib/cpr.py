"""CPR / defibrillator view state for one sim room.

Kept in its own record (`<room>.cpr.json`), separate from the facilitator's sim state,
so a facilitator's Send can never overwrite participants' shock count or timers.
All timestamps are server epoch milliseconds; clients correct for clock skew using
the `server_now` the server attaches to every broadcast.
"""

ENERGY_LADDER = (50, 100, 150, 200, 300, 360)
DEFAULT_ENERGY = 200
SHOCKABLE_RHYTHMS = {"vfib", "vtach_monomorphic", "vtach_torsades"}

VIEWS = ("standard", "cpr")


def default_record() -> dict:
    return {
        "view": "standard",
        "cpr_started_at": None,
        "cycle_started_at": None,
        "last_shock_at": None,
        "shocks": 0,
        "energy": DEFAULT_ENERGY,
        # idle | analysing | shock_advised | no_shock | shocked
        "analysis": "idle",
        "analysis_at": None,
    }


def is_shockable(rhythm_name: str) -> bool:
    return rhythm_name in SHOCKABLE_RHYTHMS


def current_rhythm(sim_state: dict) -> str:
    """Name of the rhythm the monitor is showing (arrest rhythm while arrested)."""
    if sim_state.get("sim_mode") == "arrested":
        return sim_state.get("arrest_ecg_morphology", "")
    return sim_state.get("ecg_morphology", "")


def set_view(record: dict, view: str, now_ms: int) -> dict:
    """Enter CPR mode (fresh timers) or leave it (everything reset)."""
    if view not in VIEWS:
        raise ValueError("unknown view")
    if view == "standard":
        return default_record()
    if record["view"] == "cpr":
        return record
    rec = default_record()
    rec.update(view="cpr", cpr_started_at=now_ms, cycle_started_at=now_ms)
    return rec


def set_energy(record: dict, energy) -> dict:
    if record["view"] != "cpr" or energy not in ENERGY_LADDER:
        return record
    return {**record, "energy": energy}


def start_analysis(record: dict, now_ms: int) -> dict | None:
    """Returns the new record, or None if analysis cannot start now."""
    if record["view"] != "cpr" or record["analysis"] == "analysing":
        return None
    return {**record, "analysis": "analysing", "analysis_at": now_ms}


def finish_analysis(record: dict, rhythm_name: str, now_ms: int) -> dict | None:
    """Decide from the rhythm at this moment. None if nothing is being analysed."""
    if record["view"] != "cpr" or record["analysis"] != "analysing":
        return None
    result = "shock_advised" if is_shockable(rhythm_name) else "no_shock"
    return {**record, "analysis": result, "analysis_at": now_ms, "cycle_started_at": now_ms}


def deliver_shock(record: dict, now_ms: int) -> dict | None:
    """Shock is allowed regardless of the analysis result, but not mid-analysis."""
    if record["view"] != "cpr" or record["analysis"] == "analysing":
        return None
    return {
        **record,
        "shocks": record["shocks"] + 1,
        "last_shock_at": now_ms,
        "cycle_started_at": now_ms,
        "analysis": "shocked",
        "analysis_at": now_ms,
    }
