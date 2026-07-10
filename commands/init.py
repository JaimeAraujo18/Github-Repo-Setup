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

    print()

    resources_dir = config.resources_path

    print("Synchronizing labels...")
    LabelService(client, resources_dir).sync()

    print()

    print("Synchronizing milestones...")
    # {title: number} — issues need the milestone's number, not its title.
    milestones = MilestoneService(client, resources_dir).sync()

    print()

    print("Synchronizing project board...")
    # {project_id, fields, options} — issues need this to be added to the
    # board and have their Epic/Sprint/Story Points fields filled in.
    project = ProjectService(client, resources_dir).sync()

    print()

    print("Synchronizing issues...")
    IssueService(client, milestones, project, resources_dir).sync()

    print()

    print("Bootstrap completed.")