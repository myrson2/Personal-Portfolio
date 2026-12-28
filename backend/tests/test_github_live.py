import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.cache import clear_cache, get_cached, set_cached
from app.core.config import settings
from app.core.github_transport import GitHubTransport
from app.main import app
from app.models.github import GitHubOverviewResponse
from app.services import github_service
from app.services.github_service import GitHubService
from tests.fakes import FakeClient, FakeResponse

client = TestClient(app)


@pytest.fixture(autouse=True)
def clean_cache_fixture(monkeypatch):
    monkeypatch.setattr(settings, "GITHUB_TOKEN", "test-token")
    monkeypatch.setattr(settings, "GITHUB_USERNAME", "myrson2")
    clear_cache()
    yield
    clear_cache()


def patch_httpx_client(monkeypatch, handler):
    """Route github_service httpx.AsyncClient calls through an offline MockTransport."""
    transport = httpx.MockTransport(handler)
    real_async_client = httpx.AsyncClient
    client_kwargs = []

    def factory(**kwargs):
        client_kwargs.append(dict(kwargs))
        return real_async_client(transport=transport, **kwargs)

    monkeypatch.setattr(
        github_service, "httpx", SimpleNamespace(AsyncClient=factory)
    )
    return client_kwargs


def forbid_http(monkeypatch):
    def handler(request):
        raise AssertionError(f"Unexpected upstream HTTP call: {request.method} {request.url}")

    patch_httpx_client(monkeypatch, handler)


def user_payload(public_repos=38):
    return {
        "login": "myrson2",
        "name": "Jose Myrson O. Beros",
        "bio": "Full-stack engineer building AI systems and scalable web applications.",
        "avatar_url": "https://avatars.githubusercontent.com/u/120286897?v=4",
        "html_url": "https://github.com/myrson2",
        "public_repos": public_repos,
        "followers": 18,
        "following": 24,
    }


def graphql_payload(total_commit_contributions=612):
    return {
        "data": {
            "user": {
                "contributionsCollection": {
                    "totalCommitContributions": total_commit_contributions,
                }
            }
        }
    }


def make_routes(rest_response, graphql_response):
    def handler(request: httpx.Request):
        path = request.url.path
        if request.method == "GET" and path == "/users/myrson2":
            if isinstance(rest_response, Exception):
                raise rest_response
            return rest_response
        if request.method == "POST" and path == "/graphql":
            if isinstance(graphql_response, Exception):
                raise graphql_response
            return graphql_response
        raise AssertionError(f"Unexpected upstream request: {request.method} {request.url}")

    return handler


@pytest.mark.asyncio
async def test_live_overview_fetches_public_repos_and_annual_commits(monkeypatch):
    get_started = asyncio.Event()
    post_started = asyncio.Event()
    seen = []

    async def handler(request: httpx.Request):
        seen.append(request)
        if request.method == "GET" and request.url.path == "/users/myrson2":
            get_started.set()
            # Prove both branches run concurrently: GET waits for POST to start.
            await asyncio.wait_for(post_started.wait(), timeout=1.0)
            return httpx.Response(200, json=user_payload(public_repos=38))
        if request.method == "POST" and request.url.path == "/graphql":
            post_started.set()
            await asyncio.wait_for(get_started.wait(), timeout=1.0)
            return httpx.Response(200, json=graphql_payload(612))
        raise AssertionError(f"Unexpected upstream request: {request.method} {request.url}")

    client_kwargs = patch_httpx_client(monkeypatch, handler)
    service = GitHubService()

    overview = await asyncio.wait_for(service.get_overview("myrson2"), timeout=3.0)

    assert overview.total_repos == 38
    assert overview.total_commits == 612
    assert overview.is_mock is False
    assert overview.username == "myrson2"
    assert overview.name == "Jose Myrson O. Beros"
    assert overview.followers == 18
    assert overview.following == 24
    assert overview.status == "Online"
    assert overview.cached_at

    # Exactly one REST user profile call and one GraphQL call — never /user/repos or /commits scans.
    assert len(seen) == 2
    urls = [str(r.url) for r in seen]
    assert "https://api.github.com/users/myrson2" in urls
    assert "https://api.github.com/graphql" in urls
    assert not any("/user/repos" in u for u in urls)
    assert not any("/commits" in u or "/repos/" in u for u in urls)

    for req in seen:
        assert req.headers.get("authorization") == "Bearer test-token"
        assert req.headers.get("accept") == "application/vnd.github.v3+json"

    post_req = next(r for r in seen if r.method == "POST")
    body = json.loads(post_req.content.decode("utf-8"))
    assert body["variables"] == {"login": "myrson2"}
    assert "totalCommitContributions" in body["query"]
    assert "contributionCalendar" not in body["query"]

    # Bounded by 6.0s AsyncClient timeout and cached directly under overview_{username} (FR-9).
    assert client_kwargs == [{"timeout": 6.0}]
    cached = get_cached("overview_myrson2")
    assert isinstance(cached, GitHubOverviewResponse)
    assert cached == overview
    assert cached.is_mock is False


