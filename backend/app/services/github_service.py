import asyncio
import json
import logging
from pathlib import Path
from datetime import datetime, timezone
from typing import Optional

import httpx

from app.core.config import settings
from app.core.cache import get_cached, set_cached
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
    fixture_path = FIXTURES_DIR / "github_overview_fallback.json"
    with open(fixture_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    data["username"] = username
    data["is_mock"] = True
    data["cached_at"] = datetime.now(timezone.utc).isoformat()
    return GitHubOverviewResponse(**data)


def _load_fallback_calendar(username: str) -> GitHubCalendarResponse:
    fixture_path = FIXTURES_DIR / "github_calendar_fallback.json"
    with open(fixture_path, "r", encoding="utf-8") as f:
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
            set_cached(cache_key, fallback)
            return fallback

        headers = _headers()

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
            fallback = _load_fallback_overview(username)
            set_cached(cache_key, fallback)
            return fallback

    @staticmethod
    async def get_calendar(username: str) -> GitHubCalendarResponse:
        cache_key = f"calendar_{username}"
        cached = get_cached(cache_key)
        if cached:
            return cached

        # If no token is configured, use fallback fixture
        if not settings.GITHUB_TOKEN:
            fallback = _load_fallback_calendar(username)
            set_cached(cache_key, fallback)
            return fallback

        graphql_query = """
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

        headers = _headers()

        try:
            async with httpx.AsyncClient(timeout=6.0) as client:
                res = await client.post(
                    "https://api.github.com/graphql",
                    json={"query": graphql_query, "variables": {"login": username}},
                    headers=headers,
                )
                if res.status_code == 200:
                    body = res.json()
                    cal_data = (
                        body.get("data", {})
                        .get("user", {})
                        .get("contributionsCollection", {})
                        .get("contributionCalendar", {})
                    )
                    if cal_data:
                        raw_weeks = cal_data.get("weeks", [])
                        level_map = {
                            "NONE": 0,
                            "FIRST_QUARTILE": 1,
                            "SECOND_QUARTILE": 2,
                            "THIRD_QUARTILE": 3,
                            "FOURTH_QUARTILE": 4,
                        }
                        weeks = []
                        for rw in raw_weeks:
                            days = []
                            for rd in rw.get("contributionDays", []):
                                days.append(CalendarDay(
                                    date=rd.get("date", ""),
                                    count=rd.get("contributionCount", 0),
                                    level=level_map.get(rd.get("contributionLevel", "NONE"), 0),
                                ))
                            weeks.append(CalendarWeek(days=days))

                        calendar_res = GitHubCalendarResponse(
                            username=username,
                            total_contributions=cal_data.get("totalContributions", 0),
                            weeks=weeks,
                            is_mock=False,
                            cached_at=datetime.now(timezone.utc).isoformat(),
                        )
                        set_cached(cache_key, calendar_res)
                        return calendar_res

            fallback = _load_fallback_calendar(username)
            set_cached(cache_key, fallback)
            return fallback
        except Exception:
            logger.exception("Calendar fetch failed for %s", username)
            fallback = _load_fallback_calendar(username)
            set_cached(cache_key, fallback)
            return fallback
