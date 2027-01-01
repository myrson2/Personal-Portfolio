import httpx
import pytest

from app.core.config import settings
from app.core.github_transport import GitHubTransport
from tests.fakes import FakeClient, FakeResponse


@pytest.fixture(autouse=True)
def configured_token(monkeypatch):
    monkeypatch.setattr(settings, "GITHUB_TOKEN", "test-token")


@pytest.mark.asyncio
async def test_transport_follows_link_header_pagination():
    client = FakeClient([
        FakeResponse(
            200,
            [{"name": "repo-1"}],
            {"link": '<https://api.github.com/users/myrson2/repos?per_page=100&page=2>; rel="next"'},
        ),
        FakeResponse(200, [{"name": "repo-2"}]),
    ])

    async with GitHubTransport(client=client) as transport:
        pages = await transport.get_pages("/users/myrson2/repos", {"per_page": 100, "type": "owner"})

    assert pages == [{"name": "repo-1"}, {"name": "repo-2"}]
    assert client.requests[0]["url"].endswith("/users/myrson2/repos")
    assert client.requests[0]["headers"]["Authorization"] == "Bearer test-token"
    assert client.requests[1]["params"]["page"] == 2


@pytest.mark.asyncio
async def test_transport_omits_auth_header_when_token_not_configured(monkeypatch):
    monkeypatch.setattr(settings, "GITHUB_TOKEN", "")
    client = FakeClient([FakeResponse(200, [{"name": "repo-1"}])])

    async with GitHubTransport(client=client) as transport:
        pages = await transport.get_pages("/users/myrson2/repos", {"per_page": 100, "type": "owner"})

    assert pages == [{"name": "repo-1"}]
    assert "Authorization" not in client.requests[0]["headers"]
    assert client.requests[0]["headers"]["Accept"] == "application/vnd.github.v3+json"
    assert client.requests[0]["headers"]["User-Agent"] == "Personal-Portfolio-Proxy"


@pytest.mark.asyncio
async def test_transport_normalizes_upstream_failures():
    empty_repo = FakeClient([FakeResponse(409, {"message": "Git Repository is empty"})])
    rate_limited = FakeClient([FakeResponse(429, {"message": "API rate limit exceeded"})])
    timed_out = FakeClient([httpx.ReadTimeout("timed out")])

    async with GitHubTransport(client=empty_repo) as transport:
        assert await transport.get_pages("/repos/myrson2/Empty/commits", empty_status=409) == []

    for bad_client in (rate_limited, timed_out):
        async with GitHubTransport(client=bad_client) as transport:
            assert await transport.get_pages("/users/myrson2/repos") is None


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [401, 403])
async def test_transport_normalizes_auth_failures(status):
    client = FakeClient([FakeResponse(status, {"message": "Unauthorized"})])

    async with GitHubTransport(client=client) as transport:
        assert await transport.get_pages("/users/myrson2/repos") is None


@pytest.mark.asyncio
async def test_transport_paginates_by_page_size_without_link_header():
    client = FakeClient([
        FakeResponse(200, [{"name": "repo"}] * 100),
        FakeResponse(200, [{"name": "last"}]),
    ])

    async with GitHubTransport(client=client) as transport:
        pages = await transport.get_pages("/users/myrson2/repos", {"per_page": 100})

    assert len(pages) == 101
    assert client.requests[1]["params"]["page"] == 2


# get_owned_repo_count() and get_repo_meta() were removed (dead in production;
# owned-count shape conflicts with ADR-0001 overview semantics). See ADR-0001.


@pytest.mark.asyncio
async def test_transport_posts_graphql_with_variables():
    client = FakeClient([], post_responses=[FakeResponse(200, {"data": {"ok": True}})])

    async with GitHubTransport(client=client) as transport:
        res = await transport.post_graphql("query { viewer { login } }", {"login": "myrson2"})

    assert res.status_code == 200
    assert res.data == {"data": {"ok": True}}
    assert client.posts[0]["url"].endswith("/graphql")
    assert client.posts[0]["json"]["variables"] == {"login": "myrson2"}


@pytest.mark.asyncio
async def test_transport_applies_graphql_timeout_and_normalizes_bad_json():
    bad_get = FakeClient([FakeResponse(200, json_error=True)])
    bad_post = FakeClient([], post_responses=[FakeResponse(200, json_error=True)])
    good_post = FakeClient([], post_responses=[FakeResponse(200, {"data": {}})])

    async with GitHubTransport(client=bad_get) as transport:
        assert await transport.get_pages("/users/myrson2/repos") is None

    async with GitHubTransport(client=bad_post) as transport:
        res = await transport.post_graphql("query { viewer { login } }", {})
    assert res.status_code == 0

    async with GitHubTransport(client=good_post) as transport:
        await transport.post_graphql("query { viewer { login } }", {})
    assert good_post.posts[0]["timeout"] == 6.0