@pytest.mark.asyncio
async def test_live_overview_warm_cache_skips_upstream(monkeypatch):
    preseeded = GitHubOverviewResponse(
        username="myrson2",
        name="Jose Myrson O. Beros",
        total_repos=41,
        total_commits=777,
        status="Online",
        is_mock=False,
        cached_at="2026-12-28T00:00:00+00:00",
    )
    set_cached("overview_myrson2", preseeded)
    forbid_http(monkeypatch)

    service = GitHubService()
    result = await service.get_overview("myrson2")
    assert result == preseeded
    assert result.total_repos == 41
    assert result.total_commits == 777

    # Endpoint returns HTTP 200 straight from the TTL-cached GitHubOverviewResponse.
    res = client.get("/api/github/overview?username=myrson2")
    assert res.status_code == 200
    data = res.json()
    assert data["total_repos"] == 41
    assert data["total_commits"] == 777
    assert data["is_mock"] is False
    assert data["cached_at"] == "2026-12-28T00:00:00+00:00"


@pytest.mark.asyncio
async def test_live_overview_second_call_hits_cache(monkeypatch):
    calls = []

    def handler(request: httpx.Request):
        calls.append(request.url.path)
        if request.method == "GET":
            return httpx.Response(200, json=user_payload(40))
        return httpx.Response(200, json=graphql_payload(500))

    patch_httpx_client(monkeypatch, handler)
    service = GitHubService()

    first = await service.get_overview("myrson2")
    second = await service.get_overview("myrson2")

    assert first.is_mock is False and second.is_mock is False
    assert second.cached_at == first.cached_at
    assert sorted(calls) == ["/graphql", "/users/myrson2"]


def test_overview_endpoint_live_returns_http_200(monkeypatch):
    handler = make_routes(
        httpx.Response(200, json=user_payload(38)),
        httpx.Response(200, json=graphql_payload(612)),
    )
    patch_httpx_client(monkeypatch, handler)

    res = client.get("/api/github/overview?username=myrson2")
    assert res.status_code == 200
    data = res.json()
    assert data["total_repos"] == 38
    assert data["total_commits"] == 612
    assert data["is_mock"] is False


