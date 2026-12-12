import json
import re

import bs4
import pytest
from flask import Flask, url_for
from flask.testing import FlaskClient

from app.lib import cpr, room_helpers
from app.lib.model import DEFAULT_DATA


def test_fixtures_working(test_client: FlaskClient, test_app: Flask):
    assert test_app.debug is False


def test_homepage_renders(test_client: FlaskClient):
    response = test_client.get("/")

    assert response.status_code == 200

    html = response.get_data(as_text=True)
    assert "Simulation Monitor" in html


def test_new_redirects_to_new_monitor_room(test_client: FlaskClient, test_app: Flask):
    response = test_client.get("/new", follow_redirects=False)

    assert response.status_code == 302
    location = response.headers["Location"]
    assert re.fullmatch(r"/sim/[A-Z0-9]{6}/monitor", location)

    room_id = location.split("/")[2]
    with test_app.app_context():
        assert room_helpers.sim_room_exists(room_id)


def test_connect_form_rendering(test_client: FlaskClient):
    response = test_client.get("/connect")

    assert response.status_code == 200
    assert "Enter the simulation" in response.get_data(as_text=True)


def test_connect_post_redirects_to_controller_for_existing_room(
    test_client: FlaskClient, test_app: Flask
):
    with test_app.app_context():
        room_id = room_helpers.open_sim_room()

    response = test_client.post(
        "/connect", data={"simcode": room_id.lower()}, follow_redirects=False
    )

    assert response.status_code == 302
    assert response.headers["Location"] == f"/sim/{room_id}/controller"


def test_connect_post_404s_for_missing_room(test_client: FlaskClient):
    response = test_client.post("/connect", data={"simcode": "ABC123"})

    assert response.status_code == 404
    assert "Not found." in response.get_data(as_text=True)


def test_sim_index_rejects_invalid_room_codes(test_client: FlaskClient):
    response = test_client.get("/sim/not-valid")

    assert response.status_code == 400
    assert "Invalid SimCode." in response.get_data(as_text=True)


def test_sim_index_404_for_missing_valid_room(test_client: FlaskClient):
    response = test_client.get("/sim/ABC123")

    assert response.status_code == 404
    assert "Not found." in response.get_data(as_text=True)


def test_monitor_page_404s_without_existing_room(test_client: FlaskClient):
    response = test_client.get("/sim/ABC123/monitor")

    assert response.status_code == 404


def test_controller_page_404s_without_existing_room(test_client: FlaskClient):
    response = test_client.get("/sim/ABC123/controller")

    assert response.status_code == 404


def test_all_input_parameters_are_present_in_default_data(
    test_client: FlaskClient, test_app: Flask
):
    with test_app.app_context():
        room_id = room_helpers.open_sim_room()

    with test_app.test_request_context("/"):
        url = url_for("sim_controller", sim_room_id=room_id)

    response = test_client.get(url)
    soup = bs4.BeautifulSoup(response.text, "html.parser")

    found_keys: set[str] = set()
    known_keys: set[str] = set(DEFAULT_DATA.keys())

    tags_with_inputs = soup.find_all(lambda tag: tag.has_attr("data-sim-input"))

    for tag in tags_with_inputs:
        inputs_string: str = str(tag["data-sim-input"])
        inputs_list: list[str] = inputs_string.split(" ")

        for i in inputs_list:
            parameter, *methods = i.split(":")
            found_keys.add(parameter)
            if len(methods) > 0:
                assert methods[0] in ["checked", "value"], (
                    f"Controller input for parameter '{parameter}' referenced method '{methods[0]}', which does not exist"
                )

    assert found_keys.issubset(known_keys), (
        f"Controller has referenced the following parameters that do not exist in the default data: {found_keys.difference(known_keys)}"
    )


def test_all_output_parameters_are_present_in_default_data(
    test_client: FlaskClient, test_app: Flask
):
    with test_app.app_context():
        room_id = room_helpers.open_sim_room()

    with test_app.test_request_context("/"):
        url = url_for("sim_monitor", sim_room_id=room_id)

    response = test_client.get(url)
    soup = bs4.BeautifulSoup(response.text, "html.parser")

    found_keys: set[str] = set()
    known_keys: set[str] = set(DEFAULT_DATA.keys())

    tags_with_outputs = soup.find_all(lambda tag: tag.has_attr("data-sim-parameters"))

    for tag in tags_with_outputs:
        outputs_string: str = str(tag["data-sim-parameters"])
        outputs_list: list[str] = outputs_string.split(" ")

        for o in outputs_list:
            parameter: str = o.split(":")[0]
            found_keys.add(parameter)

    assert found_keys.issubset(known_keys), (
        f"Monitor has referenced the following parameters that do not exist in the default data: {found_keys.difference(known_keys)}"
    )


