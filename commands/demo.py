"""The demo command: shows everything the tool does on a throwaway,
private repository under the token owner's account — labels, milestones, a
Projects v2 board and issues, all synced from the example resources — so no
real repository is ever touched.

`demo --cleanup` tears it all down again. Deleting the repo needs the
optional `delete_repo` scope; it's only ever exercised against the
fixed-name demo repo below, and only when its description carries the demo
marker (so a pre-existing repo that happens to share the name is left
alone).
"""
import os
import sys
import tempfile
import time
from pathlib import Path

import httpx

from commands.init import run_sync
from core.config import build_config
from core.github_client import GitHubClient
from utils.markers import CREATED, DELETED, SKIPPED, WARNING
from utils.scaffold import scaffold_resources
from utils.types import JSONDict, JSONList

DEMO_REPO_NAME = "repo-setup-demo"
# Must match the "name" in resources/project.example.json — cleanup finds
# the demo project by this exact title.
DEMO_PROJECT_TITLE = "Example Project"
# Cleanup refuses to delete a repo whose description lacks this marker.
DEMO_MARKER = "Throwaway demo created by github-repo-setup"
DEMO_REPO_DESCRIPTION = f"{DEMO_MARKER} — safe to delete (or run: demo --cleanup)."


def run_demo(cleanup: bool = False) -> None:
    client, login = _connect()

    if cleanup:
        _cleanup(client, login)
        return

    print(f"\nSetting up demo repository {login}/{DEMO_REPO_NAME}...")
    _ensure_demo_repo(client, login)

    # The sync services load real filenames (labels.json, ...) — stage the
    # *.example.json starting kit under those names in a throwaway folder.
    resources_dir = Path(tempfile.mkdtemp(prefix="repo-setup-demo-"))
    scaffold_resources(resources_dir)

    print()

    project, project_service = run_sync(client, resources_dir)

    _print_outro(login, project)

    if project_service is not None:
        project_service.print_manual_steps_disclaimer()


def _connect() -> tuple[GitHubClient, str]:
    # Unlike init, the demo needs nothing from .env but the token: the owner
    # is whoever the token belongs to, and the repo name is fixed.
    from utils.config_prompt import abort_missing_token

    token = os.getenv("GITHUB_TOKEN") or ""

    if not token:
        abort_missing_token()

    config = build_config(
        token=token,
        owner="",  # unknown until we ask the API who the token belongs to
        repo=DEMO_REPO_NAME,
        project_name=DEMO_PROJECT_TITLE,
        resources_path=Path("."),
    )
    client = GitHubClient(config)
    user = client.get("/user")

    if user is None:
        raise RuntimeError("Failed to fetch user information from GitHub API.")

    login = user["login"]
    print(f"Connected as {login}")

    # repo_url is derived from config.owner in __init__ — rebuild the client
    # now that we know who the token belongs to.
    config.owner = login

    return GitHubClient(config), login


def _ensure_demo_repo(client: GitHubClient, login: str) -> None:
    try:
        client.get(f"/repos/{login}/{DEMO_REPO_NAME}")
        print(f"{SKIPPED} Repository: {login}/{DEMO_REPO_NAME}")
        return
    except httpx.HTTPStatusError as error:
        if error.response.status_code != 404:
            raise

    client.post(
        "/user/repos",
        {
            "name": DEMO_REPO_NAME,
            "description": DEMO_REPO_DESCRIPTION,
            "private": True,
            "auto_init": True,
        },
    )
    print(f"{CREATED} Repository: {login}/{DEMO_REPO_NAME} (private)")

    _wait_for_repo_initialization(client, login)


def _wait_for_repo_initialization(client: GitHubClient, login: str) -> None:
    # A brand-new repo is finished asynchronously: for a moment after the
    # POST returns, its default labels (bug, documentation, ...) aren't
    # listed yet — but creating one of them still fails with 422
    # already_exists, which would crash the label sync (observed live).
    # Wait until the defaults become visible; give up after a few seconds,
    # since an account can be configured to start repos with no labels.
    for _ in range(10):
        if client.get(f"/repos/{login}/{DEMO_REPO_NAME}/labels"):
            return

        time.sleep(1.0)


def _print_outro(login: str, project: JSONDict | None) -> None:
    repo_url = f"https://github.com/{login}/{DEMO_REPO_NAME}"

    print("\nDemo completed. See the result:")
    print(f"  Repository: {repo_url}")
    print(f"  Labels:     {repo_url}/labels")
    print(f"  Milestones: {repo_url}/milestones")
    print(f"  Issues:     {repo_url}/issues")

    if project and project.get("url"):
        print(f"  Project:    {project['url']}")

    print("\nEverything above lives only in this private demo repo and project")
    print("— none of your real repositories were touched.")
    print("\nWhen you're done exploring, tear it all down with:")
    print("  uv run python -m bootstrap demo --cleanup")
    print("(deleting the repo needs the optional 'delete_repo' scope, used")
    print(f"ONLY against {login}/{DEMO_REPO_NAME}; without it, delete manually")
    print(f"at {repo_url}/settings)")
    
    if project and project.get("url"):
        print(f"Delete the \"{project['title']}\" project manually")
        print(f"at: {project['url']}/settings")

