"""Accounts: login, registration, logout."""
from __future__ import annotations

import re

import pytest
from playwright.sync_api import Page, expect

from tests.data.shop import DEMO_CUSTOMER, DEMO_LOCKED, new_identity
from tests.pages import CatalogPage, LoginPage, RegisterPage
from tests.pages.accounts import RegisterField
from tests.support.recorder import step


@pytest.mark.tags("US-01")
class TestAccounts:
    """Accounts"""

    @pytest.mark.tags("TC-001", "smoke", "mobile", "P1")
    def test_valid_login(self, login_page: LoginPage, page: Page) -> None:
        """log in with valid credentials"""
        with step("open the login page"):
            login_page.goto()
        with step("submit valid credentials"):
            login_page.login(DEMO_CUSTOMER.email, DEMO_CUSTOMER.password)
        with step("greeted by name on the catalog"):
            expect(page).to_have_url("/")
            expect(login_page.greeting).to_have_text(f"Hi, {DEMO_CUSTOMER.first_name}")
            expect(login_page.flash).to_contain_text("Welcome back")

    @pytest.mark.tags("TC-002", "P1")
    def test_wrong_password(self, login_page: LoginPage, page: Page) -> None:
        """login rejects a wrong password"""
        login_page.goto()
        login_page.login(DEMO_CUSTOMER.email, "wrong-password-1")
        expect(login_page.error).to_have_text("Invalid email or password.")
        expect(page).to_have_url(re.compile(r"/login"))
        expect(login_page.greeting).to_be_hidden()

    @pytest.mark.tags("TC-003", "P2")
    def test_locked_account(self, login_page: LoginPage) -> None:
        """a locked account cannot log in"""
        login_page.goto()
        login_page.login(DEMO_LOCKED.email, DEMO_LOCKED.password)
        expect(login_page.error).to_have_text("This account is locked. Contact support.")

    @pytest.mark.tags("TC-004", "P1")
    def test_register(self, register_page: RegisterPage, page: Page) -> None:
        """register a new account"""
        user = new_identity("reg")
        register_page.goto()
        register_page.register(user.name, user.email, user.password)
        expect(page).to_have_url("/")
        expect(register_page.flash).to_have_text("Your account is ready.")
        expect(register_page.greeting).to_have_text("Hi, Test")

    @pytest.mark.tags("TC-005", "P2")
    @pytest.mark.parametrize(
        ("why", "name", "email", "password", "field"),
        [
            pytest.param("short password", "Sam Short", "ok@example.com", "abc12", "password", id="short-password"),
            pytest.param(
                "password without a number", "Nina Number", "ok@example.com", "abcdefghij", "password", id="no-number"
            ),
            pytest.param("malformed email", "Ed Email", "not-an-email", "Secret123", "email", id="bad-email"),
            pytest.param("empty name", "", "ok@example.com", "Secret123", "name", id="empty-name"),
        ],
    )
    def test_invalid_registration(
        self, register_page: RegisterPage, why: str, name: str, email: str, password: str, field: RegisterField
    ) -> None:
        """registration rejects {why}"""
        register_page.goto()
        register_page.register(name, email, password)
        expect(register_page.field_error(field)).to_be_visible()
        expect(register_page.fields[field]).to_have_attribute("aria-invalid", "true")
        expect(register_page.greeting).to_be_hidden()

    @pytest.mark.tags("TC-006", "P2")
    @pytest.mark.usefixtures("authed_page")
    def test_logout(self, catalog: CatalogPage, page: Page) -> None:
        """logging out ends the session"""
        catalog.goto()
        expect(catalog.greeting).to_be_visible()
        catalog.log_out()
        expect(catalog.flash).to_have_text("You have been logged out.")
        page.goto("/cart")
        expect(page).to_have_url(re.compile(r"/login\?next=%2Fcart"))
