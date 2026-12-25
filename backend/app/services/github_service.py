import asyncio
import json
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

import httpx

from app.core.config import settings
from app.core.cache import get_cached, set_cached
from app.core.config import settings
from app.core.github_transport import GitHubTransport
from app.models.github import (
    GitHubOverviewResponse,
    GitHubCalendarResponse,
    CalendarWeek,
    CalendarDay,
)

logger = logging.getLogger(__name__)

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures"
GITHUB_API = "https://api.github.com"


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


def _headers() -> dict:
    headers = {
        "Accept": "application/vnd.github.v3+json",
        "User-Agent": "Personal-Portfolio-Proxy",
    }
    if settings.GITHUB_TOKEN:
        headers["Authorization"] = f"Bearer {settings.GITHUB_TOKEN}"
    return headers


async def _fetch_user(client: httpx.AsyncClient, username: str, headers: dict) -> Optional[dict]:
    """Fetch public user profile information via REST."""
    res = await client.get(f"{GITHUB_API}/users/{username}", headers=headers)
    if res.status_code != 200:
        logger.warning("GitHub user fetch %s -> %s", username, res.status_code)
        return None
    data = res.json()
    if not isinstance(data, dict):
        return None
    return data


async def _fetch_annual_commits(client: httpx.AsyncClient, username: str, headers: dict) -> Optional[int]:
    """Fetch rolling 365-day commit contributions authored by the user via GraphQL."""
    query = """
    query($login: String!) {
      user(login: $login) {
        contributionsCollection {
          totalCommitContributions
        }
      }
    }
    """
    res = await client.post(
        f"{GITHUB_API}/graphql",
        json={"query": query, "variables": {"login": username}},
        headers=headers,
    )
    if res.status_code != 200:
        logger.warning("GraphQL annual commits fetch %s -> %s", username, res.status_code)
        return None
    body = res.json()
    if not isinstance(body, dict) or body.get("errors"):
        logger.warning("GraphQL annual commits returned errors or non-dict for %s", username)
        return None
    try:
        count = (
            body.get("data", {})
            .get("user", {})
            .get("contributionsCollection", {})
            .get("totalCommitContributions")
        )
        if isinstance(count, int) and not isinstance(count, bool):
            return count
        return None
    except Exception:
        logger.exception("Error extracting totalCommitContributions for %s", username)
        return None


class GitHubService:
    @staticmethod
    async def get_overview(username: str) -> GitHubOverviewResponse:
        cache_key = f"overview_{username}"
        cached = get_cached(cache_key)
        if cached:
            return cached

        # If no token is configured, immediately return deterministic fallback
        if not settings.GITHUB_TOKEN:
            fallback = _load_fallback_overview(username)
            set_cached(cache_key, OverviewState(fallback, False, True))
            return fallback

        try:
            async with httpx.AsyncClient(timeout=6.0) as client:
                user, annual_commits = await asyncio.gather(
                    _fetch_user(client, username, headers),
                    _fetch_annual_commits(client, username, headers),
                )

                if (
                    user is not None
                    and isinstance(user.get("public_repos"), int)
                    and not isinstance(user.get("public_repos"), bool)
                    and annual_commits is not None
                ):
                    response = GitHubOverviewResponse(
                        username=user.get("login", username),
                        name=user.get("name", "Jose Myrson O. Beros"),
                        bio=user.get("bio", "Full-stack engineer building AI systems and scalable web applications."),
                        avatar_url=user.get("avatar_url"),
                        html_url=user.get("html_url"),
                        total_repos=user["public_repos"],
                        total_commits=annual_commits,
                        followers=user.get("followers", 18),
                        following=user.get("following", 24),
                        status="Online",
                        is_mock=False,
                        cached_at=datetime.now(timezone.utc).isoformat(),
                    )
                    set_cached(cache_key, response)
                    return response

                logger.warning(
                    "Overview partial failure for %s (user=%s, commits=%s), serving fallback",
                    username,
                    user is not None,
                    annual_commits is not None,
                )
                fallback = _load_fallback_overview(username)
                set_cached(cache_key, fallback)
                return fallback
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
                                    level=CONTRIBUTION_LEVELS.get(day.get("contributionLevel", "NONE"), 0),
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
