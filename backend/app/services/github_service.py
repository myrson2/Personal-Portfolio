import asyncio
import json
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

from app.core.cache import get_cached, set_cached
from app.core.config import settings
from app.core.github_transport import GitHubTransport
from app.models.github import (
    CalendarDay,
    CalendarWeek,
    GitHubCalendarResponse,
    GitHubOverviewResponse,
)

logger = logging.getLogger(__name__)

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures"
GITHUB_API = "https://api.github.com"
DEFAULT_TOTAL_REPOS = 49
COMMIT_FETCH_CONCURRENCY = 5
MAX_REFRESH_LOCKS = 32
MAX_REMEMBERED_USERS = 32


def _headers() -> dict:
    """Compatibility helper for project_service and legacy callers."""
    headers = {
        "Accept": "application/vnd.github.v3+json",
        "User-Agent": "Personal-Portfolio-Proxy",
    }
    if settings.GITHUB_TOKEN:
        headers["Authorization"] = f"Bearer {settings.GITHUB_TOKEN}"
    return headers

CALENDAR_QUERY = """
query($login: String!) {
  user(login: $login) {
    contributionsCollection {
      contributionCalendar {
        totalContributions
        weeks {
          contributionDays {
            date
            contributionCount
            contributionLevel
          }
        }
      }
    }
  }
}
"""

CONTRIBUTION_LEVELS = {
    "NONE": 0,
    "FIRST_QUARTILE": 1,
    "SECOND_QUARTILE": 2,
    "THIRD_QUARTILE": 3,
    "FOURTH_QUARTILE": 4,
}


@dataclass(frozen=True)
class OverviewState:
    response: GitHubOverviewResponse
    commits_live: bool
    repos_from_fixture: bool = False


def _load_fallback_overview(username: str) -> GitHubOverviewResponse:
    with open(FIXTURES_DIR / "github_overview_fallback.json", "r", encoding="utf-8") as f:
        data = json.load(f)
    data["username"] = username
    data["is_mock"] = True
    data["cached_at"] = datetime.now(timezone.utc).isoformat()
    return GitHubOverviewResponse(**data)


def _fallback_total_commits() -> int:
    with open(FIXTURES_DIR / "github_overview_fallback.json", "r", encoding="utf-8") as f:
        return int(json.load(f).get("total_commits", 0))


def _load_fallback_calendar(username: str) -> GitHubCalendarResponse:
    with open(FIXTURES_DIR / "github_calendar_fallback.json", "r", encoding="utf-8") as f:
        data = json.load(f)
    data["username"] = username
    data["is_mock"] = True
    data["cached_at"] = datetime.now(timezone.utc).isoformat()
    return GitHubCalendarResponse(**data)