def test_room_id_validation(test_app: Flask):
    with test_app.app_context():
        for bad in ["", "ABC", "ABCDEFG", "../etc/passwd", "AB/DEF", None, 123456]:
            assert not room_helpers.is_valid_room_id(bad)
            assert not room_helpers.sim_room_exists(bad)
        assert room_helpers.is_valid_room_id("abc234")


def test_state_write_is_atomic_and_leaves_no_temp_files(test_app: Flask):
    from app.lib.model import SimStateModel

    with test_app.app_context():
        room_id = room_helpers.open_sim_room()
        state = SimStateModel.model_validate(DEFAULT_DATA)
        room_helpers.update_sim_room_data_by_id(room_id, state)
        assert room_helpers.get_sim_room_data(room_id) == state
        store = room_helpers.get_sim_room_path_from_id(room_id).parent
        assert not list(store.glob(".*.tmp"))


def test_expired_rooms_are_purged(test_app: Flask):
    import os
    import time

    with test_app.app_context():
        old_id = room_helpers.open_sim_room()
        fresh_id = room_helpers.open_sim_room()
        old_path = room_helpers.get_sim_room_path_from_id(old_id)
        past = time.time() - 60 * 86400
        os.utime(old_path, (past, past))

        assert room_helpers.purge_expired_rooms(force=True) >= 1
        assert not room_helpers.sim_room_exists(old_id)
        assert room_helpers.sim_room_exists(fresh_id)


def test_connect_post_without_simcode_404s(test_client: FlaskClient):
    assert test_client.post("/connect", data={}).status_code == 404


def test_socket_rejects_bad_rooms_and_survives_garbage(test_app: Flask):
    import json

    socketio = test_app.extensions["socketio"]
    for auth in [None, {}, {"sim_room_id": "NOPE00"}, {"sim_room_id": "../x"}]:
        client = socketio.test_client(test_app, auth=auth)
        assert not client.is_connected()

    with test_app.app_context():
        room_id = room_helpers.open_sim_room()
    client = socketio.test_client(test_app, auth={"sim_room_id": room_id})
    assert client.is_connected()

    client.emit("sim-run-nibp", "not json")
    client.emit("sim-run-nibp", json.dumps({"no_room": 1}))
    client.emit("sim-run-nibp", json.dumps({"sim_room_id": "../../etc"}))
    assert client.get_received() == []

    client.emit("sim-run-nibp", json.dumps({"sim_room_id": room_id}))
    assert [m["name"] for m in client.get_received()] == ["sim-run-nibp"]


def test_healthz_is_not_rate_limited(test_client_ratelimited: FlaskClient):
    for _ in range(30):
        assert test_client_ratelimited.get("/healthz").status_code == 200


def test_default_data_has_all_enablers_off():
    enablers = {k: v for k, v in DEFAULT_DATA.items() if k.startswith("enabler_for_")}
    assert len(enablers) == 5
    assert not any(enablers.values())


def test_demo_data_keeps_core_monitors_on():
    from app.lib.model import DEMO_DATA

    for name in ("ecg", "spo2", "nibp"):
        assert DEMO_DATA[f"enabler_for_{name}"] is True



def test_monitor_page_uses_german_device_labels(test_client: FlaskClient, test_app: Flask):
    with test_app.app_context():
        room_id = room_helpers.open_sim_room()
    html = test_client.get(f"/sim/{room_id}/monitor").get_data(as_text=True)

    for label in ("HF", "SpO2", "PP", "NIBD", "Pleth", "1mV"):
        assert label in html
    for gone in ("RR (", "ART (", "etCO"):
        assert gone not in html


# ---- scenario log -------------------------------------------------------------


def _send_update(test_app: Flask, room_id: str, **changes):
    """Emit a sim-update over a socket test client, like a controller would."""
    socketio = test_app.extensions["socketio"]
    client = socketio.test_client(test_app, auth={"sim_room_id": room_id})
    state = {**DEFAULT_DATA, **changes}
    client.emit("sim-update", json.dumps({"sim_room_id": room_id, "updates": state}))
    return client


