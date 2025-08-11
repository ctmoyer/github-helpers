from github_helpers.app_auth import GitHubAppAuthenticator
from github_helpers import IssuesAPI  # GitHubClient acquired via authenticator
from dotenv import load_dotenv
import os
load_dotenv()

if __name__ == "__main__":
    # Obtain an authenticated GitHubClient via App installation token (auto-resolved).
    # Required env vars:
    #   GITHUB_APP_ID
    #   GITHUB_APP_PRIVATE_KEY_PATH (path to the PEM file)
    # And either:
    #   GITHUB_APP_INSTALLATION_ID  (direct)  OR
    #   GITHUB_REPO_OWNER + GITHUB_REPO_NAME (to resolve installation)
    auth = GitHubAppAuthenticator()
    client = auth.get_authenticated_client()

    issues_api = IssuesAPI(client)

    # Use repo from environment (falls back to sample repo if unset just for demo)
    owner = auth.repo_owner
    # owner = os.getenv("GITHUB_REPO_OWNER", "octocat")
    repo = os.getenv("GITHUB_REPO_NAME", "Hello-World")

    for issue in issues_api.iter_repo_issues(owner, repo, state="open"):
        print(f"# Issue {issue.number}: {issue.title}")
        print(f"Labels: {', '.join(issue.labels) or '(none)'}")

        # Fetch and print comment histories
        context = issues_api.get_issue_context(issue.number, owner, repo, include_content=True)
        print("Comments and Events:")
        for event in context:
            if event.type == "comment":
                print(f"  - Comment by {event.actor_login} at {event.created_at}: {event.text}")
            elif event.type == "mention":
                print(f"  - Mention of #{event.referenced_number} by {event.actor_login} at {event.created_at}")
            elif event.type == "cross_reference":
                print(f"  - Cross-reference from {event.source_html_url} at {event.created_at}")
            elif event.type == "pull_request":
                print(f"  - Pull request reference: {event.source_html_url} at {event.created_at}")
        print("\n")

