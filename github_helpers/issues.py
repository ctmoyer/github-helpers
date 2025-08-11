"""Issue resource helpers.

Provides an iterator for repository issues with convenient filtering and a
lightweight Issue dataclass exposing commonly needed fields and derived
metadata.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterator, Iterable, Any, Optional, List
import re

from .client import GitHubClient


@dataclass
class Issue:
    id: int
    number: int
    title: str
    state: str
    state_reason: Optional[str]
    html_url: str
    user_login: Optional[str]
    author_association: Optional[str]
    body: Optional[str]
    labels: List[str]
    assignees: List[str]
    is_pull_request: bool
    created_at: str
    updated_at: str
    closed_at: Optional[str]
    comments: int
    milestone_title: Optional[str]
    reactions: dict[str, Any] | None
    raw: dict[str, Any]

    @property
    def linked_issue_numbers(self) -> list[int]:
        if not self.body:
            return []
        nums = {int(m) for m in re.findall(r"(?<![/])#(\d+)", self.body)}
        return sorted(nums)

    @property
    def pull_request_urls(self) -> list[str]:
        pr = self.raw.get("pull_request") if self.raw else None
        if not pr:
            return []
        return [v for v in pr.values() if isinstance(v, str) and v.startswith("http")]


class IssuesAPI:
    def __init__(self, client: GitHubClient):
        self.client = client

    def _issue_from_api(self, data: dict[str, Any]) -> Issue:
        return Issue(
            id=data.get("id"),
            number=data.get("number"),
            title=data.get("title"),
            state=data.get("state"),
            state_reason=data.get("state_reason"),
            html_url=data.get("html_url"),
            user_login=(data.get("user") or {}).get("login"),
            author_association=data.get("author_association"),
            body=data.get("body"),
            labels=[lbl.get("name") if isinstance(lbl, dict) else str(lbl) for lbl in data.get("labels", [])],
            assignees=[ass.get("login") for ass in data.get("assignees", []) if isinstance(ass, dict)],
            is_pull_request="pull_request" in data,
            created_at=data.get("created_at"),
            updated_at=data.get("updated_at"),
            closed_at=data.get("closed_at"),
            comments=data.get("comments", 0),
            milestone_title=(data.get("milestone") or {}).get("title") if data.get("milestone") else None,
            reactions=data.get("reactions"),
            raw=data,
        )

    def iter_repo_issues(
        self,
        owner: str,
        repo: str,
        *,
        state: str = "open",
        state_reason: Optional[str] = None,
        labels: Optional[Iterable[str]] = None,
        since: Optional[str] = None,
        creator: Optional[str] = None,
        mentioned: Optional[str] = None,
        assignee: Optional[str] = None,
        per_page: int = 100,
        include_pulls: bool = False,
    ) -> Iterator[Issue]:
        """Iterate issues in a repository.

        Parameters mirror GitHub's list issues API where practical. Pagination
        is handled automatically.
        https://docs.github.com/en/rest/issues/issues#list-repository-issues
        """
        params: dict[str, Any] = {"state": state, "per_page": per_page}
        if labels:
            params["labels"] = ",".join(labels)
        if since:
            params["since"] = since
        if creator:
            params["creator"] = creator
        if mentioned:
            params["mentioned"] = mentioned
        if assignee:
            params["assignee"] = assignee
        if state_reason:  # Beta param: closed issue reason (completed, not_planned, etc.)
            params["state_reason"] = state_reason

        path = f"/repos/{owner}/{repo}/issues"
        for raw in self.client.iter_paginated(path, **params):
            # GitHub returns pull requests in this endpoint; filter unless requested
            if ("pull_request" in raw) and not include_pulls:
                continue
            yield self._issue_from_api(raw)