def _read_log(test_app: Flask, room_id: str) -> list[dict]:
    with test_app.app_context():
        return room_helpers.read_log(room_id)


def test_log_records_parameter_changes_as_diffs(test_app: Flask):
    with test_app.app_context():
        room_id = room_helpers.open_sim_room()
    _send_update(test_app, room_id, heart_rate=140)

    events = _read_log(test_app, room_id)
    assert [e["type"] for e in events] == ["update"]
    assert events[0]["data"]["changes"]["heart_rate"] == {
        "from": DEFAULT_DATA["heart_rate"],
        "to": 140,
    }
    assert "t" in events[0]


def test_log_skips_updates_without_changes(test_app: Flask):
    with test_app.app_context():
        room_id = room_helpers.open_sim_room()
    _send_update(test_app, room_id, heart_rate=140)
    _send_update(test_app, room_id, heart_rate=140)

    assert len(_read_log(test_app, room_id)) == 1


def test_log_records_nibp_runs_and_auto_cycling(test_app: Flask):
    with test_app.app_context():
        room_id = room_helpers.open_sim_room()
    socketio = test_app.extensions["socketio"]
    client = socketio.test_client(test_app, auth={"sim_room_id": room_id})
    client.emit("sim-run-nibp", json.dumps({"sim_room_id": room_id}))
    client.emit(
        "sim-nibp-state-update",
        json.dumps({"sim_room_id": room_id, "nibp_auto_cycling": "true"}),
    )

    events = _read_log(test_app, room_id)
    assert [e["type"] for e in events] == ["nibp_run", "nibp_auto"]
    assert events[1]["data"] == {"on": True}


def test_log_stops_at_the_cap_and_says_so(test_app: Flask):
    with test_app.app_context():
        room_id = room_helpers.open_sim_room()
        for i in range(room_helpers.LOG_MAX_EVENTS + 20):
            room_helpers.append_log_event(room_id, "nibp_run", {})
        events = room_helpers.read_log(room_id)

    assert len(events) == room_helpers.LOG_MAX_EVENTS + 1
    assert events[-1]["type"] == "log_truncated"


def test_log_is_deleted_with_its_expired_room(test_app: Flask):
    import os
    import time

    with test_app.app_context():
        room_id = room_helpers.open_sim_room()
        room_helpers.append_log_event(room_id, "nibp_run", {})
        past = time.time() - 60 * 86400
        os.utime(room_helpers.get_sim_room_path_from_id(room_id), (past, past))
        log_path = room_helpers.get_log_path_from_id(room_id)
        assert log_path.exists()

        room_helpers.purge_expired_rooms(force=True)
        assert not log_path.exists()


def test_log_export_route(test_client: FlaskClient, test_app: Flask):
    with test_app.app_context():
        room_id = room_helpers.open_sim_room()
    _send_update(test_app, room_id, heart_rate=140)

    response = test_client.get(f"/sim/{room_id}/log")
    assert response.status_code == 200
    assert "attachment" in response.headers["Content-Disposition"]
    text = response.get_data(as_text=True)
    assert room_id in text
    assert "Heart rate" in text
    assert "140" in text

    assert test_client.get("/sim/ZZZZZZ/log").status_code == 404


def test_preset_validate_endpoint(test_client: FlaskClient):
    ok = test_client.post("/preset/validate", json={"state": DEFAULT_DATA})
    assert ok.status_code == 200 and ok.get_json() == {"ok": True}

    bad_value = test_client.post(
        "/preset/validate", json={"state": {**DEFAULT_DATA, "sim_mode": "nonsense"}}
    )
    assert bad_value.status_code == 400
    assert "sim_mode" in bad_value.get_json()["error"]

    extra_key = test_client.post(
        "/preset/validate", json={"state": {**DEFAULT_DATA, "surprise": 1}}
    )
    assert extra_key.status_code == 400

    for body in ({}, {"state": "x"}, {"state": None}):
        assert test_client.post("/preset/validate", json=body).status_code == 400
    assert test_client.post("/preset/validate", data="not json").status_code == 400


