"""Core lightweight GitHub client wrapper.

Provides only the low-level HTTP + pagination utilities. Higher level
resource helpers (Issues, etc.) live in sibling modules and accept an
instance of this client.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterator, Any, Optional, Union
import requests

from github_helpers.app_auth import GitHubAppAuthenticator


@dataclass
class GitHubClient:
    token: str
    base_url: str = "https://api.github.com"
    session: Optional[requests.Session] = None
    authenticator: Optional[GitHubAppAuthenticator] = None  # Add authenticator for token refresh

    def _get_session(self) -> requests.Session:
        if self.session is None:
            self.session = requests.Session()
            self.session.headers.update({
                "Authorization": f"Bearer {self.token}",
                "Accept": "application/vnd.github+json",
                "User-Agent": "github-helpers/0.1.0"
            })
        return self.session

    def _update_headers(self):
        """Update session headers with the current token."""
        self.session.headers.update({
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/vnd.github+json",
            "User-Agent": "github-helpers/0.1.0"
        })

    def _refresh_token(self):
        """Refresh the token using the authenticator."""
        if not self.authenticator:
            raise RuntimeError("Authenticator is not set. Cannot refresh token.")
        self.token = self.authenticator.get_installation_token()
        self._update_headers()

    def get(self, path: str, **params: Any) -> Union[dict[str, Any], list[dict[str, Any]]]:
        """Perform a GET request with automatic token refresh on auth errors."""
        try:
            resp = self._get_session().get(f"{self.base_url}{path}", params=params)
            resp.raise_for_status()
            return resp.json()
        except requests.exceptions.HTTPError as e:
            if resp.status_code in {401, 403}:  # Handle auth errors
                self._refresh_token()
                return self.get(path, **params)  # Retry the request
            raise e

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