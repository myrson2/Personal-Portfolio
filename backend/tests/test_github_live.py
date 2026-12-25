import asyncio

import httpx
import pytest

from app.core.cache import clear_cache
from app.core.config import settings
from app.core.github_transport import GitHubTransport
from app.services.github_service import GitHubService
from tests.fakes import FakeClient, FakeResponse


class RecordingBackgroundTasks:
    def __init__(self):
        self.tasks = []

    def add_task(self, func, *args, **kwargs):
        self.tasks.append((func, args, kwargs))


@pytest.fixture(autouse=True)
def configured(monkeypatch):
    monkeypatch.setattr(settings, "GITHUB_TOKEN", "test-token")
    monkeypatch.setattr(settings, "GITHUB_USERNAME", "myrson2")
    clear_cache()
    yield
    clear_cache()


@pytest.mark.asyncio
async def test_overview_defers_commit_scan_and_flags_sample_telemetry():
    def route(url, params):
        if url.endswith("/users/myrson2"):
            return FakeResponse(200, {"login": "myrson2", "public_repos": 40})
        if url.endswith("/user/repos"):
            return FakeResponse(
                200,
                [{"name": "private"}],
                {"link": '<https://api.github.com/user/repos?per_page=1&page=49>; rel="last"'},
            )
        raise AssertionError(f"unexpected GET {url}")

    client = FakeClient(get_route=route)
    service = GitHubService(transport_factory=lambda: GitHubTransport(client=client))
    tasks = RecordingBackgroundTasks()

    overview = await service.get_overview("myrson2", background_tasks=tasks)

    assert overview.total_repos == 49
    assert overview.total_commits == 370
    assert overview.is_mock is True
    assert len(tasks.tasks) == 1


@pytest.mark.asyncio
async def test_background_refresh_promotes_sample_telemetry_to_live():
    def route(url, params):
        if url.endswith("/users/myrson2"):
            return FakeResponse(200, {"login": "myrson2", "public_repos": 40})
        if url.endswith("/user/repos"):
            return FakeResponse(
                200, [{"name": "private"}],
                {"link": '<https://api.github.com/user/repos?per_page=1&page=49>; rel="last"'},
            )
        if url.endswith("/users/myrson2/repos"):
            return FakeResponse(200, [
                {"name": "eMSME", "fork": False},
                {"name": "Forked", "fork": True},
                {"name": "ColorGame", "fork": False},
            ])
        if url.endswith("/repos/myrson2/eMSME/commits"):
            return FakeResponse(200, [{}] * (100 if params.get("page", 1) == 1 else 3))
        if url.endswith("/repos/myrson2/ColorGame/commits"):
            return FakeResponse(200, [{}] * 5)
        raise AssertionError(f"unexpected GET {url}")

    client = FakeClient(get_route=route)
    service = GitHubService(transport_factory=lambda: GitHubTransport(client=client))
    tasks = RecordingBackgroundTasks()

    first = await service.get_overview("myrson2", background_tasks=tasks)
    assert first.is_mock is True

    refresh = tasks.tasks[0][0]
    await refresh(*tasks.tasks[0][1], **tasks.tasks[0][2])

    second = await service.get_overview("myrson2", background_tasks=tasks)
    assert second.total_commits == 108
    assert second.is_mock is False
    assert len(tasks.tasks) == 1
    assert not any("Forked" in r["url"] for r in client.requests)
    assert service._refresh_locks == {}


@pytest.mark.asyncio
async def test_overview_without_background_executor_computes_live_commits():
    def route(url, params):
        if url.endswith("/users/myrson2"):
            return FakeResponse(200, {"login": "myrson2", "public_repos": 40})
        if url.endswith("/user/repos"):
            return FakeResponse(
                200, [{"name": "private"}],
                {"link": '<https://api.github.com/user/repos?per_page=1&page=49>; rel="last"'},
            )
        if url.endswith("/users/myrson2/repos"):
            return FakeResponse(200, [
                {"name": "eMSME", "fork": False},
                {"name": "Forked", "fork": True},
                {"name": "ColorGame", "fork": False},
            ])
        if url.endswith("/repos/myrson2/eMSME/commits"):
            return FakeResponse(200, [{}] * 5)
        if url.endswith("/repos/myrson2/ColorGame/commits"):
            return FakeResponse(200, [{}] * 3)
        raise AssertionError(f"unexpected GET {url}")

    client = FakeClient(get_route=route)
    service = GitHubService(transport_factory=lambda: GitHubTransport(client=client))

    overview = await service.get_overview("myrson2")

    assert overview.total_repos == 49
    assert overview.total_commits == 8
    assert overview.is_mock is False
    assert not any("Forked" in r["url"] for r in client.requests)


