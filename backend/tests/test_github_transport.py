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
    client = FakeClient([FakeResponse(status, {"message": "Unauthorized"}), FakeResponse(status, {"message": "Unauthorized"})])

    async with GitHubTransport(client=client) as transport:
        assert await transport.get_pages("/users/myrson2/repos") is None
        assert await transport.get_repo_meta("myrson2", "eMSME") == {
            "stars": 0, "forks": 0, "language": None, "pushed_at": None,
        }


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


@pytest.mark.asyncio
async def test_transport_counts_owned_repos_via_link_header():
    client = FakeClient([
        FakeResponse(200, [{"name": "private"}], {"link": '<https://api.github.com/user/repos?per_page=1&page=49>; rel="last"'}),
    ])

    async with GitHubTransport(client=client) as transport:
        count = await transport.get_owned_repo_count()

    assert count == 49
    assert client.requests[0]["params"]["visibility"] == "all"
    assert client.requests[0]["params"]["affiliation"] == "owner"


@pytest.mark.asyncio
async def test_transport_reads_repo_meta_with_defaults_on_failure():
    ok = FakeClient([FakeResponse(200, {
        "stargazers_count": 12, "forks_count": 3, "language": "Python", "pushed_at": "2026-01-01T00:00:00Z"
    })])
    not_found = FakeClient([FakeResponse(404, {"message": "Not Found"})])

    async with GitHubTransport(client=ok) as transport:
        assert await transport.get_repo_meta("myrson2", "eMSME") == {
            "stars": 12, "forks": 3, "language": "Python", "pushed_at": "2026-01-01T00:00:00Z"
        }

    async with GitHubTransport(client=not_found) as transport:
        assert await transport.get_repo_meta("myrson2", "missing") == {
            "stars": 0, "forks": 0, "language": None, "pushed_at": None
        }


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
