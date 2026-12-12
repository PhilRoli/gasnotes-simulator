import re
from urllib.parse import urljoin

from conftest import BASE_URL, enable_monitors
from playwright.sync_api import Page, expect


def test_browser_homepage_renders(page: Page):
    page.goto(BASE_URL)
    expect(page.get_by_text("A remote-controlled patient monitor")).to_be_visible()
    expect(page.get_by_text("Training monitor for emergency care")).to_be_visible()
    expect(page.get_by_text("An unofficial fork of")).to_be_visible()


def test_browser_renders_monitor(browser_monitor: Page):
    browser_monitor.locator("#statusbar").click()
    expect(browser_monitor.get_by_role("heading", name="Sound")).to_be_visible()


def test_browser_renders_controller(browser_controller: Page):
    expect(browser_controller.get_by_text("Pulse Oximeter 😮‍💨")).to_be_visible()


def test_browser_renders_sliders(browser_controller: Page):
    browser_controller.get_by_test_id("controller-heart-rate").fill("160")
    expect(browser_controller.locator("#cardiac")).to_contain_text("HR 160")


def test_browser_renders_monitor_controller_pair(
    browser_monitor_controller_pair: tuple[Page, Page],
):
    monitor, controller = browser_monitor_controller_pair
    expect(controller.get_by_text("Pulse Oximeter 😮‍💨")).to_be_visible()
    monitor.locator("#statusbar").click()
    expect(monitor.get_by_role("heading", name="Sound")).to_be_visible()


def test_sending_heart_rate(browser_monitor_controller_pair: tuple[Page, Page]):
    monitor, controller = browser_monitor_controller_pair
    enable_monitors(controller, 'ecg')
    controller.get_by_test_id("controller-heart-rate").fill("140")
    controller.get_by_role("button", name="Send").click()
    expect(monitor.get_by_test_id("monitor-readout-heart-rate")).to_contain_text(
        "1"
    )  # wobbles, so it won't always be exactly 140


def test_gradual_transition(browser_monitor_controller_pair: tuple[Page, Page]):
    monitor, controller = browser_monitor_controller_pair
    enable_monitors(controller, 'ecg')
    controller.get_by_test_id("controller-heart-rate").fill("200")
    controller.get_by_text("30s").click()
    controller.get_by_role("button", name="Send").click()

    monitor.wait_for_timeout(2000)

    hr_str: str = (
        monitor.get_by_test_id("monitor-readout-heart-rate").text_content() or "0"
    )
    hr_int = int(hr_str)

    # assuming starts at 67, should be 75 by the time two seconds pass
    assert hr_int > 70
    assert hr_int < 100


def test_nibp_toggle_push_state(
    browser_monitor_controller_pair: tuple[Page, Page],
):
    monitor, controller = browser_monitor_controller_pair
    enable_monitors(controller, "nibp")

    nibp_timer_widget = monitor.get_by_test_id("readout-nibp-timer")

    expect(nibp_timer_widget).not_to_be_visible()

    controller.get_by_test_id("controller-nibp-auto").click()

    expect(nibp_timer_widget).to_be_visible()


def test_nibp_button_push_state(
    browser_monitor_controller_pair: tuple[Page, Page],
):
    monitor, controller = browser_monitor_controller_pair
    enable_monitors(controller, "nibp")

    sbp_readout = monitor.get_by_test_id("readout-nibp-sbp-delayed")
    dbp_readout = monitor.get_by_test_id("readout-nibp-dbp-delayed")
    nibp_button = controller.get_by_test_id("controller-nibp-run-now")

    expect(sbp_readout).to_be_visible()
    expect(dbp_readout).to_be_visible()

    nibp_button.click()

    expect(sbp_readout).to_be_visible()
    expect(dbp_readout).not_to_be_visible()


def test_enabling_and_disabling_monitors(
    browser_monitor_controller_pair: tuple[Page, Page],
):
    monitor, controller = browser_monitor_controller_pair

    input = controller.get_by_test_id("controller-enabler-spo2-primary")
    output = monitor.get_by_test_id("monitor-readout-spo2")

    input.set_checked(True)
    controller.get_by_role("button", name="Send").click()
    expect(output).to_have_text(re.compile(r"\d+"))

    input.set_checked(False)
    controller.get_by_role("button", name="Send").click()
    expect(output).to_have_text("--")