def test_log_stops_at_the_byte_cap(test_app: Flask):
    with test_app.app_context():
        room_id = room_helpers.open_sim_room()
        big = {"note": "z" * 10_000}
        for _ in range(300):
            room_helpers.append_log_event(room_id, "custom", big)
        path = room_helpers.get_log_path_from_id(room_id)
        events = room_helpers.read_log(room_id)

    assert path.stat().st_size < room_helpers.LOG_MAX_BYTES + 20_000
    assert events[-1]["type"] == "log_truncated"


# ---- CPR record ---------------------------------------------------------------

def test_cpr_enter_and_leave_view():
    rec = cpr.set_view(cpr.default_record(), "cpr", 1000)
    assert rec["view"] == "cpr"
    assert rec["cpr_started_at"] == rec["cycle_started_at"] == 1000
    assert cpr.set_view(rec, "cpr", 5000) is rec  # entering twice keeps the timers
    assert cpr.set_view(rec, "standard", 9000) == cpr.default_record()
    with pytest.raises(ValueError):
        cpr.set_view(rec, "nonsense", 1)


def test_cpr_analysis_decides_from_the_rhythm_at_the_end():
    rec = cpr.set_view(cpr.default_record(), "cpr", 0)
    rec = cpr.start_analysis(rec, 100)
    assert rec["analysis"] == "analysing"
    assert cpr.start_analysis(rec, 200) is None  # second press ignored

    shock = cpr.finish_analysis(rec, "vfib", 3100)
    assert shock["analysis"] == "shock_advised" and shock["cycle_started_at"] == 3100
    for rhythm in ("sinus", "flatline", "afib", "stemi"):
        assert cpr.finish_analysis(rec, rhythm, 3100)["analysis"] == "no_shock"
    assert cpr.finish_analysis(shock, "vfib", 4000) is None  # nothing to finish


def test_cpr_shock_counts_and_restarts_cycle_but_not_during_analysis():
    rec = cpr.set_view(cpr.default_record(), "cpr", 0)
    shocked = cpr.deliver_shock(rec, 500)
    assert shocked["shocks"] == 1 and shocked["last_shock_at"] == 500
    assert shocked["cycle_started_at"] == 500
    assert cpr.deliver_shock(shocked, 900)["shocks"] == 2
    assert cpr.deliver_shock(cpr.start_analysis(rec, 1), 2) is None
    assert cpr.deliver_shock(cpr.default_record(), 2) is None  # not in CPR mode


def test_cpr_energy_only_from_ladder_and_only_in_cpr_mode():
    rec = cpr.set_view(cpr.default_record(), "cpr", 0)
    assert cpr.set_energy(rec, 300)["energy"] == 300
    assert cpr.set_energy(rec, 999)["energy"] == cpr.DEFAULT_ENERGY
    assert cpr.set_energy(cpr.default_record(), 300)["energy"] == cpr.DEFAULT_ENERGY


def test_cpr_rhythm_follows_sim_mode():
    alive = {"sim_mode": "alive", "ecg_morphology": "sinus", "arrest_ecg_morphology": "vfib"}
    assert cpr.current_rhythm(alive) == "sinus"
    assert cpr.current_rhythm({**alive, "sim_mode": "arrested"}) == "vfib"


def _cpr_client(test_app: Flask, room_id: str):
    socketio = test_app.extensions["socketio"]
    return socketio.test_client(test_app, auth={"sim_room_id": room_id})


def _cpr_emit(client, event: str, room_id: str, **fields):
    client.emit(event, json.dumps({"sim_room_id": room_id, **fields}))


def _last_cpr_state(client) -> dict | None:
    states = [m for m in client.get_received() if m["name"] == "sim-cpr-state"]
    return states[-1]["args"][0] if states else None


def test_cpr_state_is_shared_across_monitors_and_survives_reconnect(test_app: Flask):
    with test_app.app_context():
        room_id = room_helpers.open_sim_room()
    a, b = _cpr_client(test_app, room_id), _cpr_client(test_app, room_id)
    a.get_received(), b.get_received()

    _cpr_emit(a, "sim-cpr-view", room_id, view="cpr")
    for client in (a, b):
        state = _last_cpr_state(client)
        assert state["view"] == "cpr" and state["shocks"] == 0
        assert "server_now" in state

    late = _cpr_client(test_app, room_id)
    late.get_received()
    _cpr_emit(late, "sim-cpr-get", room_id)
    assert _last_cpr_state(late)["view"] == "cpr"


