import sys

import httpx

from core.config import load_config
from core.github_client import GitHubClient
from services.issue_service import IssueService
from services.label_service import LabelService
from services.milestone_service import MilestoneService
from services.project_service import ProjectService


def initialize() -> None:
    print("Loading configuration...")

    config = load_config()
    client = GitHubClient(config)
    user = client.get("/user")

    if user is None:
        raise RuntimeError("Failed to fetch user information from GitHub API.")

    print(f"Connected as {user.get('login', 'unknown')}")

    _ensure_repo_accessible(client)

    print()

    resources_dir = config.resources_path

    print("Synchronizing labels...")
    LabelService(client, resources_dir).sync()

    print()

    print("Synchronizing milestones...")
    # {title: number} — issues need the milestone's number, not its title.
    milestones = MilestoneService(client, resources_dir).sync()

    print()

    if (resources_dir / "project.json").exists():
        print("Synchronizing project board...")
        # {project_id, fields, options} — issues need this to be added to the
        # board and have their Epic/Sprint/Story Points fields filled in.
        project = ProjectService(client, resources_dir).sync()
    else:
        print("No project.json found - skipping project board sync.")
        project = None

    print()

    print("Synchronizing issues...")
    IssueService(client, milestones, project, resources_dir).sync()

    print()

    print("Bootstrap completed.")


def _ensure_repo_accessible(client: GitHubClient) -> None:
    """Fail fast with a clear message if the configured repo doesn't exist or
    the token can't see it, instead of letting the first sync step crash with
    a raw traceback several calls deep."""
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