"""Issue resource helpers.

Provides an iterator for repository issues with convenient filtering and a
lightweight Issue dataclass exposing commonly needed fields and derived
metadata.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterator, Iterable, Any, Optional, List
import re
import os
import logging

from .client import GitHubClient

# Configure logging
logging.basicConfig(level=logging.WARNING)
logger = logging.getLogger(__name__)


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


# Lightweight event model for building temporal context for an issue
@dataclass
class IssueEvent:
    type: str  # 'comment' | 'cross_reference' | 'pull_request' | 'mention' | 'commit_reference'
    created_at: str
    actor_login: Optional[str]
    html_url: Optional[str]
    text: Optional[str]
    raw: dict[str, Any] | None


@dataclass
class CommentEvent(IssueEvent):
    id: int


@dataclass
class CrossReferenceEvent(IssueEvent):
    source_number: Optional[int]  # Issue/PR number if available
    source_html_url: Optional[str]
    source_type: Optional[str]  # 'issue' | 'pull_request' | 'commit' | other
    source_title: Optional[str]
    is_pull_request: Optional[bool]


@dataclass
class MentionEvent(IssueEvent):
    referenced_number: int
    referenced_owner: Optional[str] = None
    referenced_repo: Optional[str] = None
    is_pull_request: Optional[bool] = None  # unknown unless resolved later


class IssuesAPI:
    def __init__(self, client: GitHubClient):
        self.client = client

    def _get_owner_and_repo(self, owner: Optional[str], repo: Optional[str]) -> tuple[str, str]:
        """Helper to resolve owner and repo from client defaults if not provided."""
        resolved_owner = owner or self.client.authenticator.repo_owner
        resolved_repo = repo or self.client.authenticator.repo_name
        if not resolved_owner or not resolved_repo:
            raise ValueError("Owner and repo must be provided or configured in the client.")
        
        return resolved_owner, resolved_repo

    def _issue_from_api(self, data: dict[str, Any]) -> Issue:
        logger.debug(f"Raw issue data: {data}")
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
        owner: Optional[str] = None,
        repo: Optional[str] = None,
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
        owner, repo = self._get_owner_and_repo(owner, repo)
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

    def get_issue_context(
        self,
        issue_number: int,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        *,
        include_content: bool = False,
    ) -> List[IssueEvent]:
        """Build a temporally ordered context of events for an issue.

        Combines:
        - Comments
        - Cross-references from the issue timeline (e.g., PRs referencing this issue)
        - Mentions inferred from comment text (e.g., "#123")

        Returns a list of IssueEvent dataclasses sorted by created_at.
        If include_content=True, the `text` field is populated when available.
        """
        owner, repo = self._get_owner_and_repo(owner, repo)

        # Debug logging for owner, repo, and comments_path
        logger.debug(f"Resolved owner: {owner}, repo: {repo}")

        events: List[IssueEvent] = []

        def _parse_mentions(text: Optional[str], created_at: str, actor: Optional[str], html_url: Optional[str]):
            if not text:
                return
            for m in re.findall(r"(?<![/])#(\d+)", text):
                try:
                    ref_num = int(m)
                except ValueError:
                    continue
                events.append(
                    MentionEvent(
                        type="mention",
                        created_at=created_at,
                        actor_login=actor,
                        html_url=html_url,
                        text=None,
                        raw=None,
                        referenced_number=ref_num,
                    )
                )

        # 1) Comments
        comments_path = f"/repos/{owner}/{repo}/issues/{issue_number}/comments"
        logger.debug(f"Constructed comments_path: {comments_path}")

        for c in self.client.iter_paginated(comments_path, per_page=100):
            body = c.get("body") if include_content else None
            evt = CommentEvent(
                type="comment",
                created_at=c.get("created_at"),
                actor_login=(c.get("user") or {}).get("login"),
                html_url=c.get("html_url"),
                text=body,
                raw=c,
                id=c.get("id"),
            )
            events.append(evt)
            # Mentions inside the comment body
            _parse_mentions(c.get("body"), c.get("created_at"), (c.get("user") or {}).get("login"), c.get("html_url"))

        # 2) Cross references via timeline (best-effort; may need preview header)
        timeline_path = f"/repos/{owner}/{repo}/issues/{issue_number}/timeline"
        try:
            for item in self.client.iter_paginated(timeline_path, per_page=100):
                event_type = item.get("event")
                if event_type != "cross-referenced":
                    continue
                src = (item.get("source") or {})
                src_issue = src.get("issue") or {}
                is_pr = isinstance(src_issue, dict) and ("pull_request" in src_issue)
                title = src_issue.get("title") if isinstance(src_issue, dict) else None
                body = src_issue.get("body") if (include_content and isinstance(src_issue, dict)) else None
                events.append(
                    CrossReferenceEvent(
                        type="pull_request" if is_pr else "cross_reference",
                        created_at=item.get("created_at"),
                        actor_login=(item.get("actor") or {}).get("login"),
                        html_url=src_issue.get("html_url") if isinstance(src_issue, dict) else item.get("url"),
                        text=(f"{title}\n\n{body}" if include_content and (title or body) else None),
                        raw=item,
                        source_number=src_issue.get("number") if isinstance(src_issue, dict) else None,
                        source_html_url=src_issue.get("html_url") if isinstance(src_issue, dict) else None,
                        source_type="pull_request" if is_pr else (src.get("type") if isinstance(src, dict) else None),
                        source_title=title,
                        is_pull_request=is_pr,
                    )
                )
        except Exception:
            # 2b) Fallback to issue events for commit references
            events_path = f"/repos/{owner}/{repo}/issues/{issue_number}/events"
            for e in self.client.iter_paginated(events_path, per_page=100):
                if e.get("event") == "referenced":
                    events.append(
                        CrossReferenceEvent(
                            type="commit_reference",
                            created_at=e.get("created_at"),
                            actor_login=(e.get("actor") or {}).get("login"),
                            html_url=e.get("commit_url") or e.get("url"),
                            text=None,
                            raw=e,
                            source_number=None,
                            source_html_url=e.get("commit_url"),
                            source_type="commit",
                            source_title=None,
                            is_pull_request=False,
                        )
                    )

        # Sort by timestamp to ensure temporal ordering
        events.sort(key=lambda ev: ev.created_at or "")
        return events