def test_controller_checkbox_sync(
    browser_controller: Page,
):

    primary = browser_controller.get_by_test_id("controller-enabler-spo2-primary")
    mirror = browser_controller.get_by_test_id("controller-enabler-spo2-mirror")

    browser_controller.get_by_text("Alive").click()
    primary.set_checked(True)
    browser_controller.get_by_text("Arrested").click()
    expect(mirror).to_be_checked()

    browser_controller.get_by_text("Alive").click()
    primary.set_checked(False)
    browser_controller.get_by_text("Arrested").click()
    expect(mirror).not_to_be_checked()

    browser_controller.get_by_text("Arrested").click()
    mirror.set_checked(True)
    browser_controller.get_by_text("Alive").click()
    expect(primary).to_be_checked()

    browser_controller.get_by_text("Arrested").click()
    mirror.set_checked(False)
    browser_controller.get_by_text("Alive").click()
    expect(primary).not_to_be_checked()


def test_controller_slider_sync(
    browser_controller: Page,
):

    primary = browser_controller.get_by_test_id("controller-heart-rate")
    mirror = browser_controller.get_by_test_id("controller-heart-rate-mirror")

    primary.fill("200")
    expect(mirror).to_have_value("200")

    mirror.fill("100")
    expect(primary).to_have_value("100")


def test_controller_reset(
    browser_controller: Page,
):
    reset_button = browser_controller.get_by_test_id("controller-reset-button")
    hr_slider = browser_controller.get_by_test_id("controller-heart-rate")

    hr_slider.fill("200")
    expect(hr_slider).to_have_value("200")

    # the reset button asks for confirmation; Playwright dismisses dialogs by default
    browser_controller.once("dialog", lambda dialog: dialog.accept())
    reset_button.click()
    expect(hr_slider).not_to_have_value("200")


def test_state_persists_between_refreshes(
    browser_monitor_controller_pair: tuple[Page, Page],
):
    monitor, controller = browser_monitor_controller_pair
    enable_monitors(controller, 'ecg')

    hr_controller = controller.get_by_test_id("controller-heart-rate")
    hr_controller.fill("140")

    # sends to monitor
    controller.get_by_role("button", name="Send").click()
    expect(monitor.get_by_test_id("monitor-readout-heart-rate")).to_contain_text(
        "1"
    )  # wobbles, so it won't always be exactly 140

    # monitor persists after reload
    monitor.reload()
    expect(monitor.get_by_test_id("monitor-readout-heart-rate")).to_contain_text(
        "1"
    )  # wobbles, so it won't always be exactly 140

    # controller persists after reload
    controller.reload()
    expect(hr_controller).to_have_value("140")


def test_controller_cardiac_arrest_modal_works_and_persists_between_refreshes(
    browser_controller: Page,
):
    modebutton_alive = browser_controller.get_by_test_id("button-alive")
    modebutton_arrested = browser_controller.get_by_test_id("button-arrested")
    cpr_button = browser_controller.get_by_test_id("cpr-button")
    send_button = browser_controller.get_by_test_id("send-button")

    expect(modebutton_alive).to_be_checked()

    modebutton_arrested.click()
    expect(modebutton_arrested).to_be_checked()
    expect(cpr_button).to_be_visible()
    send_button.click()

    browser_controller.reload()
    browser_controller.wait_for_timeout(200)
    expect(cpr_button).to_be_visible()

    modebutton_alive.click()
    expect(modebutton_alive).to_be_checked()
    expect(cpr_button).not_to_be_visible()
    send_button.click()

    browser_controller.reload()
    browser_controller.wait_for_timeout(200)
    expect(cpr_button).not_to_be_visible()


# testing js is removed
# sim-value targeting
# nibp animation
# nibp update on controller -> not before cycle -> appears after cycle


def test_monitor_stripes_are_equal_height(browser_monitor: Page):
    for size in ({"width": 1280, "height": 720}, {"width": 390, "height": 844}):
        browser_monitor.set_viewport_size(size)
        browser_monitor.wait_for_timeout(300)
        heights = [
            browser_monitor.locator(f"#{stripe}").bounding_box()["height"]
            for stripe in ("stripe-ecg", "stripe-pleth", "tiles")
        ]
        assert max(heights) - min(heights) <= 2, (size, heights)


