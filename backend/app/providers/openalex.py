"""OpenAlex client for the research network: works, the works that cite them, and researcher profiles.

OpenAlex (openalex.org) is a free, open (CC0) index of scholarly works, authors, sources (journals) and institutions.
Since 2025 it meters usage in credits (about 1,000 a day without a key, seen in its X-RateLimit headers), so the network
is cached per project and every call here asks for only the fields it uses, many ids at a time.
"""

from typing import Any

import httpx

from app.config import Settings
from app.providers.http import ProviderHttp
from app.providers.rate_limit import RateLimiter

BASE_URL = "https://api.openalex.org"
BATCH = 50  # ids per filter ("doi:a|b|c"); OpenAlex accepts up to 100
WORK_FIELDS = "id,doi,ids,title,publication_year,authorships,primary_location,referenced_works,related_works,cited_by_count,biblio"
AUTHOR_FIELDS = "id,display_name,orcid,works_count,cited_by_count,summary_stats,last_known_institutions"


def short_id(openalex_url: str) -> str:
    """"https://openalex.org/W123" -> "W123"."""
    return openalex_url.rstrip("/").rsplit("/", 1)[-1]


class OpenAlexClient:
    name = "openalex"

    def __init__(self, client: httpx.AsyncClient, settings: Settings, rate_limiter: RateLimiter | None = None) -> None:
        self._identity: dict[str, str] = {}
        if settings.openalex_mailto:
            self._identity["mailto"] = settings.openalex_mailto  # OpenAlex's "polite pool": optional, never defaulted
        if settings.openalex_api_key:
            self._identity["api_key"] = settings.openalex_api_key.get_secret_value()
        self._http = ProviderHttp(self.name, client, rate_limiter or RateLimiter(settings.openalex_requests_per_second),
                                  timeout=settings.http_timeout_seconds, backoff=settings.retry_backoff_seconds)

    async def _get(self, path: str, params: dict[str, str | int]) -> dict[str, Any]:
        response = await self._http.get(f"{BASE_URL}{path}", {**params, **self._identity})
        return response.json()

    async def _filter_works(self, key: str, values: list[str], **extra: str | int) -> list[dict]:
        """Works matching any of `values` for filter `key`, many per request."""
        found: list[dict] = []
        values = [v for v in dict.fromkeys(values) if v and "|" not in v and "," not in v]  # "|" and "," would break the filter
        for start in range(0, len(values), BATCH):
            chunk = values[start:start + BATCH]
            data = await self._get("/works", {"filter": f"{key}:{'|'.join(chunk)}", "per-page": BATCH, "select": WORK_FIELDS, **extra})
            found += data.get("results", [])
        return found

    async def works_by_doi(self, dois: list[str]) -> list[dict]:
        return await self._filter_works("doi", [d.lower() for d in dois])

    async def works_by_pmid(self, pmids: list[str]) -> list[dict]:
        return await self._filter_works("pmid", pmids)

    async def works_by_id(self, ids: list[str]) -> list[dict]:
        return await self._filter_works("openalex", [short_id(i) for i in ids])

    async def citing(self, work_ids: list[str], limit: int) -> list[dict]:
        """The most-cited works that cite any of `work_ids` (one request)."""
        ids = [short_id(i) for i in work_ids][:BATCH]
        if not ids or limit <= 0:
            return []
        data = await self._get("/works", {"filter": f"cites:{'|'.join(ids)}", "sort": "cited_by_count:desc", "per-page": min(limit, 200),
                                          "select": WORK_FIELDS})
        return data.get("results", [])

    async def author(self, author_id: str) -> dict:
        return await self._get(f"/authors/{short_id(author_id)}", {"select": AUTHOR_FIELDS})

    async def works_by_author(self, author_id: str, limit: int = 10) -> list[dict]:
        data = await self._get("/works", {"filter": f"author.id:{short_id(author_id)}", "sort": "cited_by_count:desc", "per-page": limit,
                                          "select": WORK_FIELDS})
        return data.get("results", [])