@pytest.mark.asyncio
async def test_overview_no_token_returns_fallback_without_http(monkeypatch):
    monkeypatch.setattr(settings, "GITHUB_TOKEN", "")
    forbid_http(monkeypatch)
    service = GitHubService()

    overview = await service.get_overview("myrson2")
    assert overview.total_repos == 40
    assert overview.total_commits == 370
    assert overview.is_mock is True
    assert overview.cached_at
    assert get_cached("overview_myrson2") == overview


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "graphql_response",
    [
        httpx.Response(200, json={"errors": [{"message": "Bad credentials"}]}),
        httpx.Response(
            200,
            json={
                "data": {"user": None},
                "errors": [{"message": "Could not resolve to a User with the login of 'myrson2'."}],
            },
        ),
        httpx.Response(401, json={"message": "Bad credentials"}),
        httpx.Response(403, json={"message": "Forbidden"}),
        httpx.Response(429, json={"message": "API rate limit exceeded"}),
        httpx.Response(500, json={"message": "Internal Server Error"}),
        httpx.Response(200, json={"data": {"user": None}}),
        httpx.Response(200, json={"data": None}),
        httpx.Response(200, json={"data": {"user": {"contributionsCollection": None}}}),
        httpx.Response(200, json={"data": {"user": {"contributionsCollection": {}}}}),
        httpx.Response(200, json=graphql_payload(True)),
        httpx.Response(200, json=graphql_payload("612")),
        httpx.Response(200, content=b"not json"),
        httpx.ReadTimeout("graphql timed out"),
        httpx.ConnectError("network down"),
    ],
    ids=[
        "errors-array-200",
        "errors-with-null-user",
        "http-401",
        "http-403",
        "http-429",
        "http-500",
        "null-user",
        "null-data",
        "null-collection",
        "missing-commits-field",
        "bool-count",
        "string-count",
        "malformed-json",
        "timeout",
        "network-error",
    ],
)
async def test_overview_falls_back_when_graphql_errors(monkeypatch, graphql_response):
    handler = make_routes(httpx.Response(200, json=user_payload(38)), graphql_response)
    patch_httpx_client(monkeypatch, handler)
    service = GitHubService()

    overview = await service.get_overview("myrson2")

    # Never mix live public_repos (38) with fallback commits (370).
    assert overview.total_repos == 40
    assert overview.total_commits == 370
    assert overview.is_mock is True
    assert overview.cached_at

    cached = get_cached("overview_myrson2")
    assert isinstance(cached, GitHubOverviewResponse)
    assert cached.is_mock is True
    assert cached.total_repos == 40
    assert cached.total_commits == 370


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "rest_response",
    [
        httpx.Response(404, json={"message": "Not Found"}),
        httpx.Response(401, json={"message": "Bad credentials"}),
        httpx.Response(403, json={"message": "Forbidden"}),
        httpx.Response(429, json={"message": "API rate limit exceeded"}),
        httpx.Response(500, json={"message": "Internal Server Error"}),
        httpx.Response(200, json={}),
        httpx.Response(200, json=user_payload(True)),
        httpx.Response(200, json=user_payload("38")),
        httpx.Response(200, json=[1, 2, 3]),
        httpx.Response(200, content=b"not json"),
        httpx.ReadTimeout("rest timed out"),
        httpx.ConnectError("network down"),
    ],
    ids=[
        "http-404",
        "http-401",
        "http-403",
        "http-429",
        "http-500",
        "missing-public-repos",
        "bool-public-repos",
        "string-public-repos",
        "non-dict-json",
        "malformed-json",
        "timeout",
        "network-error",
    ],
)
async def test_overview_falls_back_when_rest_user_fails(monkeypatch, rest_response):
    handler = make_routes(rest_response, httpx.Response(200, json=graphql_payload(612)))
    patch_httpx_client(monkeypatch, handler)
    service = GitHubService()

    overview = await service.get_overview("myrson2")

    # Never mix fallback public_repos (40) with live annual commits (612).
    assert overview.total_repos == 40
    assert overview.total_commits == 370
    assert overview.is_mock is True

    cached = get_cached("overview_myrson2")
    assert isinstance(cached, GitHubOverviewResponse)
    assert cached.is_mock is True
    assert cached.total_repos == 40
    assert cached.total_commits == 370


def test_overview_endpoint_falls_back_with_http_200_on_upstream_failure(monkeypatch):
    handler = make_routes(
        httpx.Response(500, json={"message": "Server Error"}),
        httpx.Response(200, json=graphql_payload(612)),
    )
    patch_httpx_client(monkeypatch, handler)

    res = client.get("/api/github/overview?username=myrson2")
    assert res.status_code == 200
    data = res.json()
    assert data["total_repos"] == 40
    assert data["total_commits"] == 370
    assert data["is_mock"] is True


@pytest.mark.asyncio
async def test_calendar_live_mapping_preserved():
    graphql_body = {
        "data": {
            "user": {
                "contributionsCollection": {
                    "contributionCalendar": {
                        "totalContributions": 3,
                        "weeks": [
                            {
                                "contributionDays": [
                                    {"date": "2026-12-20", "contributionCount": 0, "contributionLevel": "NONE"},
                                    {"date": "2026-12-21", "contributionCount": 2, "contributionLevel": "FIRST_QUARTILE"},
                                    {"date": "2026-12-22", "contributionCount": 9, "contributionLevel": "FOURTH_QUARTILE"},
                                ]
                            }
                        ],
                    }
                }
            }
        }
    }
    fake_client = FakeClient([], post_responses=[FakeResponse(200, graphql_body)])
    service = GitHubService(transport_factory=lambda: GitHubTransport(client=fake_client))

    calendar = await service.get_calendar("myrson2")
    assert calendar.is_mock is False
    assert calendar.total_contributions == 3
    assert [d.level for d in calendar.weeks[0].days] == [0, 1, 4]
