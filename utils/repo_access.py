import sys

import httpx

from core.github_client import GitHubClient


def ensure_repo_accessible(client: GitHubClient) -> None:
    """Fail fast with a clear message if the configured repo doesn't exist or
    the token can't see it, instead of letting the first sync/export step
    crash with a raw traceback several calls deep."""
    try:
        client.get(client.repo_url)
    except httpx.HTTPStatusError as error:
        if error.response.status_code == 404:
            print(f"Repository not found: {client.repo_url}")
            print(
                "Check GITHUB_OWNER/GITHUB_REPO in .env — the repo may not "
                "exist yet, the name/case may be wrong, or the token may not "
                "have access to it (private repos need the `repo` scope)."
            )
            sys.exit(1)

        raise
