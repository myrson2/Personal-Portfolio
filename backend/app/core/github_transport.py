from dataclasses import dataclass, field
from typing import Any, Optional
from urllib.parse import parse_qs, urlparse

import httpx

from app.core.config import settings

GITHUB_API = "https://api.github.com"
REST_TIMEOUT = 5.0
GRAPHQL_TIMEOUT = 6.0
DEFAULT_REPO_META = {"stars": 0, "forks": 0, "language": None, "pushed_at": None}


@dataclass(frozen=True)
class TransportResponse:
    status_code: int
    data: Any = None
    headers: dict = field(default_factory=dict)


def _link_target(link_header: Optional[str], rel: str) -> Optional[str]:
    if not link_header:
        return None
    for part in link_header.split(","):
        part = part.strip()
        if f'rel="{rel}"' in part:
            start, end = part.find("<"), part.find(">")
            if start != -1 and end > start:
                return part[start + 1 : end]
    return None


def parse_next_link(link_header: Optional[str]) -> Optional[str]:
    return _link_target(link_header, "next")


def parse_last_page(link_header: Optional[str]) -> Optional[int]:
    target = _link_target(link_header, "last")
    if not target:
        return None
    try:
        return int(parse_qs(urlparse(target).query)["page"][0])
    except (KeyError, IndexError, ValueError):
        return None


class GitHubTransport:
    """Single upstream transport adapter for GitHub REST and GraphQL."""

    def __init__(self, client: Optional[httpx.AsyncClient] = None):
        self._client = client
        self._owns_client = client is None

    async def __aenter__(self) -> "GitHubTransport":
        if self._owns_client:
            self._client = httpx.AsyncClient(timeout=REST_TIMEOUT)
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        if self._owns_client and self._client is not None:
            await self._client.aclose()

    def _headers(self) -> dict:
        headers = {
            "Accept": "application/vnd.github.v3+json",
            "User-Agent": "Personal-Portfolio-Proxy",
        }
        if settings.GITHUB_TOKEN:
            headers["Authorization"] = f"Bearer {settings.GITHUB_TOKEN}"
        return headers

    @staticmethod
    def _decode(res) -> tuple[bool, Any]:
        try:
            return True, res.json()
        except (ValueError, TypeError):
            return False, None

    async def _send(self, request) -> TransportResponse:
        try:
            res = await request
        except httpx.HTTPError:
            return TransportResponse(status_code=0)
        ok, data = self._decode(res)
        if not ok:
            return TransportResponse(status_code=0)
        return TransportResponse(res.status_code, data, dict(res.headers or {}))

    async def get(self, path: str, params: Optional[dict] = None) -> TransportResponse:
        return await self._send(
            self._client.get(
                f"{GITHUB_API}{path}", params=params, headers=self._headers()
            )
        )

    async def get_pages(
        self,
        path: str,
        params: Optional[dict] = None,
        max_pages: int = 10,
        empty_status: Optional[int] = None,
    ) -> Optional[list]:
        params = dict(params or {})
        pages: list = []
        for _ in range(max_pages):
            res = await self.get(path, params=params)
            if empty_status is not None and res.status_code == empty_status:
                return []
            if res.status_code != 200 or not isinstance(res.data, list):
                return None
            pages.extend(res.data)
            next_url = parse_next_link(res.headers.get("link"))
            if next_url:
                next_page = parse_qs(urlparse(next_url).query).get("page")
                if not next_page:
                    break
                params["page"] = int(next_page[0])
            elif len(res.data) >= params.get("per_page", 100):
                params["page"] = params.get("page", 1) + 1
            else:
                break
        return pages

    async def get_owned_repo_count(self) -> Optional[int]:
        res = await self.get(
            "/user/repos",
            params={"per_page": 1, "page": 1, "affiliation": "owner", "visibility": "all"},
        )
        if res.status_code != 200 or not isinstance(res.data, list):
            return None
        return parse_last_page(res.headers.get("link")) or len(res.data)

    async def get_repo_meta(self, owner: str, repo: str) -> dict:
        res = await self.get(f"/repos/{owner}/{repo}")
        if res.status_code != 200 or not isinstance(res.data, dict):
            return dict(DEFAULT_REPO_META)
        return {
            "stars": res.data.get("stargazers_count", 0),
            "forks": res.data.get("forks_count", 0),
            "language": res.data.get("language"),
            "pushed_at": res.data.get("pushed_at"),
        }

    async def post_graphql(self, query: str, variables: dict) -> TransportResponse:
        return await self._send(
            self._client.post(
                f"{GITHUB_API}/graphql",
                json={"query": query, "variables": variables},
                headers=self._headers(),
                timeout=GRAPHQL_TIMEOUT,
            )
        )
