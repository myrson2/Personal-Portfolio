import asyncio
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

import httpx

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
OVERVIEW_TIMEOUT_SECONDS = 6.0
MAX_REMEMBERED_USERS = 32

ANNUAL_COMMITS_QUERY = (
    "query($login: String!) { user(login: $login) "
    "{ contributionsCollection { totalCommitContributions } } }"
)


def _headers() -> dict:
    """Shared GitHub REST/GraphQL headers (also used by project_service)."""
    headers = {
        "Accept": "application/vnd.github.v3+json",
        "User-Agent": "Personal-Portfolio-Proxy",
    }
    if settings.GITHUB_TOKEN:
        headers["Authorization"] = f"Bearer {settings.GITHUB_TOKEN}"
    return headers


def _is_valid_count(value) -> bool:
    """Strict non-boolean integer check for GitHub counts."""
    return isinstance(value, int) and not isinstance(value, bool)


async def _fetch_user(
    client: httpx.AsyncClient, username: str, headers: dict
) -> Optional[dict]:
    """Fetch GET /users/{username}; return the user dict or None on any failure."""
    try:
        res = await client.get(f"{GITHUB_API}/users/{username}", headers=headers)
        if res.status_code != 200:
            logger.warning(
                "GitHub user profile fetch for %s failed with status %s",
                username,
                res.status_code,
            )
            return None
        data = res.json()
        if not isinstance(data, dict):
            logger.warning("GitHub user profile payload for %s is not an object", username)
            return None
        return data
    except Exception as exc:
        logger.warning("GitHub user profile fetch failed for %s: %s", username, exc)
        return None


async def _fetch_annual_commits(
    client: httpx.AsyncClient, username: str, headers: dict
) -> Optional[int]:
    """Fetch rolling 365-day totalCommitContributions via GraphQL; None on failure."""
    try:
        res = await client.post(
            f"{GITHUB_API}/graphql",
            json={
                "query": ANNUAL_COMMITS_QUERY,
                "variables": {"login": username},
            },
            headers=headers,
        )
        if res.status_code != 200:
            logger.warning(
                "GitHub GraphQL commits fetch for %s failed with status %s",
                username,
                res.status_code,
            )
            return None
        body = res.json()
        if not isinstance(body, dict) or body.get("errors"):
            logger.warning("GitHub GraphQL commits fetch for %s returned errors", username)
            return None
        data = body.get("data")
        if not isinstance(data, dict):
            return None
        user = data.get("user")
        if not isinstance(user, dict):
            return None
        collection = user.get("contributionsCollection")
        if not isinstance(collection, dict):
            return None
        total = collection.get("totalCommitContributions")
        return total if _is_valid_count(total) else None
    except Exception as exc:
        logger.warning("GitHub GraphQL commits fetch failed for %s: %s", username, exc)
        return None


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


def _load_fallback_overview(username: str) -> GitHubOverviewResponse:
    with open(FIXTURES_DIR / "github_overview_fallback.json", "r", encoding="utf-8") as f:
        data = json.load(f)
    data["username"] = username
    data["is_mock"] = True
    data["cached_at"] = datetime.now(timezone.utc).isoformat()
    return GitHubOverviewResponse(**data)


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

    def _sample_calendar(self, username: str) -> GitHubCalendarResponse:
        return self._sample_response(
            self._last_good_calendar, username, _load_fallback_calendar
        )

    async def get_overview(self, username: str) -> GitHubOverviewResponse:
        cache_key = f"overview_{username}"
        cached = get_cached(cache_key)
        if cached is not None:
            return cached

        if not settings.GITHUB_TOKEN:
            fallback = _load_fallback_overview(username)
            set_cached(cache_key, fallback)
            return fallback

        headers = _headers()
        user = None
        annual_commits = None
        try:
            async with httpx.AsyncClient(timeout=OVERVIEW_TIMEOUT_SECONDS) as client:
                user, annual_commits = await asyncio.gather(
                    _fetch_user(client, username, headers),
                    _fetch_annual_commits(client, username, headers),
                )
        except Exception:
            logger.exception("Overview fetch failed for %s", username)

        public_repos = user.get("public_repos") if user is not None else None
        if user is None or annual_commits is None or not _is_valid_count(public_repos):
            logger.warning(
                "Overview upstream telemetry incomplete for %s; serving fallback fixture",
                username,
            )
            fallback = _load_fallback_overview(username)
            set_cached(cache_key, fallback)
            return fallback

        response = GitHubOverviewResponse(
            username=user.get("login") or username,
            name=user.get("name"),
            bio=user.get("bio"),
            avatar_url=user.get("avatar_url"),
            html_url=user.get("html_url") or f"https://github.com/{username}",
            total_repos=public_repos,
            total_commits=annual_commits,
            followers=user.get("followers") if _is_valid_count(user.get("followers")) else 0,
            following=user.get("following") if _is_valid_count(user.get("following")) else 0,
            status="Online",
            is_mock=False,
            cached_at=datetime.now(timezone.utc).isoformat(),
        )
        set_cached(cache_key, response)
        return response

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
