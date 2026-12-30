"""Fixtures.

Each test gets its own freshly registered customer, so tests are independent, run in
parallel and never depend on another test's leftovers. Page objects bind to the same page as
``authed_page``; request that fixture to start signed in.
"""
from __future__ import annotations

import sys
from collections.abc import Iterator

import httpx
import pytest
from playwright.sync_api import Page

from tests import pages
from tests.api_client import Customer, ShopApi
from tests.data.shop import new_identity
from tests.schemas import Auth
from tests.support import settings
from tests.support.checks import failure
from tests.support.visual import Snapshots

pytest_plugins = ["tests.verity_plugin", "tests.support.browser"]


@pytest.fixture(autouse=True)
def project(request: pytest.FixtureRequest) -> str:
    """The project (api, chromium, mobile, ...) this run of the test belongs to."""
    return request.param


@pytest.fixture(scope="session")
def base_url() -> str:
    return settings.base_url()


@pytest.fixture
def http(base_url: str) -> Iterator[httpx.Client]:
    """A cookie-isolated HTTP client for requests that need no browser."""
    with httpx.Client(base_url=base_url, timeout=15, follow_redirects=True) as client:
        yield client


@pytest.fixture
def api(http: httpx.Client) -> ShopApi:
    return ShopApi(http)


@pytest.fixture
def customer(api: ShopApi) -> Customer:
    identity = new_identity()
    response = api.register(identity.name, identity.email, identity.password)
    if response.status_code != 201:
        raise failure("customer registration", expected=201, received=response.status_code)
    return Customer(identity, api.with_token(Auth.model_validate(response.json()).token))


@pytest.fixture
def authed_page(page: Page, customer: Customer) -> Page:
    """A page already signed in as ``customer`` (through the form endpoint, no UI clicks)."""
    form = {"email": customer.identity.email, "password": customer.identity.password, "next": "/"}
    response = page.request.post("/login", form=form)
    if not response.ok:
        raise failure("form login", expected="a 2xx status", received=response.status)
    return page


@pytest.fixture
def login_page(page: Page) -> pages.LoginPage:
    return pages.LoginPage(page)


@pytest.fixture
def register_page(page: Page) -> pages.RegisterPage:
    return pages.RegisterPage(page)


@pytest.fixture
def catalog(page: Page) -> pages.CatalogPage:
    return pages.CatalogPage(page)


@pytest.fixture
def product_page(page: Page) -> pages.ProductPage:
    return pages.ProductPage(page)


@pytest.fixture
def cart(page: Page) -> pages.CartPage:
    return pages.CartPage(page)


@pytest.fixture
def checkout(page: Page) -> pages.CheckoutPage:
    return pages.CheckoutPage(page)


@pytest.fixture
def confirmation(page: Page) -> pages.ConfirmationPage:
    return pages.ConfirmationPage(page)


@pytest.fixture
def orders(page: Page) -> pages.OrdersPage:
    return pages.OrdersPage(page)


@pytest.fixture
def snapshot(project: str, pytestconfig: pytest.Config) -> Snapshots:
    """Visual baselines of this platform and project."""
    directory = settings.SPECS_DIR / "__snapshots__" / sys.platform / project
    return Snapshots(directory, update=pytestconfig.getoption("update_snapshots"))
