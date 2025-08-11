"""Core lightweight GitHub client wrapper.

Provides only the low-level HTTP + pagination utilities. Higher level
resource helpers (Issues, etc.) live in sibling modules and accept an
instance of this client.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterator, Any, Optional, Union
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

    def get(self, path: str, **params: Any) -> Union[dict[str, Any], list[dict[str, Any]]]:
        """Perform a GET request returning decoded JSON (dict or list)."""
        resp = self._get_session().get(f"{self.base_url}{path}", params=params)
        resp.raise_for_status()
        return resp.json()

    def iter_paginated(self, path: str, per_page: int = 100, **params: Any) -> Iterator[dict[str, Any]]:
        """Generic pagination helper yielding raw JSON items (list endpoints)."""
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