def test_pp_shows_pulse_rate_only_when_spo2_enabled(
    browser_monitor_controller_pair: tuple[Page, Page],
):
    monitor, controller = browser_monitor_controller_pair
    pp = monitor.get_by_test_id("monitor-readout-pp")
    expect(pp).to_have_text("--")

    enable_monitors(controller, "spo2")
    expect(pp).to_have_text(re.compile(r"\d+"))


def test_theme_toggle_persists(browser_monitor: Page):
    device = browser_monitor.locator("#device")
    expect(device).to_have_attribute("data-theme", "night")

    browser_monitor.get_by_test_id("theme-toggle").click()
    expect(device).to_have_attribute("data-theme", "day")

    browser_monitor.reload()
    browser_monitor.wait_for_timeout(300)
    expect(browser_monitor.locator("#device")).to_have_attribute("data-theme", "day")


def test_nibd_menu_opens_and_closes(browser_monitor: Page):
    menu = browser_monitor.get_by_test_id("nibd-menu")
    expect(menu).not_to_be_visible()

    browser_monitor.get_by_test_id("softkey-nibd").click()
    expect(menu).to_be_visible()

    browser_monitor.get_by_test_id("nibd-close").click()
    expect(menu).not_to_be_visible()


def test_nibd_menu_shows_dashes_before_first_measurement(browser_monitor: Page):
    browser_monitor.get_by_test_id("softkey-nibd").click()
    expect(browser_monitor.get_by_test_id("nibd-value")).to_have_text("-- / --")
    expect(browser_monitor.get_by_test_id("nibd-last")).to_have_text("--:--")


def test_nibd_menu_start_runs_measurement_and_sets_last_time(
    browser_monitor_controller_pair: tuple[Page, Page],
):
    monitor, controller = browser_monitor_controller_pair
    enable_monitors(controller, "nibp")

    monitor.get_by_test_id("softkey-nibd").click()
    monitor.get_by_test_id("nibd-start").click()

    # a measurement takes about 30 s on the simulated cuff
    expect(monitor.get_by_test_id("nibd-last")).to_have_text(
        re.compile(r"\d\d:\d\d"), timeout=45_000
    )
    expect(monitor.get_by_test_id("nibd-value")).to_have_text(
        re.compile(r"\d+ / \d+")
    )


def test_nibd_auto_key_shows_timer_widget(browser_monitor: Page):
    timer = browser_monitor.get_by_test_id("readout-nibp-timer")
    expect(timer).not_to_be_visible()

    browser_monitor.get_by_test_id("softkey-nibd").click()
    browser_monitor.get_by_test_id("nibd-auto").click()
    browser_monitor.get_by_test_id("nibd-close").click()
    expect(timer).to_be_visible()


def test_service_menu_has_connect_and_sim_code(browser_monitor: Page):
    browser_monitor.locator("#statusbar").click()
    menu = browser_monitor.get_by_test_id("service-menu")
    expect(menu).to_be_visible()
    expect(menu.locator(".simcode")).to_have_text(re.compile(r"[A-Z0-9]{6}"))

    browser_monitor.get_by_test_id("svc-connect").click()
    expect(browser_monitor.locator("#connect-modal")).to_be_visible()


def test_preset_export_then_import_round_trip(
    browser_monitor_controller_pair: tuple[Page, Page], tmp_path
):
    _, controller = browser_monitor_controller_pair
    controller.get_by_test_id("controller-heart-rate").fill("133")
    controller.get_by_test_id("preset-name").fill("Chest pain demo")

    with controller.expect_download() as download_info:
        controller.get_by_test_id("preset-export").click()
    download = download_info.value
    assert download.suggested_filename == "chest-pain-demo.simpreset.json"
    path = tmp_path / download.suggested_filename
    download.save_as(path)

    controller.get_by_test_id("controller-heart-rate").fill("70")
    controller.get_by_test_id("preset-file").set_input_files(path)
    expect(controller.get_by_test_id("preset-status")).to_contain_text("Loaded")
    expect(controller.get_by_test_id("controller-heart-rate")).to_have_value("133")


