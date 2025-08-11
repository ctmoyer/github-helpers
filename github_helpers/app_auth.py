"""GitHub App authentication helpers.

This module loads environment variables (from .env if present) and
provides helpers to create installation access tokens for a GitHub App.

Environment variables used:
- GITHUB_APP_ID                 (required)
- GITHUB_APP_PRIVATE_KEY_PATH   (path to .pem private key file, required)
- GITHUB_APP_INSTALLATION_ID    (optional shortcut; if absent we can resolve via repo)
- GITHUB_REPO_OWNER             (required only if installation id not provided; used to resolve installation)
- GITHUB_REPO_NAME              (required only if installation id not provided; used to resolve installation)
- GITHUB_API_BASE_URL           (optional, default https://api.github.com)

Resolution logic:
If an installation id is passed explicitly to get_installation_token() it is used.
Else if GITHUB_APP_INSTALLATION_ID is set it is used.
Else the code queries /repos/{owner}/{name}/installation using GITHUB_REPO_OWNER and GITHUB_REPO_NAME
to discover the installation id (both must be set in that case).

Usage:
    from github_helpers.app_auth import GitHubAppAuthenticator
    auth = GitHubAppAuthenticator()
    # Option A: explicit installation id
    token = auth.get_installation_token(installation_id="123456")
    # Option B: rely on GITHUB_APP_INSTALLATION_ID in environment
    token = auth.get_installation_token()
    # Option C: rely on repo owner/name (GITHUB_REPO_OWNER / GITHUB_REPO_NAME) to auto-resolve
    token = auth.get_installation_token()

The returned token can be supplied to GitHubClient(token=...).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Optional, TYPE_CHECKING
import os
import time
import json
import logging

import jwt  # PyJWT
import requests
from dotenv import load_dotenv

log = logging.getLogger(__name__)

# Load .env once at import (no error if missing)
load_dotenv()

DEFAULT_BASE_URL = os.getenv("GITHUB_API_BASE_URL", "https://api.github.com")


class GitHubAppAuthError(RuntimeError):
    pass


@dataclass
class _CachedToken:
    token: str
    expires_at: datetime

    @property
    def expired(self) -> bool:
        # Renew 60s early to be safe
        return datetime.now(timezone.utc) > (self.expires_at - timedelta(seconds=60))


@dataclass
class GitHubAppAuthenticator:
    app_id: str | None = None
    private_key_path: str | None = None
    base_url: str = DEFAULT_BASE_URL
    # Optional explicit installation id; if not provided we derive via repo
    default_installation_id: str | None = None
    # Target repository (owner / name) required for automatic installation resolution
    repo_owner: str | None = None
    repo_name: str | None = None

    _app_jwt_cache: _CachedToken | None = None
    _installation_tokens: dict[str, _CachedToken] = None  # type: ignore
    _resolved_installation_id: str | None = None

    def __post_init__(self) -> None:
        if self.app_id is None:
            self.app_id = os.getenv("GITHUB_APP_ID")
        if self.private_key_path is None:
            self.private_key_path = os.getenv("GITHUB_APP_PRIVATE_KEY_PATH")
        if self.default_installation_id is None:
            self.default_installation_id = os.getenv("GITHUB_APP_INSTALLATION_ID") or None
        # Load repo owner/name if present (required if no installation id supplied)
        if self.repo_owner is None:
            self.repo_owner = os.getenv("GITHUB_REPO_OWNER")
        if self.repo_name is None:
            self.repo_name = os.getenv("GITHUB_REPO_NAME")
        if not self.app_id or not self.private_key_path:
            raise GitHubAppAuthError("GITHUB_APP_ID and GITHUB_APP_PRIVATE_KEY_PATH must be set")
        self._installation_tokens = {}

    # --- Private helpers -------------------------------------------------
    def _read_private_key(self) -> str:
        path = Path(self.private_key_path).expanduser()
        if not path.is_file():
            raise GitHubAppAuthError(f"Private key file not found: {path}")
        return path.read_text()

    def _generate_app_jwt(self) -> _CachedToken:
        now = datetime.now(timezone.utc)
        payload = {
            "iat": int(now.timestamp()) - 60,  # backdate slightly
            "exp": int((now + timedelta(minutes=9)).timestamp()),  # Max 10m
            "iss": self.app_id,
        }
        key = self._read_private_key()
        encoded = jwt.encode(payload, key, algorithm="RS256")
        return _CachedToken(token=encoded, expires_at=now + timedelta(minutes=9))

    def _get_app_jwt(self) -> str:
        if self._app_jwt_cache is None or self._app_jwt_cache.expired:
            self._app_jwt_cache = self._generate_app_jwt()
        return self._app_jwt_cache.token

    def _request(self, method: str, path: str, *, auth: str | None = None, **kwargs: Any) -> requests.Response:
        url = f"{self.base_url}{path}"
        headers = kwargs.pop("headers", {})
        headers.setdefault("Accept", "application/vnd.github+json")
        headers.setdefault("User-Agent", "github-helpers/0.1.0")
        if auth:
            headers["Authorization"] = f"Bearer {auth}"
        resp = requests.request(method, url, headers=headers, **kwargs)
        if resp.status_code >= 400:
            try:
                detail = resp.json()
            except Exception:
                detail = resp.text
            raise GitHubAppAuthError(f"GitHub API error {resp.status_code} for {path}: {detail}")
        return resp

    # --- Installation discovery (via repository) ------------------------
    def _fetch_repo_installation_id(self) -> str:
        if not self.repo_owner or not self.repo_name:
            raise GitHubAppAuthError(
                "Repository owner/name required to resolve installation id. Set repo_owner/repo_name "
                "arguments or GITHUB_REPO_OWNER / GITHUB_REPO_NAME environment variables, or provide an installation id."
            )
        jwt_token = self._get_app_jwt()
        resp = self._request(
            "GET",
            f"/repos/{self.repo_owner}/{self.repo_name}/installation",
            auth=jwt_token,
        )
        data = resp.json()
        inst_id = data.get("id")
        if not inst_id:
            raise GitHubAppAuthError(
                f"Unable to determine installation id for {self.repo_owner}/{self.repo_name}: {data}"
            )
        return str(inst_id)

    def resolve_installation_id(self, installation_id: str | None = None) -> str:
        if installation_id:
            return installation_id
        if self.default_installation_id:
            return self.default_installation_id
        if self._resolved_installation_id:
            return self._resolved_installation_id
        self._resolved_installation_id = self._fetch_repo_installation_id()
        return self._resolved_installation_id

    # --- Installation token handling -------------------------------------
    def _fetch_installation_token(self, installation_id: str) -> _CachedToken:
        jwt_token = self._get_app_jwt()
        resp = self._request(
            "POST",
            f"/app/installations/{installation_id}/access_tokens",
            auth=jwt_token,
        )
        data = resp.json()
        token = data["token"]
        expires_at = datetime.fromisoformat(data["expires_at"].replace("Z", "+00:00"))
        return _CachedToken(token=token, expires_at=expires_at)

    def get_installation_token(self, installation_id: str | None = None) -> str:
        installation_id = self.resolve_installation_id(installation_id)
        cached = self._installation_tokens.get(installation_id)
        if cached is None or cached.expired:
            cached = self._fetch_installation_token(installation_id)
            self._installation_tokens[installation_id] = cached
        return cached.token

    # --- Convenience ------------------------------------------------------
    if TYPE_CHECKING:  # pragma: no cover
        from .client import GitHubClient

    def get_authenticated_client(self, installation_id: str | None = None) -> "GitHubClient":
        from .client import GitHubClient
        token = self.get_installation_token(installation_id)
        return GitHubClient(token=token, base_url=self.base_url, authenticator=self)
