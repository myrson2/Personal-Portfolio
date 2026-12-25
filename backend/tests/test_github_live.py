import asyncio

import httpx
import pytest
import httpx

from app.core.cache import clear_cache
from app.core.config import settings
from app.models.github import GitHubOverviewResponse
from app.services import github_service
from app.services.github_service import (
    GitHubService,
    _fetch_user,
    _fetch_annual_commits,
)


@pytest.fixture(autouse=True)
def clean_cache_fixture():
    clear_cache()
    yield
    clear_cache()


@pytest.mark.asyncio
async def test_live_overview_fetches_public_repos_and_annual_commits(monkeypatch):
    monkeypatch.setattr(settings, "GITHUB_TOKEN", "test-token")
    monkeypatch.setattr(settings, "GITHUB_USERNAME", "myrson2")

    async def fake_user(client, username, headers):
        return {
            "login": username,
            "name": "Jose Myrson O. Beros",
            "bio": "Software and AI Engineer",
            "avatar_url": "https://avatars.githubusercontent.com/u/120286897",
            "html_url": "https://github.com/myrson2",
            "public_repos": 38,
            "followers": 18,
            "following": 24,
        }

    async def fake_commits(client, username, headers):
        return 612

    monkeypatch.setattr(github_service, "_fetch_user", fake_user)
    monkeypatch.setattr(github_service, "_fetch_annual_commits", fake_commits)

    overview = await service.get_overview("myrson2")

    assert overview.total_repos == 38
    assert overview.total_commits == 612
    assert overview.is_mock is False
    assert overview.username == "myrson2"


@pytest.mark.asyncio
async def test_live_overview_warm_cache_skips_upstream(monkeypatch):
    monkeypatch.setattr(settings, "GITHUB_TOKEN", "test-token")

    async def fail_if_called(*args, **kwargs):
        raise AssertionError("upstream must not be called when cache is warm")

    monkeypatch.setattr(github_service, "_fetch_user", fail_if_called)
    monkeypatch.setattr(github_service, "_fetch_annual_commits", fail_if_called)

    cached_response = GitHubOverviewResponse(
        username="myrson2",
        total_repos=38,
        total_commits=612,
        is_mock=False,
    )
    set_cached("overview_myrson2", cached_response)

    overview = await GitHubService.get_overview("myrson2")
    assert overview.total_repos == 38
    assert overview.total_commits == 612
    assert overview.is_mock is False
    assert not any("Forked" in r["url"] for r in client.requests)


@pytest.mark.asyncio
async def test_overview_falls_back_when_graphql_fails(monkeypatch):
    monkeypatch.setattr(settings, "GITHUB_TOKEN", "test-token")

    async def fake_user(client, username, headers):
        return {"login": username, "public_repos": 38}

    async def failing_commits(client, username, headers):
        return None

    monkeypatch.setattr(github_service, "_fetch_user", fake_user)
    monkeypatch.setattr(github_service, "_fetch_annual_commits", failing_commits)

    overview = await GitHubService.get_overview("myrson2")
    assert overview.total_repos == 40
    assert overview.total_commits == 370
    assert overview.is_mock is True


@pytest.mark.asyncio
async def test_overview_falls_back_when_rest_user_fails(monkeypatch):
    monkeypatch.setattr(settings, "GITHUB_TOKEN", "test-token")

    async def failing_user(client, username, headers):
        return None

    async def fake_commits(client, username, headers):
        return 612

    monkeypatch.setattr(github_service, "_fetch_user", failing_user)
    monkeypatch.setattr(github_service, "_fetch_annual_commits", fake_commits)

    overview = await GitHubService.get_overview("myrson2")
    assert overview.total_repos == 40
    assert overview.total_commits == 370
    assert overview.is_mock is True


@pytest.mark.asyncio
async def test_overview_no_token_returns_fallback(monkeypatch):
    monkeypatch.setattr(settings, "GITHUB_TOKEN", "")

    async def fail_if_called(*args, **kwargs):
        raise AssertionError("network client must not run when GITHUB_TOKEN is empty")

    monkeypatch.setattr(github_service, "_fetch_user", fail_if_called)
    monkeypatch.setattr(github_service, "_fetch_annual_commits", fail_if_called)

    overview = await GitHubService.get_overview("myrson2")
    assert overview.total_repos == 40
    assert overview.total_commits == 370
    assert overview.is_mock is True


@pytest.mark.asyncio
async def test_fetch_annual_commits_parses_graphql_payload():
    class FakeClient:
        async def post(self, url, json=None, headers=None):
            return httpx.Response(
                200,
                json={
                    "data": {
                        "user": {
                            "contributionsCollection": {
                                "totalCommitContributions": 450
                            }
                        }
                    }
                },
            )

    count = await _fetch_annual_commits(FakeClient(), "myrson2", {})
    assert count == 450


@pytest.mark.asyncio
async def test_fetch_annual_commits_returns_none_on_errors():
    class ErrorClient:
        async def post(self, url, json=None, headers=None):
            return httpx.Response(
                200,
                json={"errors": [{"message": "Could not resolve to a User"}]},
            )

    count = await _fetch_annual_commits(ErrorClient(), "myrson2", {})
    assert count is None


@pytest.mark.asyncio
async def test_fetch_annual_commits_returns_none_on_non_200():
    class StatusClient:
        async def post(self, url, json=None, headers=None):
            return httpx.Response(401, json={"message": "Bad credentials"})

    count = await _fetch_annual_commits(StatusClient(), "myrson2", {})
    assert count is None