@pytest.mark.asyncio
async def test_overview_falls_back_to_public_repos_when_owned_count_unavailable():
    def route(url, params):
        if url.endswith("/users/myrson2"):
            return FakeResponse(200, {"login": "myrson2", "public_repos": 40})
        if url.endswith("/user/repos"):
            return FakeResponse(404, {"message": "Not Found"})
        if url.endswith("/users/myrson2/repos"):
            return FakeResponse(200, [])
        raise AssertionError(f"unexpected GET {url}")

    client = FakeClient(get_route=route)
    service = GitHubService(transport_factory=lambda: GitHubTransport(client=client))

    overview = await service.get_overview("myrson2")

    assert overview.total_repos == 40
    assert overview.total_commits == 0
    assert overview.is_mock is False


@pytest.mark.asyncio
async def test_overview_skips_owned_count_for_other_users():
    def route(url, params):
        if url.endswith("/user/repos"):
            raise AssertionError("owned repo count is only valid for the configured owner")
        if url.endswith("/users/someoneelse"):
            return FakeResponse(200, {"login": "someoneelse", "public_repos": 3})
        if url.endswith("/users/someoneelse/repos"):
            return FakeResponse(200, [{"name": "small", "fork": False}])
        if url.endswith("/repos/someoneelse/small/commits"):
            return FakeResponse(200, [{}] * 12)
        raise AssertionError(f"unexpected GET {url}")

    client = FakeClient(get_route=route)
    service = GitHubService(transport_factory=lambda: GitHubTransport(client=client))

    overview = await service.get_overview("someoneelse")

    assert overview.total_repos == 3
    assert overview.total_commits == 12
    assert overview.is_mock is False


@pytest.mark.asyncio
async def test_overview_serves_last_good_flagged_sample_when_upstream_fails():
    def route(url, params):
        if url.endswith("/users/myrson2"):
            return FakeResponse(200, {"login": "myrson2", "name": "Jose", "public_repos": 40})
        if url.endswith("/user/repos"):
            return FakeResponse(
                200, [{"name": "private"}],
                {"link": '<https://api.github.com/user/repos?per_page=1&page=49>; rel="last"'},
            )
        if url.endswith("/users/myrson2/repos"):
            return FakeResponse(200, [{"name": "ColorGame", "fork": False}])
        if url.endswith("/repos/myrson2/ColorGame/commits"):
            return FakeResponse(200, [{}] * 8)
        raise AssertionError(f"unexpected GET {url}")

    client = FakeClient(get_route=route)
    service = GitHubService(transport_factory=lambda: GitHubTransport(client=client))

    live = await service.get_overview("myrson2")
    assert live.is_mock is False
    assert live.total_commits == 8

    clear_cache()
    client.error = httpx.ConnectTimeout("upstream down")
    degraded = await service.get_overview("myrson2")

    assert degraded.is_mock is True
    assert degraded.total_commits == 8
    assert degraded.total_repos == 49
    assert degraded.name == "Jose"


@pytest.mark.asyncio
async def test_overview_returns_sample_telemetry_on_rate_limit():
    client = FakeClient(get_route=lambda url, params: FakeResponse(429, {"message": "rate limited"}))
    service = GitHubService(transport_factory=lambda: GitHubTransport(client=client))

    overview = await service.get_overview("myrson2")

    assert overview.is_mock is True
    assert overview.total_commits == 370
    assert overview.total_repos == 49


@pytest.mark.asyncio
async def test_overview_counts_empty_repo_as_zero_commits():
    def route(url, params):
        if url.endswith("/users/myrson2"):
            return FakeResponse(200, {"login": "myrson2", "public_repos": 40})
        if url.endswith("/user/repos"):
            return FakeResponse(
                200, [{"name": "private"}],
                {"link": '<https://api.github.com/user/repos?per_page=1&page=49>; rel="last"'},
            )
        if url.endswith("/users/myrson2/repos"):
            return FakeResponse(200, [
                {"name": "Empty", "fork": False},
                {"name": "ColorGame", "fork": False},
            ])
        if url.endswith("/repos/myrson2/Empty/commits"):
            return FakeResponse(409, {"message": "Git Repository is empty"})
        if url.endswith("/repos/myrson2/ColorGame/commits"):
            return FakeResponse(200, [{}] * 4)
        raise AssertionError(f"unexpected GET {url}")

    client = FakeClient(get_route=route)
    service = GitHubService(transport_factory=lambda: GitHubTransport(client=client))

    overview = await service.get_overview("myrson2")

    assert overview.total_commits == 4
    assert overview.is_mock is False


