import asyncio

import httpx
import pytest

from app.core.cache import clear_cache, get_cached, set_cached
from app.core.config import settings
from app.models.github import GitHubOverviewResponse
from app.services.github_service import GitHubService, OverviewState, _fallback_total_commits
from tests.fakes import FakeClient, FakeResponse


@pytest.fixture(autouse=True)
def clean_cache_fixture(monkeypatch):
    monkeypatch.setattr(settings, "GITHUB_TOKEN", "test-token")
    monkeypatch.setattr(settings, "GITHUB_USERNAME", "myrson2")
    clear_cache()
    yield
    clear_cache()


def make_service(client):
    return GitHubService(transport_factory=lambda: type("T", (), {
        "__aenter__": lambda self: asyncio.sleep(0, result=TransportAdapter(client)),
        "__aexit__": lambda self, *a: asyncio.sleep(0),
    })())


class TransportAdapter:
    """Tiny adapter so GitHubService can use FakeClient through GitHubTransport-like methods."""

    def __init__(self, client):
        self.client = client

    async def get(self, path, params=None):
        url = f"https://api.github.com{path}" if path.startswith("/") else path
        raw = await self.client.get(url, params=params, headers={"Authorization": "Bearer test-token"})
        data = None
        status = raw.status_code
        try:
            data = raw.json()
        except Exception:
            status = 0
        from app.core.github_transport import TransportResponse
        return TransportResponse(status, data, dict(getattr(raw, "headers", {}) or {}))

    async def get_pages(self, path, params=None, *, max_pages=10, empty_status=None):
        # Minimal page follower for tests.
        page = 1
        items = []
        while page <= max_pages:
            merged = dict(params or {})
            merged.setdefault("per_page", 100)
            merged["page"] = page
            res = await self.get(path, merged)
            if res.status_code == empty_status:
                return []
            if res.status_code != 200 or not isinstance(res.data, list):
                return None
            items.extend(res.data)
            link = res.headers.get("link", "")
            if 'rel="next"' in link:
                page += 1
                continue
            if len(res.data) < int(merged.get("per_page", 100)):
                break
            page += 1
        return items

    async def post_graphql(self, query, variables):
        raw = await self.client.post(
            "https://api.github.com/graphql",
            json={"query": query, "variables": variables},
            headers={"Authorization": "Bearer test-token"},
            timeout=6.0,
        )
        data = None
        status = raw.status_code
        try:
            data = raw.json()
        except Exception:
            status = 0
        from app.core.github_transport import TransportResponse
        return TransportResponse(status, data)

    async def get_owned_repo_count(self):
        res = await self.get("/user/repos", {"per_page": 1, "visibility": "all", "affiliation": "owner"})
        if res.status_code != 200 or not isinstance(res.data, list):
            return None
        from app.core.github_transport import parse_last_page
        last = parse_last_page(res.headers.get("link", ""))
        return last if last is not None else len(res.data)


def user_payload(public_repos=38):
    return {
        "login": "myrson2",
        "name": "Jose Myrson O. Beros",
        "bio": "Software and AI Engineer",
        "avatar_url": "https://avatars.githubusercontent.com/u/120286897",
        "html_url": "https://github.com/myrson2",
        "public_repos": public_repos,
        "followers": 18,
        "following": 24,
    }


def make_repo(name, fork=False):
    return {"name": name, "fork": fork}


@pytest.mark.asyncio
async def test_overview_deferred_refresh_serves_sample_then_live(monkeypatch):
    # user + owned repo count + repos list + commits list (1 repo, 2 commits)
    client = FakeClient([
        FakeResponse(200, user_payload(40)),
        FakeResponse(200, [{"name": "private"}], {"link": '<https://api.github.com/user/repos?per_page=1&page=49>; rel="last"'}),
        FakeResponse(200, [make_repo("repo-a")]),
        FakeResponse(200, [{"sha": "1"}, {"sha": "2"}]),
    ])
    service = make_service(client)

    tasks = []
    class Bg:
        def add_task(self, fn, *args):
            tasks.append((fn, args))

    overview = await service.get_overview("myrson2", background_tasks=Bg())
    assert overview.total_repos == 49
    assert overview.total_commits == _fallback_total_commits()
    assert overview.is_mock is True
    assert len(tasks) == 1

    # run the scheduled refresh
    fn, args = tasks[0]
    # refresh will create a new transport/client; patch service to use a refresh client
    refresh_client = FakeClient([
        FakeResponse(200, [make_repo("repo-a")]),
        FakeResponse(200, [{"sha": "1"}, {"sha": "2"}, {"sha": "3"}]),
    ])
    service = make_service(refresh_client)
    # seed state as the deferred response did
    set_cached("overview_myrson2", OverviewState(overview, False, False))
    await service.refresh_commits("myrson2")

    state = get_cached("overview_myrson2")
    assert isinstance(state, OverviewState)
    assert state.response.total_commits == 3
    assert state.response.total_repos == 49
    assert state.response.is_mock is False
    assert state.commits_live is True


@pytest.mark.asyncio
async def test_overview_live_inline_when_no_background_tasks():
    client = FakeClient([
        FakeResponse(200, user_payload(40)),
        FakeResponse(200, [{"name": "private"}], {"link": '<https://api.github.com/user/repos?per_page=1&page=49>; rel="last"'}),
        FakeResponse(200, [make_repo("repo-a"), make_repo("forked", fork=True)]),
        FakeResponse(200, [{"sha": "1"}, {"sha": "2"}]),
    ])
    service = make_service(client)

    overview = await service.get_overview("myrson2")
    assert overview.total_repos == 49
    assert overview.total_commits == 2
    assert overview.is_mock is False


@pytest.mark.asyncio
async def test_overview_no_token_returns_fallback(monkeypatch):
    monkeypatch.setattr(settings, "GITHUB_TOKEN", "")
    service = make_service(FakeClient([]))

    overview = await service.get_overview("myrson2")
    assert overview.total_repos == 40
    assert overview.total_commits == 370
    assert overview.is_mock is True


@pytest.mark.asyncio
async def test_overview_falls_back_when_upstream_fails():
    client = FakeClient([FakeResponse(401, {"message": "Bad credentials"})])
    service = make_service(client)

    overview = await service.get_overview("myrson2")
    assert overview.total_repos == 40
    assert overview.total_commits == 370
    assert overview.is_mock is True


@pytest.mark.asyncio
async def test_commit_scan_skips_forks_and_handles_empty_repo_409():
    client = FakeClient([
        FakeResponse(200, [make_repo("ok"), make_repo("forked", fork=True), make_repo("empty")]),
        FakeResponse(200, [{"sha": "1"}]),
        FakeResponse(409, {"message": "Git Repository is empty"}),
    ])
    service = make_service(client)

    from app.core.github_transport import GitHubTransport
    async with GitHubTransport(client=client) as transport:
        total = await service.compute_total_commits(transport, "myrson2")

    assert total == 1
    # only ok + empty repos should be queried for commits (fork skipped)
    commit_paths = [r["url"] for r in client.requests if "/commits" in r["url"]]
    assert len(commit_paths) == 2
    assert not any("forked" in p.lower() for p in commit_paths)
