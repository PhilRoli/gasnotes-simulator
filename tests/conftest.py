import os
from urllib.parse import urljoin

import pytest
from flask import Flask
from flask.testing import FlaskClient
from playwright.sync_api import BrowserContext, Page

from app.sim import make_app

BASE_URL: str = os.environ.get("SIM_TEST_SERVER_ADDR", "http://127.0.0.1:8609")


@pytest.fixture(scope="session")
def test_app(tmp_path_factory) -> Flask:
    store = tmp_path_factory.mktemp("sim_rooms")
    return make_app(
        {
            "RATELIMIT_ENABLED": False,
            "SIM_ROOM_STORE": str(store),
            "SIM_CPR_ANALYSE_SECONDS": 0.05,
        }
    )


@pytest.fixture(scope="session")
def test_client(test_app: Flask) -> FlaskClient:
    test_client: FlaskClient = test_app.test_client()
    return test_client


@pytest.fixture(scope="session")
def test_app_ratelimited(tmp_path_factory) -> Flask:
    store = tmp_path_factory.mktemp("sim_rooms_ratelimited")
    return make_app({"RATELIMIT_ENABLED": True, "SIM_ROOM_STORE": str(store)})


@pytest.fixture(scope="session")
def test_client_ratelimited(test_app_ratelimited: Flask) -> FlaskClient:
    return test_app_ratelimited.test_client()


@pytest.fixture(scope="function")
def browser_controller(page: Page):
    page.goto(urljoin(BASE_URL, "new"))
    page.get_by_role("link", name="Switch to Controller").click()
    page.wait_for_timeout(200)
    return page


@pytest.fixture(scope="function")
def browser_monitor(page: Page):
    page.goto(urljoin(BASE_URL, "new"))
    page.get_by_role("button", name="Open Simulation").click()
    page.wait_for_timeout(200)
    return page


@pytest.fixture(scope="function")
def browser_monitor_controller_pair(context: BrowserContext) -> tuple[Page, Page]:
    monitor_page = context.new_page()
    monitor_page.goto(urljoin(BASE_URL, "new"))
    monitor_page.get_by_role("button", name="Open Simulation").click()
    monitor_page.wait_for_timeout(200)

    controller_page = context.new_page()
    controller_page.goto(monitor_page.url.replace("/monitor", "/controller"))
    controller_page.wait_for_timeout(200)

    return monitor_page, controller_page


def enable_monitors(controller: Page, *names: str) -> None:
    """Switch on the given monitors (ecg, spo2, nibp) on a controller page and send."""
    for name in names:
        controller.get_by_test_id(f"controller-enabler-{name}-primary").set_checked(True)
    controller.get_by_role("button", name="Send").click()
