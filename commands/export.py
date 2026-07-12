import sys
from pathlib import Path

from core.config import load_config
from core.github_client import GitHubClient
from services.issue_service import IssueService
from services.label_service import LabelService
from services.milestone_service import MilestoneService
from services.project_service import ProjectService
from utils.repo_access import ensure_repo_accessible

_RESOURCE_FILENAMES = ["labels.json", "milestones.json", "project.json"]


def run_export(output: Path | None, in_place: bool, assume_yes: bool) -> None:
    print("Loading configuration...")

    config = load_config()
    client = GitHubClient(config)
    user = client.get("/user")

    if user is None:
        raise RuntimeError("Failed to fetch user information from GitHub API.")

    print(f"Connected as {user.get('login', 'unknown')}")

    ensure_repo_accessible(client)

    target_dir = _resolve_target_dir(config.resources_path, output, in_place)

    print()

    if not _confirm_overwrite(target_dir, assume_yes):
        print("Cancelled.")
        return

    target_dir.mkdir(parents=True, exist_ok=True)
    (target_dir / "issues").mkdir(exist_ok=True)

    print()

    print("Exporting labels...")
    LabelService(client, target_dir).export()

    print()

    print("Exporting milestones...")
    milestones_by_number = MilestoneService(client, target_dir).export()

    print()

    print("Exporting project board...")
    _project_data, item_values = ProjectService(client, target_dir).export()

    print()

    print("Exporting issues...")
    # milestones/project are sync-only constructor fields — export() takes
    # what it needs (milestones_by_number, item_values) as explicit args.
    IssueService(client, {}, None, target_dir).export(milestones_by_number, item_values)

    print()

    print(f"Export completed -> {target_dir}")


def _resolve_target_dir(resources_path: Path, output: Path | None, in_place: bool) -> Path:
    if output is not None:
        return output

    if in_place:
        return resources_path

    return resources_path.parent / f"{resources_path.name}-export"


def _confirm_overwrite(target_dir: Path, assume_yes: bool) -> bool:
    existing = _existing_resource_files(target_dir)

    if not existing:
        return True

    print(f"This will overwrite existing files in {target_dir}:")

    for name in existing:
        print(f"  - {name}")

    if assume_yes:
        return True

    if not sys.stdin.isatty():
        print("Cannot confirm the overwrite in a non-interactive session. Aborting.")
        print("Pass --yes to skip this confirmation.")
        return False

    try:
        answer = input("Proceed? [y/N] ").strip().lower()
    except EOFError:
        # stdin can report as a tty and still be closed (e.g. some CI shells
        # and process wrappers) — treat it the same as answering "no".
        print("\nNo input available to confirm the overwrite. Aborting.")
        print("Pass --yes to skip this confirmation.")
        return False

    return answer in ("y", "yes", "s", "sim")


def _existing_resource_files(target_dir: Path) -> list[str]:
    if not target_dir.exists():
        return []

    existing = [name for name in _RESOURCE_FILENAMES if (target_dir / name).exists()]

    issues_dir = target_dir / "issues"

    if issues_dir.exists() and any(issues_dir.glob("*.json")):
        existing.append("issues/*.json")

    return existing