@pytest.mark.asyncio
async def test_calendar_maps_live_graphql_payload_through_transport():
    payload = {
        "data": {
            "user": {
                "contributionsCollection": {
                    "contributionCalendar": {
                        "totalContributions": 1510,
                        "weeks": [
                            {
                                "contributionDays": [
                                    {"date": "2026-11-30", "contributionCount": 3, "contributionLevel": "FIRST_QUARTILE"},
                                    {"date": "2026-12-01", "contributionCount": 10, "contributionLevel": "FOURTH_QUARTILE"},
                                ]
                            }
                        ],
                    }
                }
            }
        }
    }
    client = FakeClient(post_route=lambda url, body: FakeResponse(200, payload))
    service = GitHubService(transport_factory=lambda: GitHubTransport(client=client))

    calendar = await service.get_calendar("myrson2")

    assert calendar.total_contributions == 1510
    assert calendar.weeks[0].days[0].level == 1
    assert calendar.weeks[0].days[1].count == 10
    assert calendar.weeks[0].days[1].level == 4
    assert calendar.is_mock is False
    assert client.posts[0]["url"].endswith("/graphql")
    assert client.posts[0]["json"]["variables"] == {"login": "myrson2"}
    assert client.posts[0]["headers"]["Authorization"] == "Bearer test-token"


@pytest.mark.asyncio
async def test_calendar_returns_sample_telemetry_on_graphql_rate_limit():
    client = FakeClient(post_route=lambda url, body: FakeResponse(429, {"message": "rate limited"}))
    service = GitHubService(transport_factory=lambda: GitHubTransport(client=client))

    calendar = await service.get_calendar("myrson2")

    assert calendar.is_mock is True
    assert calendar.total_contributions > 0
    assert len(calendar.weeks) > 0


@pytest.mark.asyncio
async def test_calendar_serves_last_good_flagged_sample_on_transport_error():
    payload = {
        "data": {
            "user": {
                "contributionsCollection": {
                    "contributionCalendar": {
                        "totalContributions": 1510,
                        "weeks": [{"contributionDays": [
                            {"date": "2026-12-01", "contributionCount": 10, "contributionLevel": "FOURTH_QUARTILE"}
                        ]}],
                    }
                }
            }
        }
    }
    client = FakeClient(post_route=lambda url, body: FakeResponse(200, payload))
    service = GitHubService(transport_factory=lambda: GitHubTransport(client=client))

    live = await service.get_calendar("myrson2")
    assert live.is_mock is False

    clear_cache()
    client.error = httpx.ReadTimeout("graphql timeout")
    degraded = await service.get_calendar("myrson2")

    assert degraded.is_mock is True
    assert degraded.total_contributions == 1510
    assert degraded.weeks[0].days[0].count == 10


@pytest.mark.asyncio
async def test_warm_overview_hit_skips_upstream_and_refresh_when_live():
    def route(url, params):
        if url.endswith("/users/myrson2"):
            return FakeResponse(200, {"login": "myrson2", "public_repos": 40})
        if url.endswith("/user/repos"):
            return FakeResponse(
                200, [{"name": "private"}],
                {"link": '<https://api.github.com/user/repos?per_page=1&page=49>; rel="last"'},
            )
        if url.endswith("/users/myrson2/repos"):
            return FakeResponse(200, [{"name": "ColorGame", "fork": False}])
        if url.endswith("/repos/myrson2/ColorGame/commits"):
            return FakeResponse(200, [{}] * 6)
        raise AssertionError(f"unexpected GET {url}")

    client = FakeClient(get_route=route)
    service = GitHubService(transport_factory=lambda: GitHubTransport(client=client))

    live = await service.get_overview("myrson2")
    assert live.is_mock is False
    requests_after_first = len(client.requests)

    tasks = RecordingBackgroundTasks()
    warm = await service.get_overview("myrson2", background_tasks=tasks)

    assert warm.total_commits == 6
    assert warm.is_mock is False
    assert len(client.requests) == requests_after_first
    assert tasks.tasks == []