class GitHubService:
    def __init__(self, transport_factory: Callable[[], GitHubTransport] = GitHubTransport):
        self._transport_factory = transport_factory
        self._refresh_locks: dict[str, asyncio.Lock] = {}
        self._last_good_overview: dict[str, GitHubOverviewResponse] = {}
        self._last_good_calendar: dict[str, GitHubCalendarResponse] = {}

    @staticmethod
    def _remember(store: dict, username: str, response) -> None:
        store.pop(username, None)
        store[username] = response
        while len(store) > MAX_REMEMBERED_USERS:
            store.pop(next(iter(store)))

    @staticmethod
    def _sample_response(store: dict, username: str, fallback_loader):
        last_good = store.get(username)
        if last_good is not None:
            return last_good.model_copy(
                update={
                    "is_mock": True,
                    "cached_at": datetime.now(timezone.utc).isoformat(),
                }
            )
        return fallback_loader(username)

    def _sample_overview(self, username: str) -> GitHubOverviewResponse:
        return self._sample_response(
            self._last_good_overview, username, _load_fallback_overview
        )

    def _sample_calendar(self, username: str) -> GitHubCalendarResponse:
        return self._sample_response(
            self._last_good_calendar, username, _load_fallback_calendar
        )

    def _lock_for(self, username: str) -> asyncio.Lock:
        lock = self._refresh_locks.setdefault(username, asyncio.Lock())
        if len(self._refresh_locks) > MAX_REFRESH_LOCKS:
            for key, candidate in list(self._refresh_locks.items()):
                if key != username and not candidate.locked():
                    del self._refresh_locks[key]
        return lock

    async def compute_total_commits(self, transport: GitHubTransport, username: str) -> Optional[int]:
        repos = await transport.get_pages(
            f"/users/{username}/repos", {"per_page": 100, "type": "owner"}, max_pages=10
        )
        if repos is None:
            return None
        if not repos:
            user_res = await transport.get(f"/users/{username}")
            return 0 if user_res.status_code == 200 else None

        tracked = [repo["name"] for repo in repos if not repo.get("fork") and repo.get("name")]
        semaphore = asyncio.Semaphore(COMMIT_FETCH_CONCURRENCY)

        async def count(repo_name: str) -> Optional[int]:
            async with semaphore:
                pages = await transport.get_pages(
                    f"/repos/{username}/{repo_name}/commits",
                    {"per_page": 100},
                    max_pages=50,
                    empty_status=409,
                )
                return None if pages is None else len(pages)

        counts = await asyncio.gather(*(count(name) for name in tracked))
        if any(value is None for value in counts):
            return None
        return sum(counts)

    async def refresh_commits(self, username: str) -> None:
        if not settings.GITHUB_TOKEN:
            return
        lock = self._lock_for(username)
        if lock.locked():
            return
        try:
            async with lock:
                try:
                    async with self._transport_factory() as transport:
                        total = await self.compute_total_commits(transport, username)
                    if total is None:
                        return
                    overview_key = f"overview_{username}"
                    state = get_cached(overview_key)
                    if isinstance(state, OverviewState):
                        still_sample = state.repos_from_fixture
                        updated = state.response.model_copy(
                            update={
                                "total_commits": total,
                                "is_mock": still_sample,
                            }
                        )
                        set_cached(
                            overview_key,
                            OverviewState(updated, True, state.repos_from_fixture),
                        )
                        if not updated.is_mock:
                            self._remember(
                                self._last_good_overview, username, updated
                            )
                except Exception:
                    logger.exception("Background commits refresh failed for %s", username)
        finally:
            self._refresh_locks.pop(username, None)

    async def get_overview(
        self, username: str, background_tasks=None
    ) -> GitHubOverviewResponse:
        cache_key = f"overview_{username}"
        state = get_cached(cache_key)
        if isinstance(state, OverviewState):
            if not state.commits_live and background_tasks is not None:
                background_tasks.add_task(self.refresh_commits, username)
            return state.response

        if not settings.GITHUB_TOKEN:
            fallback = _load_fallback_overview(username)
            set_cached(cache_key, OverviewState(fallback, False, True))
            return fallback

        try:
            async with self._transport_factory() as transport:
                user_res = await transport.get(f"/users/{username}")
                if user_res.status_code != 200 or not isinstance(user_res.data, dict):
                    fallback = self._sample_overview(username)
                    set_cached(cache_key, OverviewState(fallback, False, True))
                    return fallback
                user = user_res.data

                owned_repo_count = None
                if username.lower() == settings.GITHUB_USERNAME.lower():
                    owned_repo_count = await transport.get_owned_repo_count()
                public_repos = user.get("public_repos")
                if owned_repo_count is not None:
                    total_repos = owned_repo_count
                    repos_from_fixture = False
                elif isinstance(public_repos, int):
                    total_repos = public_repos
                    repos_from_fixture = False
                else:
                    total_repos = DEFAULT_TOTAL_REPOS
                    repos_from_fixture = True

                if background_tasks is not None:
                    total_commits = _fallback_total_commits()
                    live_commits = False
                    background_tasks.add_task(self.refresh_commits, username)
                else:
                    live_total = await self.compute_total_commits(transport, username)
                    if live_total is not None:
                        total_commits = live_total
                        live_commits = True
                    else:
                        total_commits = _fallback_total_commits()
                        live_commits = False

                response = GitHubOverviewResponse(
                    username=user.get("login", username),
                    name=user.get("name", "Jose Myrson O. Beros"),
                    bio=user.get(
                        "bio",
                        "Full-stack engineer building AI systems and scalable web applications.",
                    ),
                    avatar_url=user.get("avatar_url"),
                    html_url=user.get("html_url"),
                    total_repos=total_repos,
                    total_commits=total_commits,
                    followers=user.get("followers", 18),
                    following=user.get("following", 24),
                    status="Online",
                    is_mock=not live_commits or repos_from_fixture,
                    cached_at=datetime.now(timezone.utc).isoformat(),
                )
                set_cached(
                    cache_key,
                    OverviewState(response, live_commits, repos_from_fixture),
                )
                if not response.is_mock:
                    self._remember(self._last_good_overview, username, response)
                return response
        except Exception:
            logger.exception("Overview fetch failed for %s", username)
            fallback = self._sample_overview(username)
            set_cached(cache_key, OverviewState(fallback, False, True))
            return fallback

    async def get_calendar(self, username: str) -> GitHubCalendarResponse:
        cache_key = f"calendar_{username}"
        cached = get_cached(cache_key)
        if cached:
            return cached

        if not settings.GITHUB_TOKEN:
            fallback = _load_fallback_calendar(username)
            set_cached(cache_key, fallback)
            return fallback

        try:
            async with self._transport_factory() as transport:
                res = await transport.post_graphql(CALENDAR_QUERY, {"login": username})
            if res.status_code == 200 and isinstance(res.data, dict):
                cal_data = (
                    (res.data.get("data") or {})
                    .get("user", {})
                    .get("contributionsCollection", {})
                    .get("contributionCalendar", {})
                )
                if cal_data:
                    weeks = [
                        CalendarWeek(
                            days=[
                                CalendarDay(
                                    date=day.get("date", ""),
                                    count=day.get("contributionCount", 0),
                                    level=CONTRIBUTION_LEVELS.get(
                                        day.get("contributionLevel", "NONE"), 0
                                    ),
                                )
                                for day in week.get("contributionDays", [])
                            ]
                        )
                        for week in cal_data.get("weeks", [])
                    ]
                    response = GitHubCalendarResponse(
                        username=username,
                        total_contributions=cal_data.get("totalContributions", 0),
                        weeks=weeks,
                        is_mock=False,
                        cached_at=datetime.now(timezone.utc).isoformat(),
                    )
                    set_cached(cache_key, response)
                    self._remember(self._last_good_calendar, username, response)
                    return response
        except Exception:
            logger.exception("Calendar fetch failed for %s", username)

        fallback = self._sample_calendar(username)
        set_cached(cache_key, fallback)
        return fallback


github_service = GitHubService()
