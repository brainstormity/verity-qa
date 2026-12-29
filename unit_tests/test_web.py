"""Pages, the JSON API, CSRF protection, authentication and artefact serving."""

import json
import re

import httpx
import pytest
from fastapi.testclient import TestClient

from verity.config import Config
from verity.defects import NewDefect
from verity.services import Dashboard
from verity.shop import ShopClient
from verity.web import create_app

PAGES = (
    "/",
    "/requirements",
    "/test-cases",
    "/test-cases/TC-030",
    "/runs",
    "/defects",
    "/defects?view=table",
    "/defects/1",
    "/reports",
    "/ai",
    "/faults",
    "/settings",
)


class FakeShop:
    """The health and fault-injection endpoints of the application under test."""

    def __init__(self) -> None:
        self.enabled = {"cart-total-rounding": True}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.method == "PUT":
            self.enabled[request.url.path.rsplit("/", 1)[1]] = json.loads(request.content)["enabled"]
        faults = [
            {
                "id": i,
                "title": "Line totals drop the cents",
                "description": "d",
                "area": "Cart",
                "breaks": "US-04",
                "detectedBy": ["TC-030"],
                "enabled": on,
            }
            for i, on in self.enabled.items()
        ]
        return httpx.Response(200, json={"status": "ok", "faults": faults})


def make_dashboard(tmp_path, shop: FakeShop, **config) -> Dashboard:
    client = ShopClient("http://shop.test", transport=httpx.MockTransport(shop))
    return Dashboard(Config(data_dir=tmp_path, **config), shop=client)


@pytest.fixture(autouse=True)
def no_ai(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)


@pytest.fixture
def shop():
    return FakeShop()


@pytest.fixture
def dashboard(tmp_path, shop):
    app = make_dashboard(tmp_path, shop)
    app.log_defect(NewDefect(title="Totals wrong <b>", severity="S1", test_case_id="TC-030", story_id="US-04"))
    yield app
    app.db.close()


@pytest.fixture
def client(dashboard):
    return TestClient(create_app(dashboard))


def token(client: TestClient) -> str:
    return re.search(r'name="csrf_token" value="([^"]+)"', client.get("/defects").text)[1]


@pytest.mark.parametrize("path", PAGES)
def test_every_page_renders(client, path):
    response = client.get(path)
    assert response.status_code == 200
    assert "App under test" in response.text
    assert "<b>" not in response.text, "user content is escaped"


def test_unknown_pages_and_records_are_404(client):
    assert client.get("/nope").status_code == 404
    assert client.get("/defects/99").status_code == 404
    assert client.get("/api/defects/99").json() == {"error": "Defect not found"}


def test_form_posts_need_the_token_and_redirect_with_a_notification(client):
    assert client.post("/defects/1", data={"status": "Open"}).status_code == 403
    client.get("/defects")
    assert client.post("/defects/1", data={"status": "Open", "csrf_token": "forged"}).status_code == 403

    response = client.post("/defects/1", data={"status": "Open", "csrf_token": token(client)}, follow_redirects=False)
    assert (response.status_code, response.headers["location"]) == (303, "/defects/1")
    assert "Moved to Open" in client.get("/defects/1").text
    assert "Moved to Open</div>" not in client.get("/defects/1").text, "the notification is shown once"


def test_a_refused_action_returns_to_the_form_with_the_reason(client):
    response = client.post(
        "/defects/1",
        data={"status": "Closed", "csrf_token": token(client)},
        headers={"Referer": "http://testserver/defects/1"},
    )
    assert response.url.path == "/defects/1"
    assert "Cannot move DEF-001 from New to Closed" in response.text


def test_api_writes_need_the_custom_header(client):
    body = {"title": "From the API"}
    assert client.post("/api/defects", json=body).status_code == 403
    assert client.post("/api/defects", json=body, headers={"X-Verity": "1"}).json() == {"id": 2}
    assert client.post("/api/defects", json={}, headers={"X-Verity": "1"}).status_code == 400


def test_shipping_a_fix_switches_the_fault_off_and_moves_its_defects_to_fixed(client, dashboard, shop):
    dashboard.db.run("""UPDATE defects SET faults = '["cart-total-rounding"]' WHERE id = 1""")
    result = client.post("/api/faults/cart-total-rounding/ship-fix", headers={"X-Verity": "1"}).json()
    assert result["fixed"] == ["DEF-001"]
    assert shop.enabled == {"cart-total-rounding": False}
    assert client.get("/api/defects/1").json()["status"] == "Fixed"


def test_manual_result_and_draft_review(client, dashboard):
    csrf = token(client)
    client.post(
        "/test-cases/TC-030/manual-result", data={"status": "blocked", "notes": "no device", "csrf_token": csrf}
    )
    assert client.get("/api/test-cases/TC-030").json()["latest"]["status"] == "blocked"

    response = client.post("/requirements/US-04/generate-tests", data={"csrf_token": csrf})
    assert "draft test case(s) created (rule-based)" in response.text
    draft = next(c for c in client.get("/api/test-cases").json() if c["status"] == "draft")
    spec = client.post(f"/test-cases/{draft['id']}/generate-spec", data={"csrf_token": csrf})
    assert "pytest.skip(" in spec.text
    client.post(f"/test-cases/{draft['id']}/approve", data={"csrf_token": csrf})
    assert client.get(f"/api/test-cases/{draft['id']}").json()["status"] == "active"


def test_the_password_protects_everything(tmp_path, shop):
    dashboard = make_dashboard(tmp_path, shop, password="s3cret")
    client = TestClient(create_app(dashboard))
    for path in ("/", "/api/meta", "/static/app.js"):
        assert client.get(path).status_code == 401
    assert client.get("/", auth=("anyone", "wrong")).status_code == 401
    assert client.get("/", auth=("anyone", "s3cret")).status_code == 200
    dashboard.db.close()


def test_only_artefact_folders_are_served(client, dashboard, tmp_path):
    data = dashboard.config.data_dir
    (data / "runs" / "1" / "html").mkdir(parents=True)
    (data / "runs" / "1" / "html" / "index.html").write_text("report")
    (data / "evidence" / "page.html").write_text("<script>alert(1)</script>")

    assert client.get("/files/runs/1/html/index.html").text == "report"
    assert client.get("/files/evidence/page.html").headers["content-security-policy"] == "sandbox"
    for path in ("verity.db", "runs/%2e%2e/verity.db", "runs/..%2fverity.db", "%2fetc%2fpasswd", "runs/missing.png"):
        assert client.get(f"/files/{path}").status_code == 404, path
