"""Login and registration."""
from __future__ import annotations

from typing import Literal
from urllib.parse import quote

from playwright.sync_api import Locator, Page

from tests.pages.base import BasePage
from tests.support.recorder import action

RegisterField = Literal["name", "email", "password"]


class LoginPage(BasePage):
    def __init__(self, page: Page) -> None:
        super().__init__(page)
        self.email = page.get_by_label("Email")
        self.password = page.get_by_label("Password")
        self.submit = page.get_by_role("button", name="Log in")
        self.error = page.get_by_test_id("login-error")

    @action("Open the login page")
    def goto(self, next_path: str | None = None) -> None:
        self.page.goto(f"/login?next={quote(next_path, safe='')}" if next_path else "/login")

    @action("Log in as {email}")
    def login(self, email: str, password: str) -> None:
        self.email.fill(email)
        self.password.fill(password)
        self.submit.click()


class RegisterPage(BasePage):
    def __init__(self, page: Page) -> None:
        super().__init__(page)
        self.fields: dict[RegisterField, Locator] = {
            "name": page.get_by_label("Full name"),
            "email": page.get_by_label("Email"),
            "password": page.get_by_label("Password"),
        }
        self.submit = page.get_by_role("button", name="Create account")

    @action("Open the registration page")
    def goto(self) -> None:
        self.page.goto("/register")

    def field_error(self, field: RegisterField) -> Locator:
        return self.page.locator(f"#{field}-error")

    @action("Register {email}")
    def register(self, name: str, email: str, password: str) -> None:
        self.fields["name"].fill(name)
        self.fields["email"].fill(email)
        self.fields["password"].fill(password)
        self.submit.click()