def test_cpr_state_is_not_overwritten_by_a_facilitator_send(test_app: Flask):
    with test_app.app_context():
        room_id = room_helpers.open_sim_room()
    monitor = _cpr_client(test_app, room_id)
    _cpr_emit(monitor, "sim-cpr-view", room_id, view="cpr")
    _cpr_emit(monitor, "sim-cpr-shock", room_id)
    _send_update(test_app, room_id, heart_rate=150)

    _cpr_emit(monitor, "sim-cpr-get", room_id)
    state = _last_cpr_state(monitor)
    assert state["view"] == "cpr" and state["shocks"] == 1


def test_cpr_analyse_result_follows_the_rhythm_and_is_logged(test_app: Flask):
    with test_app.app_context():
        room_id = room_helpers.open_sim_room()
    monitor = _cpr_client(test_app, room_id)
    _send_update(test_app, room_id, sim_mode="arrested", arrest_ecg_morphology="vfib")
    _cpr_emit(monitor, "sim-cpr-view", room_id, view="cpr")
    monitor.get_received()

    _cpr_emit(monitor, "sim-cpr-analyse", room_id)
    assert _last_cpr_state(monitor)["analysis"] == "analysing"
    test_app.extensions["socketio"].sleep(0.4)  # lets the server's background task run
    assert _last_cpr_state(monitor)["analysis"] == "shock_advised"

    types = [e["type"] for e in _read_log(test_app, room_id)]
    assert "cpr_view" in types and "cpr_analyse" in types


def test_cpr_ignores_actions_outside_cpr_mode_and_bad_values(test_app: Flask):
    with test_app.app_context():
        room_id = room_helpers.open_sim_room()
    monitor = _cpr_client(test_app, room_id)
    _cpr_emit(monitor, "sim-cpr-shock", room_id)
    _cpr_emit(monitor, "sim-cpr-analyse", room_id)
    _cpr_emit(monitor, "sim-cpr-view", room_id, view="nonsense")
    _cpr_emit(monitor, "sim-cpr-energy", room_id, energy="999")
    monitor.emit("sim-cpr-shock", "not json")
    _cpr_emit(monitor, "sim-cpr-get", room_id)

    state = _last_cpr_state(monitor)
    assert state["view"] == "standard" and state["shocks"] == 0


def test_cpr_reset_from_controller_leaves_cpr_mode_for_everyone(test_app: Flask):
    with test_app.app_context():
        room_id = room_helpers.open_sim_room()
    monitor, controller = _cpr_client(test_app, room_id), _cpr_client(test_app, room_id)
    _cpr_emit(monitor, "sim-cpr-view", room_id, view="cpr")
    _cpr_emit(monitor, "sim-cpr-shock", room_id)
    monitor.get_received()

    _cpr_emit(controller, "sim-cpr-reset", room_id)
    state = _last_cpr_state(monitor)
    assert state["view"] == "standard" and state["shocks"] == 0


def test_cpr_record_is_deleted_with_its_expired_room(test_app: Flask):
    import os
    import time

    with test_app.app_context():
        room_id = room_helpers.open_sim_room()
        room_helpers.write_cpr(room_id, cpr.set_view(cpr.default_record(), "cpr", 1))
        past = time.time() - 60 * 86400
        os.utime(room_helpers.get_sim_room_path_from_id(room_id), (past, past))
        cpr_path = room_helpers.get_cpr_path_from_id(room_id)
        assert cpr_path.exists()
        room_helpers.purge_expired_rooms(force=True)
        assert not cpr_path.exists()


def test_leads_attached_defaults_off_and_old_room_files_still_load(test_app: Flask):
    assert DEFAULT_DATA["leads_attached"] is False
    with test_app.app_context():
        room_id = room_helpers.open_sim_room()
        old = {k: v for k, v in DEFAULT_DATA.items() if k != "leads_attached"}
        room_helpers.get_sim_room_path_from_id(room_id).write_text(json.dumps(old))
        assert room_helpers.get_sim_room_data(room_id).leads_attached is False


def test_leads_attached_travels_through_sim_update_and_the_log(test_app: Flask):
    with test_app.app_context():
        room_id = room_helpers.open_sim_room()
    _send_update(test_app, room_id, leads_attached=True)
    with test_app.app_context():
        assert room_helpers.get_sim_room_data(room_id).leads_attached is True
    (event,) = _read_log(test_app, room_id)
    assert event["data"]["changes"]["leads_attached"] == {"from": False, "to": True}