def test_preset_import_rejects_bad_files(
    browser_monitor_controller_pair: tuple[Page, Page], tmp_path
):
    _, controller = browser_monitor_controller_pair
    status = controller.get_by_test_id("preset-status")
    file_input = controller.get_by_test_id("preset-file")

    garbage = tmp_path / "garbage.json"
    garbage.write_text("not json at all")
    file_input.set_input_files(garbage)
    expect(status).to_contain_text("not valid JSON")

    wrong = tmp_path / "wrong.json"
    wrong.write_text('{"format": "something-else"}')
    file_input.set_input_files(wrong)
    expect(status).to_contain_text("not a scenario preset")

    invalid = tmp_path / "invalid.json"
    invalid.write_text(
        '{"format": "gasnotes-sim-preset", "version": 1, "name": "x", "state": {"heart_rate": 1}}'
    )
    file_input.set_input_files(invalid)
    expect(status).to_contain_text("Invalid value")


def test_log_export_contains_sent_changes(
    browser_monitor_controller_pair: tuple[Page, Page],
):
    _, controller = browser_monitor_controller_pair
    controller.get_by_test_id("controller-heart-rate").fill("151")
    controller.get_by_role("button", name="Send").click()
    controller.wait_for_timeout(500)

    href = controller.get_by_test_id("log-export").get_attribute("href")
    response = controller.request.get(urljoin(BASE_URL, href))
    assert response.ok
    assert "Heart rate" in response.text()
    assert "151" in response.text()


# ---- CPR / defibrillator view -------------------------------------------------


def test_aed_key_enters_cpr_view_and_abbr_leaves_it(
    browser_monitor_controller_pair: tuple[Page, Page],
):
    monitor, _ = browser_monitor_controller_pair
    expect(monitor.get_by_test_id("defib")).not_to_be_visible()
    expect(monitor.get_by_test_id("key-analyse")).to_be_disabled()
    expect(monitor.get_by_test_id("key-shock")).to_be_disabled()

    monitor.get_by_test_id("key-aed").click()
    expect(monitor.get_by_test_id("defib")).to_be_visible()
    expect(monitor.locator("#stripe-capno")).to_be_visible()
    expect(monitor.locator("#stripe-pleth")).not_to_be_visible()
    expect(monitor.get_by_test_id("monitor-readout-etco2")).to_be_visible()
    expect(monitor.get_by_test_id("df-energy")).to_have_text("200")
    expect(monitor.get_by_test_id("df-message")).to_have_text("HLW durchführen")
    expect(monitor.get_by_test_id("key-analyse")).to_be_enabled()

    monitor.get_by_test_id("softkey-cpr-exit").click()
    expect(monitor.get_by_test_id("defib")).not_to_be_visible()
    expect(monitor.locator("#stripe-pleth")).to_be_visible()


def test_cpr_analyse_then_shock_counts_and_controller_mirrors_it(
    browser_monitor_controller_pair: tuple[Page, Page],
):
    monitor, controller = browser_monitor_controller_pair
    monitor.get_by_test_id("key-aed").click()
    monitor.get_by_test_id("key-analyse").click()
    expect(monitor.get_by_test_id("df-message")).to_have_text("Analysiere...")
    expect(monitor.get_by_test_id("key-shock")).to_be_disabled()
    # default rhythm is sinus: no shock advised
    expect(monitor.get_by_test_id("df-message")).to_have_text(
        "Kein Schock empfohlen", timeout=7000
    )

    monitor.get_by_test_id("softkey-energy-up").click()
    expect(monitor.get_by_test_id("df-energy")).to_have_text("300")
    monitor.get_by_test_id("key-shock").click()
    expect(monitor.get_by_test_id("df-shocks")).to_have_text("1")
    expect(monitor.get_by_test_id("df-message")).to_have_text("Schock abgegeben")
    expect(monitor.get_by_test_id("df-last")).not_to_have_text("--:--")

    expect(controller.get_by_test_id("cpr-status")).to_have_text("Active on monitor")
    expect(controller.get_by_test_id("cpr-shocks")).to_have_text("1")


