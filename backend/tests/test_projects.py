import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def no_live_github(monkeypatch):
    # Keep project fixture tests offline even when a local .env has a token.
    monkeypatch.setattr(settings, "GITHUB_TOKEN", "")


def test_list_projects_returns_200_and_summaries():
    res = client.get("/api/projects")
    assert res.status_code == 200
    data = res.json()
    assert isinstance(data, list)
    slugs = [p["slug"] for p in data]
    assert len(data) == 2
    assert set(slugs) == {"eMSME", "colorgame"}
    assert slugs[0] == "eMSME"  # curated showcase order
    for p in data:
        assert "title" in p
        assert "tagline" in p
        assert "tags" in p
        assert "github_url" in p
        assert "stars" in p
        assert "forks" in p


def test_get_colorgame_project_detail():
    res = client.get("/api/projects/colorgame")
    assert res.status_code == 200
    data = res.json()
    assert data["slug"] == "colorgame"
    assert data["title"] == "ColorGame"
    assert "architecture_overview" in data
    assert "React 19" in data["tags"]
    assert len(data["components"]) > 0
    assert len(data["challenges"]) > 0
    assert len(data["tech_rationale"]) > 0
    assert len(data["metrics"]) > 0
    assert any(m["label"] == "Max Multiplier" for m in data["metrics"])
    assert len(data["simulated_steps"]) > 0


def test_get_eMSME_project_detail():
    res = client.get("/api/projects/eMSME")
    assert res.status_code == 200
    data = res.json()
    assert data["slug"] == "eMSME"
    assert data["title"] == "eMSME"
    assert "Python" in data["tags"]
    assert len(data["components"]) > 0
    assert len(data["challenges"]) > 0
    assert len(data["metrics"]) > 0
    assert any(m["label"] == "AI Accuracy" for m in data["metrics"])
    assert len(data["simulated_steps"]) > 0


def test_get_project_unknown_slug_returns_404():
    res = client.get("/api/projects/non-existent-project")
    assert res.status_code == 404
    data = res.json()
    assert "not found" in data["detail"].lower()


@pytest.mark.asyncio
async def test_catalog_enriches_project_meta_through_shared_transport(monkeypatch):
    from app.core.cache import clear_cache
    from app.core.github_transport import GitHubTransport
    from app.services.project_service import ProjectService
    from tests.fakes import FakeClient, FakeResponse

    clear_cache()
    monkeypatch.setattr(settings, "GITHUB_TOKEN", "test-token")

    def route(url, params):
        return FakeResponse(
            200,
            {
                "stargazers_count": 42 if url.endswith("/eMSME") else 7,
                "forks_count": 3,
                "language": "Python",
                "pushed_at": "2026-12-01T00:00:00Z",
            },
        )

    fake = FakeClient(get_route=route)
    service = ProjectService(transport_factory=lambda: GitHubTransport(client=fake))

    summaries = await service.get_all_projects_with_meta()

    assert summaries[0].slug == "eMSME"
    assert summaries[0].stars == 42
    assert summaries[1].stars == 7
    assert fake.requests[0]["headers"]["Authorization"] == "Bearer test-token"


@pytest.mark.asyncio
async def test_catalog_caches_defaults_when_repo_meta_upstream_fails(monkeypatch):
    from app.core.cache import clear_cache, get_cached
    from app.core.github_transport import GitHubTransport
    from app.services.project_service import ProjectService
    from tests.fakes import FakeClient, FakeResponse

    clear_cache()
    monkeypatch.setattr(settings, "GITHUB_TOKEN", "test-token")

    def route(url, params):
        if url.endswith("/eMSME"):
            return FakeResponse(500, {"message": "boom"})
        return FakeResponse(
            200,
            {
                "stargazers_count": 7,
                "forks_count": 1,
                "language": "JavaScript",
                "pushed_at": "2026-12-01T00:00:00Z",
            },
        )

    fake = FakeClient(get_route=route)
    service = ProjectService(transport_factory=lambda: GitHubTransport(client=fake))

    summaries = await service.get_all_projects_with_meta()
    assert summaries[0].slug == "eMSME"
    assert summaries[0].stars == 0
    assert summaries[1].stars == 7
    assert get_cached("repo_meta_eMSME") == {"stars": 0, "forks": 0, "language": None, "pushed_at": None}

    calls_after_first = len(fake.requests)
    await service.get_all_projects_with_meta()
    assert len(fake.requests) == calls_after_first

    assert await service.get_project_by_slug_with_meta("missing") is None