@pytest.mark.asyncio
async def test_concurrent_refresh_runs_once_then_releases_lock():
    gate = asyncio.Event()
    started = asyncio.Event()
    repo_list_calls = 0

    async def route(url, params):
        nonlocal repo_list_calls
        if url.endswith("/users/myrson2/repos"):
            repo_list_calls += 1
            started.set()
            await gate.wait()
            return FakeResponse(200, [{"name": "ColorGame", "fork": False}])
        if url.endswith("/repos/myrson2/ColorGame/commits"):
            return FakeResponse(200, [{}] * 2)
        raise AssertionError(f"unexpected GET {url}")

    client = FakeClient(get_route=route)
    service = GitHubService(transport_factory=lambda: GitHubTransport(client=client))

    first = asyncio.create_task(service.refresh_commits("myrson2"))
    await started.wait()
    await service.refresh_commits("myrson2")  # sees in-flight refresh, returns immediately
    gate.set()
    await first

    assert repo_list_calls == 1

    # Lock was released: a later refresh runs again.
    await service.refresh_commits("myrson2")
    assert repo_list_calls == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [401, 403])
async def test_overview_returns_sample_telemetry_on_auth_failure(status):
    client = FakeClient(get_route=lambda url, params: FakeResponse(status, {"message": "Forbidden"}))
    service = GitHubService(transport_factory=lambda: GitHubTransport(client=client))

    overview = await service.get_overview("myrson2")

    assert overview.is_mock is True
    assert overview.total_commits == 370


@pytest.mark.asyncio
async def test_overview_marks_fixture_repo_count_as_sample_when_public_repos_missing():
    def route(url, params):
        if url.endswith("/users/myrson2"):
            return FakeResponse(200, {"login": "myrson2"})
        if url.endswith("/user/repos"):
            return FakeResponse(404, {"message": "Not Found"})
        if url.endswith("/users/myrson2/repos"):
            return FakeResponse(200, [{"name": "ColorGame", "fork": False}])
        if url.endswith("/repos/myrson2/ColorGame/commits"):
            return FakeResponse(200, [{}] * 3)
        raise AssertionError(f"unexpected GET {url}")

    client = FakeClient(get_route=route)
    service = GitHubService(transport_factory=lambda: GitHubTransport(client=client))

    overview = await service.get_overview("myrson2")

    assert overview.total_repos == 49
    assert overview.total_commits == 3
    assert overview.is_mock is True


@pytest.mark.asyncio
async def test_warm_sample_state_reschedules_refresh():
    def route(url, params):
        if url.endswith("/users/myrson2"):
            return FakeResponse(200, {"login": "myrson2", "public_repos": 40})
        if url.endswith("/user/repos"):
            return FakeResponse(
                200, [{"name": "private"}],
                {"link": '<https://api.github.com/user/repos?per_page=1&page=49>; rel="last"'},
            )
        raise AssertionError(f"unexpected GET {url}")

    client = FakeClient(get_route=route)
    service = GitHubService(transport_factory=lambda: GitHubTransport(client=client))
    tasks = RecordingBackgroundTasks()

    first = await service.get_overview("myrson2", background_tasks=tasks)
    assert first.is_mock is True
    assert len(tasks.tasks) == 1
    requests_after_first = len(client.requests)

    second = await service.get_overview("myrson2", background_tasks=tasks)

    assert second.is_mock is True
    assert len(client.requests) == requests_after_first
    assert len(tasks.tasks) == 2


@pytest.mark.asyncio
async def test_failed_background_refresh_keeps_sample_telemetry():
    def route(url, params):
        if url.endswith("/users/myrson2"):
            return FakeResponse(200, {"login": "myrson2", "public_repos": 40})
        if url.endswith("/user/repos"):
            return FakeResponse(
                200, [{"name": "private"}],
                {"link": '<https://api.github.com/user/repos?per_page=1&page=49>; rel="last"'},
            )
        raise AssertionError(f"unexpected GET {url}")

    client = FakeClient(get_route=route)
    service = GitHubService(transport_factory=lambda: GitHubTransport(client=client))
    tasks = RecordingBackgroundTasks()

    first = await service.get_overview("myrson2", background_tasks=tasks)
    assert first.total_commits == 370
    assert first.is_mock is True

    client.error = httpx.ReadTimeout("commit scan timed out")
    await service.refresh_commits("myrson2")

    retry_tasks = RecordingBackgroundTasks()
    second = await service.get_overview("myrson2", background_tasks=retry_tasks)
    assert second.total_commits == 370
    assert second.is_mock is True
    assert len(retry_tasks.tasks) == 1