def test_cpr_view_is_shared_survives_reload_and_controller_can_reset(
    browser_monitor_controller_pair: tuple[Page, Page],
):
    monitor, controller = browser_monitor_controller_pair
    monitor.get_by_test_id("key-aed").click()
    monitor.get_by_test_id("key-shock").click()

    second = monitor.context.new_page()
    second.goto(monitor.url)
    expect(second.get_by_test_id("defib")).to_be_visible()
    expect(second.get_by_test_id("df-shocks")).to_have_text("1")
    monitor.reload()
    expect(monitor.get_by_test_id("defib")).to_be_visible()

    controller.get_by_test_id("cpr-reset").click()
    expect(monitor.get_by_test_id("defib")).not_to_be_visible()
    expect(second.get_by_test_id("defib")).not_to_be_visible()
    expect(controller.get_by_test_id("cpr-status")).to_have_text("Not active")


def test_facilitator_send_does_not_touch_cpr_state(
    browser_monitor_controller_pair: tuple[Page, Page],
):
    monitor, controller = browser_monitor_controller_pair
    monitor.get_by_test_id("key-aed").click()
    monitor.get_by_test_id("key-shock").click()
    controller.get_by_test_id("controller-heart-rate").fill("120")
    controller.get_by_role("button", name="Send").click()
    controller.wait_for_timeout(500)
    expect(monitor.get_by_test_id("df-shocks")).to_have_text("1")
    expect(monitor.get_by_test_id("defib")).to_be_visible()


# ---- 12-lead ECG view ---------------------------------------------------------


def test_r_ekg_key_opens_twelve_leads_and_abbr_closes(
    browser_monitor_controller_pair: tuple[Page, Page],
):
    monitor, _ = browser_monitor_controller_pair
    expect(monitor.get_by_test_id("ecg12")).not_to_be_visible()
    monitor.get_by_test_id("softkey-r-ekg").click()
    expect(monitor.get_by_test_id("ecg12")).to_be_visible()
    names = monitor.locator("#ecg12 .lead-name").all_inner_texts()
    assert names == ["I", "II", "III", "aVR", "aVL", "aVF", "V1", "V2", "V3", "V4", "V5", "V6"]
    expect(monitor.locator("#stripe-pleth")).not_to_be_visible()
    expect(monitor.get_by_test_id("ecg12-state")).to_have_text("Bereit für R-EKG")

    monitor.get_by_test_id("softkey-ecg12-exit").click()
    expect(monitor.get_by_test_id("ecg12")).not_to_be_visible()
    expect(monitor.locator("#stripe-pleth")).to_be_visible()


def test_leads_attached_toggle_changes_the_status_text(
    browser_monitor_controller_pair: tuple[Page, Page],
):
    monitor, controller = browser_monitor_controller_pair
    monitor.get_by_test_id("softkey-r-ekg").click()
    controller.get_by_test_id("controller-leads-attached").check(force=True)
    controller.get_by_role("button", name="Send").click()
    expect(monitor.get_by_test_id("ecg12-state")).to_have_text("Vorschau...")
    controller.get_by_test_id("controller-leads-attached").uncheck(force=True)
    controller.get_by_role("button", name="Send").click()
    expect(monitor.get_by_test_id("ecg12-state")).to_have_text("Bereit für R-EKG")


def test_ecg12_amplitude_keys_and_inactive_start(
    browser_monitor_controller_pair: tuple[Page, Page],
):
    monitor, _ = browser_monitor_controller_pair
    monitor.get_by_test_id("softkey-r-ekg").click()
    expect(monitor.get_by_test_id("softkey-start")).to_be_disabled()
    monitor.get_by_test_id("softkey-ampl-up").click()
    expect(monitor.get_by_test_id("ecg12-ampl")).to_have_text("20 mm/mV")
    monitor.get_by_test_id("softkey-ampl-down").click()
    monitor.get_by_test_id("softkey-ampl-down").click()
    expect(monitor.get_by_test_id("ecg12-ampl")).to_have_text("5 mm/mV")


def test_cpr_keys_are_large(browser_monitor_controller_pair: tuple[Page, Page]):
    monitor, _ = browser_monitor_controller_pair
    for key in ("key-aed", "key-analyse", "key-shock"):
        box = monitor.get_by_test_id(key).bounding_box()
        assert box["height"] >= 44 and box["width"] >= 44, key
