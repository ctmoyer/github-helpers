# github-helpers

Pythonic helper SDK for the GitHub API: permissions, pagination, and friendly models.

## Installation

```bash
pip install github-helpers
```

Or directly from the repository (example):

```bash
pip install git+https://github.com/yourusername/github-helpers.git
```

## Quick Start

```python
from github_helpers.client import GitHubClient

client = GitHubClient(token="ghp_yourtoken")
for repo in client.iter_paginated("/user/repos"):
    print(repo["full_name"])
```

## Goals
- Thin wrapper over requests / httpx (future optional)
- Strong typing and dataclass style models
- Iterator helpers for pagination
- Permission and role convenience utilities

## Development

```bash
pip install -e .
```

## License

MIT

## GitHub App Authentication

Set the following in a `.env` file:

```
GITHUB_APP_ID=123456
GITHUB_APP_PRIVATE_KEY_PATH=./private-key.pem
GITHUB_APP_INSTALLATION_ID=987654    # optional default
```

Example:
```python
from github_helpers.app_auth import GitHubAppAuthenticator

auth = GitHubAppAuthenticator()
client = auth.get_authenticated_client()  # uses default installation id if set
for repo in client.iter_paginated("/installation/repositories"):
    print(repo["full_name"])
```

### Auto-resolving Installation ID
If you do not supply an installation id, set these in `.env` so the library can discover it via the repository:
```
GITHUB_REPO_OWNER=your-org
GITHUB_REPO_NAME=your-repo
```
The authenticator will call `/repos/{owner}/{repo}/installation` using the App JWT to find the installation id.
