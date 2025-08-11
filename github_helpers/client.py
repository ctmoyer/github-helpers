"""Core lightweight GitHub client wrapper.

Placeholder for future implementation providing:
- Auth handling (token, app, etc.)
- Pagination helpers returning iterables / generators
- Convenience methods for common permission checks

Design goals:
- Minimal dependencies (consider httpx optional)
- Clear type hints for models
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Iterator, Any, Optional
import requests


@dataclass
class GitHubClient:
    token: str
    base_url: str = "https://api.github.com"
    session: Optional[requests.Session] = None

    def _get_session(self) -> requests.Session:
        if self.session is None:
            self.session = requests.Session()
            self.session.headers.update({
                "Authorization": f"Bearer {self.token}",
                "Accept": "application/vnd.github+json",
                "User-Agent": "github-helpers/0.1.0"
            })
        return self.session

    def get(self, path: str, **params: Any) -> dict[str, Any]:
        resp = self._get_session().get(f"{self.base_url}{path}", params=params)
        resp.raise_for_status()
        return resp.json()

    def iter_paginated(self, path: str, per_page: int = 100, **params: Any) -> Iterator[dict[str, Any]]:
        page = 1
        while True:
            data = self.get(path, per_page=per_page, page=page, **params)
            if not isinstance(data, list) or not data:
                break
            for item in data:
                yield item
            if len(data) < per_page:
                break
            page += 1
