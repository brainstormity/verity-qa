"""Basic security checks: escaping, access control, redirects, headers."""
from __future__ import annotations

from urllib.parse import quote

import httpx
import pytest
from playwright.sync_api import Dialog, Page, expect

from tests.data.shop import DEMO_CUSTOMER
from tests.pages import CatalogPage, LoginPage


@pytest.mark.tags("US-11", "security")
class TestSecurityBasics:
    """Security basics"""

    @pytest.mark.tags("TC-100", "P1")
    def test_search_is_escaped(self, catalog: CatalogPage, page: Page) -> None:
        """search input is HTML-escaped"""
        payload = '<img src=x onerror="window.__xss=1">'
        dialogs: list[str] = []

        def dismiss(dialog: Dialog) -> None:
            dialogs.append(dialog.message)
            dialog.dismiss()

        page.on("dialog", dismiss)
        catalog.goto(f"?q={quote(payload, safe='')}")
        expect(catalog.empty_state).to_contain_text(payload)
        assert page.evaluate("() => window.__xss") is None
        expect(page.locator("main img")).to_have_count(0)
        assert dialogs == []

    @pytest.mark.tags("TC-101", "P1")
    @pytest.mark.parametrize("path", ["/cart", "/checkout", "/orders"], ids=["cart", "checkout", "orders"])
    def test_protected_page(self, page: Page, path: str) -> None:
        """{path} requires login"""
        page.goto(path)
        expect(page).to_have_url(f"/login?next={quote(path, safe='')}")

    @pytest.mark.tags("TC-102", "P2")
    def test_no_external_redirect(self, login_page: LoginPage, page: Page) -> None:
        """login does not follow external redirects"""
        login_page.goto("//evil.example/phish")
        login_page.login(DEMO_CUSTOMER.email, DEMO_CUSTOMER.password)
        expect(page).to_have_url("/")

    @pytest.mark.tags("TC-103", "P3")
    def test_security_headers(self, http: httpx.Client) -> None:
        """security headers are present"""
        for url in ("/", "/api/products"):
            headers = http.get(url).headers
            assert headers.get("x-content-type-options") == "nosniff", url
            assert headers.get("x-powered-by") is None, url