# --- Cleanup -------------------------------------------------------------


def _cleanup(client: GitHubClient, login: str) -> None:
    print("\nThis will delete, if they exist:")
    print(f"  - repository {login}/{DEMO_REPO_NAME}")
    print(f'  - project "{DEMO_PROJECT_TITLE}" owned by {login}')

    if not _confirm():
        print("Cancelled.")
        return

    print()

    _delete_demo_project(client, login)
    _delete_demo_repo(client, login)

    print("\nCleanup completed.")


def _confirm() -> bool:
    if not sys.stdin.isatty():
        # No one to confirm with (e.g. CI) — refuse to delete anything.
        print("Cannot confirm the deletion in a non-interactive session. Aborting.")
        return False

    answer = input("Proceed? [y/N] ").strip().lower()

    return answer in ("y", "yes", "s", "sim")


def _delete_demo_project(client: GitHubClient, login: str) -> None:
    demo_projects = [
        project
        for project in _find_candidate_projects(client, login)
        if project["title"] == DEMO_PROJECT_TITLE
    ]

    if not demo_projects:
        print(f'{SKIPPED} Project "{DEMO_PROJECT_TITLE}" not found - nothing to delete.')
        return

    for project in demo_projects:
        try:
            client.graphql(
                """
                mutation($projectId: ID!) {
                  deleteProjectV2(input: {projectId: $projectId}) {
                    projectV2 { id }
                  }
                }
                """,
                {"projectId": project["id"]},
            )
            print(f'{DELETED} Project: {DEMO_PROJECT_TITLE}')
        except RuntimeError:
            # GraphQL reports a missing/insufficient 'project' scope as a
            # generic error in the response body (see GitHubClient.graphql),
            # not a distinguishable HTTP status — same fallback spirit as
            # the missing delete_repo scope below, just without a clean way
            # to tell that failure apart from any other GraphQL error.
            print(f"{WARNING} Couldn't delete the project - the token may be")
            print("missing the 'project' scope, or GitHub rejected the request.")
            print(f"Delete it manually at: {project['url']}/settings")


def _find_candidate_projects(client: GitHubClient, login: str) -> JSONList:
    """Projects considered for deletion: the ones linked to the demo repo —
    the demo always links its project, so a same-titled project the user
    owns elsewhere is never touched. Only when the repo is already gone
    (e.g. deleted by hand after a partial cleanup) does this fall back to
    the viewer's projects by title."""
    try:
        repository = client.get(f"/repos/{login}/{DEMO_REPO_NAME}")
    except httpx.HTTPStatusError as error:
        if error.response.status_code != 404:
            raise

        data = client.graphql(
            """
            query {
              viewer {
                projectsV2(first: 100) {
                  nodes { id title url }
                }
              }
            }
            """
        )

        return data["viewer"]["projectsV2"]["nodes"]

    data = client.graphql(
        """
        query($id: ID!) {
          node(id: $id) {
            ... on Repository {
              projectsV2(first: 50) {
                nodes { id title url }
              }
            }
          }
        }
        """,
        {"id": repository["node_id"]},
    )

    return data["node"]["projectsV2"]["nodes"]


def _delete_demo_repo(client: GitHubClient, login: str) -> None:
    endpoint = f"/repos/{login}/{DEMO_REPO_NAME}"

    try:
        repo = client.get(endpoint)
    except httpx.HTTPStatusError as error:
        if error.response.status_code == 404:
            print(f"{SKIPPED} Repository {login}/{DEMO_REPO_NAME} not found - nothing to delete.")
            return

        raise

    if DEMO_MARKER not in (repo.get("description") or ""):
        # A repo with the demo's name but not the demo's description was NOT
        # created by this command — never delete something the user made.
        print(
            f"{WARNING} {login}/{DEMO_REPO_NAME} exists but wasn't created by "
            "this demo (its description lacks the demo marker) - leaving it alone."
        )
        return

    try:
        client.delete(endpoint)
    except httpx.HTTPStatusError as error:
        if error.response.status_code == 403:
            print(f"{WARNING} The token can't delete repositories - it's missing the")
            print("'delete_repo' scope. That scope is optional and would be used ONLY")
            print(f"against this fixed-name demo repo. Either add it to the token and")
            print("run 'demo --cleanup' again, or delete the repo manually at:")
            print(f"  https://github.com/{login}/{DEMO_REPO_NAME}/settings")
            return

        raise

    print(f"{DELETED} Repository: {login}/{DEMO_REPO_NAME}")
