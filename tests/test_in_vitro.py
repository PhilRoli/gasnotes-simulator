import json
import re

import bs4
from flask import Flask, url_for
from flask.testing import FlaskClient

from app.lib import room_helpers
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

    client.emit("sim-ix", "not json")
    client.emit("sim-ix", json.dumps({"no_room": 1}))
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


def test_echo_data_json_files_exist_and_are_mp4():
    from pathlib import Path

    echo = Path(__file__).parent.parent / "app" / "static" / "radiology" / "echo"
    assert not list(echo.rglob("*.gif"))
    entries = 0
    for data_file in echo.rglob("data.json"):
        for entry in json.loads(data_file.read_text()):
            entries += 1
            assert entry["filename"].endswith(".mp4")
            assert (data_file.parent / entry["filename"]).exists()
    assert entries == 13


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


def test_log_records_nibp_runs_and_investigations(test_app: Flask):
    with test_app.app_context():
        room_id = room_helpers.open_sim_room()
    socketio = test_app.extensions["socketio"]
    client = socketio.test_client(test_app, auth={"sim_room_id": room_id})
    client.emit("sim-run-nibp", json.dumps({"sim_room_id": room_id}))
    client.emit("sim-ix", json.dumps({"sim_room_id": room_id, "name": "Echo"}))

    assert [e["type"] for e in _read_log(test_app, room_id)] == [
        "nibp_run",
        "investigation",
    ]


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


def test_investigation_log_entry_keeps_only_known_fields(test_app: Flask):
    with test_app.app_context():
        room_id = room_helpers.open_sim_room()
    socketio = test_app.extensions["socketio"]
    client = socketio.test_client(test_app, auth={"sim_room_id": room_id})
    payload = {"sim_room_id": room_id, "name": "Echo" * 200, "junk": "x" * 5000}
    payload.update({f"k{i}": "y" * 500 for i in range(50)})
    client.emit("sim-ix", json.dumps(payload))

    (event,) = _read_log(test_app, room_id)
    assert set(event["data"]) == {"name"}
    assert len(event["data"]["name"]) == 200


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
