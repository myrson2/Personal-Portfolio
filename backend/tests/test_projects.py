import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.cache import clear_cache
from app.core.config import settings
from app.core.github_transport import GitHubTransport
from app.main import app
from app.services import project_service
from tests.fakes import FakeClient, FakeResponse

client = TestClient(app)


def repo(name, stars=0, pushed="2026-01-01T00:00:00Z", owner="myrson2", **extra):
    return {
        "name": name,
        "owner": {"login": owner},
        "private": False,
        "fork": False,
        "archived": False,
        "stargazers_count": stars,
        "pushed_at": pushed,
        "language": "Python",
        "description": f"{name} desc",
        "html_url": f"https://github.com/{owner}/{name}",
        "size": 999,  # extra GitHub fields must not leak into the response
        **extra,
    }


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    clear_cache()
    monkeypatch.setattr(settings, "GITHUB_TOKEN", "")
    monkeypatch.setattr(settings, "GITHUB_USERNAME", "myrson2")
    monkeypatch.setattr(settings, "PROJECTS_SNAPSHOT_PATH", str(tmp_path / "snap.json"))
    yield
    clear_cache()


def mock_github(monkeypatch, handler):
    """Route projects GitHub calls through the shared adapter seam (FakeClient)."""
    fake_client = FakeClient(get_route=handler)
    monkeypatch.setattr(settings, "GITHUB_TOKEN", "test-token")
    monkeypatch.setattr(
        project_service,
        "transport_factory",
        lambda: GitHubTransport(client=fake_client, timeout=project_service.PROJECTS_TIMEOUT_SECONDS),
    )
    return fake_client

def mock_github(monkeypatch, handler):
    transport = httpx.MockTransport(handler)
    real = httpx.AsyncClient

def test_no_token_without_snapshot_returns_empty_fixture():
    res = client.get("/api/projects")
    assert res.status_code == 200
    assert res.json()["projects"] == []
    assert res.json()["is_mock"] is True
    assert res.json()["source"] == "fixture"


def test_live_fetch_filters_sorts_limits_and_writes_snapshot(monkeypatch, tmp_path):
    repos = [
        repo("a", stars=1),
        repo("b", stars=5),
        repo("c", stars=5, pushed="2026-06-01T00:00:00Z"),  # tie with b, newer push wins
        repo("d", stars=3, language=None),
        repo("e", stars=2),
        repo("f", stars=0),
        repo("forked", stars=99, fork=True),
        repo("secret", stars=99, private=True),
        repo("old", stars=99, archived=True),
        repo("theirs", stars=99, owner="someone-else"),
    ]

    def handler(url, params):
        return FakeResponse(200, repos)

    fake_client = mock_github(monkeypatch, handler)
    res = client.get("/api/projects")
    body = res.json()

    assert len(fake_client.requests) == 1
    seen = fake_client.requests[0]
    assert seen["url"].endswith("/user/repos")
    assert seen["params"]["affiliation"] == "owner"
    assert seen["params"]["visibility"] == "all"
    assert seen["headers"]["Authorization"] == "Bearer test-token"
    assert body["is_mock"] is False and body["source"] == "live"
    assert [p["name"] for p in body["projects"]] == ["c", "b", "d", "e", "a"]
    assert set(body["projects"][0]) == {"name", "language", "description", "html_url"}
    assert body["projects"][2]["language"] is None  # null passes through, never guessed
    snap = json.loads((tmp_path / "snap.json").read_text())
    assert [p["name"] for p in snap] == ["c", "b", "d", "e", "a"]


def test_live_fetch_follows_pagination(monkeypatch):
    # Page 1 is full (100 repos) so the service must request page 2.
    page1 = [repo(f"p1-{i}", stars=0) for i in range(100)]
    page2 = [repo("top", stars=50)]
    pages = []

    def handler(url, params):
        page = int(params["page"])
        pages.append(page)
        return FakeResponse(200, page1 if page == 1 else page2)

    mock_github(monkeypatch, handler)
    body = client.get("/api/projects").json()
    assert pages == [1, 2]
    assert body["source"] == "live"
    assert body["projects"][0]["name"] == "top"
    assert len(body["projects"]) == 5


def test_failure_on_second_page_serves_fallback(monkeypatch):
    def handler(url, params):
        if params["page"] == 1:
            return FakeResponse(200, [repo(f"r{i}") for i in range(100)])
        return FakeResponse(429, {"message": "rate limited"})

    mock_github(monkeypatch, handler)
    body = client.get("/api/projects").json()
    assert body["source"] == "fixture" and body["is_mock"] is True


@pytest.mark.parametrize("status", [401, 403, 429, 500])
def test_upstream_error_serves_snapshot(monkeypatch, tmp_path, status):
    (tmp_path / "snap.json").write_text(json.dumps([
        {"name": "eMSME", "language": "Python", "description": None,
         "html_url": "https://github.com/myrson2/eMSME"}
    ]))
    mock_github(monkeypatch, lambda url, params: FakeResponse(status, {"message": "nope"}))
    body = client.get("/api/projects").json()
    assert body["source"] == "snapshot" and body["is_mock"] is True
    assert body["projects"][0]["name"] == "eMSME"


def test_timeout_without_snapshot_serves_fixture(monkeypatch):
    def handler(url, params):
        raise httpx.ConnectTimeout("timed out", request=httpx.Request("GET", url))

    mock_github(monkeypatch, handler)
    body = client.get("/api/projects").json()
    assert body["source"] == "fixture" and body["projects"] == []


def test_corrupt_snapshot_falls_back_to_fixture(tmp_path):
    (tmp_path / "snap.json").write_text("{not json")
    body = client.get("/api/projects").json()
    assert body["source"] == "fixture"


def test_owner_mismatch_does_not_overwrite_snapshot(monkeypatch, tmp_path):
    snapshot = [{
        "name": "kept",
        "language": "Python",
        "description": "keep",
        "html_url": "https://github.com/myrson2/kept",
    }]
    (tmp_path / "snap.json").write_text(json.dumps(snapshot))

    mock_github(monkeypatch, lambda url, params: FakeResponse(200, [repo("theirs", owner="someone-else")]))

    body = client.get("/api/projects").json()

    assert body["source"] == "snapshot"
    assert body["is_mock"] is True
    assert [p["name"] for p in body["projects"]] == ["kept"]
    assert json.loads((tmp_path / "snap.json").read_text()) == snapshot


def test_zero_owned_repos_live_success_writes_empty_snapshot(monkeypatch, tmp_path):
    (tmp_path / "snap.json").write_text(json.dumps([{
        "name": "stale",
        "language": "Python",
        "description": "old",
        "html_url": "https://github.com/myrson2/stale",
    }]))

    mock_github(monkeypatch, lambda url, params: FakeResponse(200, []))

    body = client.get("/api/projects").json()

    assert body["source"] == "live"
    assert body["is_mock"] is False
    assert body["projects"] == []
    assert json.loads((tmp_path / "snap.json").read_text()) == []


def test_detail_endpoint_removed():
    assert client.get("/api/projects/eMSME").status_code == 404
