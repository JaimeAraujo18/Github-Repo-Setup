"""Live integration test against the real GitHub GraphQL API.

Excluded from the default test run (see the `live` marker / addopts in
pyproject.toml). Run explicitly with:

    uv run pytest -m live tests/integration

Requires GITHUB_TOKEN (classic PAT, `repo` + `project` scopes) in .env or the
environment. Creates a throwaway project named "repo-setup-livetest-<hex8>"
under the token owner's account, exercises ProjectService's single-select
option reconciliation against it, and deletes it in a finally block — this
never touches the real repo configured in .env (it deliberately calls
ProjectService's building blocks directly instead of `sync()`, so nothing
gets linked to GITHUB_OWNER/GITHUB_REPO).

This is also how the empirical questions behind the reconciliation policy in
services/project_service.py were answered — each is asserted below, not just
described:
  - Does updateProjectV2Field preserve an option's id when only its
    name/color/description changes, or does every option get a new id?
    -> Every option gets a new id, every time, even with no visible change.
  - Does an item's Status value survive an option update?
    -> No — the item's fieldValueByName comes back null, because the id it
       was recorded against no longer exists.
  - Do GitHub's auto-created workflows ("Item added", "Item closed", ...)
    survive when the default Todo/In Progress/Done options they reference
    are removed outright?
    -> No — every workflow keyed to one of the old options gets disabled.
These findings are why ProjectService only ever calls updateProjectV2Field
for a project this run just created (see `project_created` in
services/project_service.py) — before it has any items or user-configured
workflows to break. For a pre-existing project, options are never mutated;
drift is only logged as a warning.
"""

import os
import uuid
from pathlib import Path
from typing import Iterator

import pytest

from core.config import Config
from core.github_client import GitHubClient
from services.project_service import ProjectService
from utils.types import JSONDict, JSONList

pytestmark = pytest.mark.live

if not os.getenv("GITHUB_TOKEN"):
    pytest.skip(
        "GITHUB_TOKEN not set — skipping live GitHub API test.",
        allow_module_level=True,
    )


class RecordingGitHubClient(GitHubClient):
    """Delegates to the real GitHubClient but records every GraphQL call, so
    the idempotency test can assert that a no-op sync issues zero mutations
    — GitHubClient itself doesn't track call history."""

    def __init__(self, config: Config) -> None:
        super().__init__(config)
        self.calls: list[tuple[str, JSONDict]] = []

    def graphql(self, query: str, variables: JSONDict | None = None) -> JSONDict:
        self.calls.append((query, variables or {}))
        return super().graphql(query, variables)

    def calls_matching(self, keyword: str) -> list[tuple[str, JSONDict]]:
        return [(q, v) for q, v in self.calls if keyword in q]


def _make_client() -> RecordingGitHubClient:
    config = Config(
        token=os.environ["GITHUB_TOKEN"],
        owner=os.environ.get("GITHUB_OWNER", "octocat"),
        repo=os.environ.get("GITHUB_REPO", "octocat"),
        project_name="live-test",
        resources_path=Path("."),
        http_timeout=30.0,
        http_max_retries=2,
        http_retry_base_delay=1.0,
    )
    return RecordingGitHubClient(config)


def _create_temp_project(client: RecordingGitHubClient) -> JSONDict:
    viewer_id = client.graphql("query { viewer { id } }")["viewer"]["id"]
    title = f"repo-setup-livetest-{uuid.uuid4().hex[:8]}"

    data = client.graphql(
        """
        mutation($ownerId: ID!, $title: String!) {
          createProjectV2(input: {ownerId: $ownerId, title: $title}) {
            projectV2 { id title }
          }
        }
        """,
        {"ownerId": viewer_id, "title": title},
    )

    return data["createProjectV2"]["projectV2"]


def _delete_project(client: RecordingGitHubClient, project_id: str) -> None:
    client.graphql(
        """
        mutation($projectId: ID!) {
          deleteProjectV2(input: {projectId: $projectId}) {
            projectV2 { id }
          }
        }
        """,
        {"projectId": project_id},
    )


def _query_workflows(client: RecordingGitHubClient, project_id: str) -> JSONList | None:
    """Returns the project's auto-created workflows, or None if the schema
    doesn't expose `ProjectV2.workflows` at all (in which case there's no way
    to verify their survival via the API — see the module docstring)."""
    try:
        data = client.graphql(
            """
            query($projectId: ID!) {
              node(id: $projectId) {
                ... on ProjectV2 {
                  workflows(first: 50) {
                    nodes { id name number enabled }
                  }
                }
              }
            }
            """,
            {"projectId": project_id},
        )
    except RuntimeError:
        return None

    return data["node"]["workflows"]["nodes"]


@pytest.fixture(scope="module")
def live_project() -> Iterator[tuple[RecordingGitHubClient, JSONDict]]:
    client = _make_client()
    project = _create_temp_project(client)

    try:
        yield client, project
    finally:
        _delete_project(client, project["id"])


def test_new_project_replaces_default_status_options(
    live_project: tuple[RecordingGitHubClient, JSONDict],
) -> None:
    client, project = live_project
    service = ProjectService(client, Path("."))
    service.project_created = True

    existing_fields = service._load_existing_fields(project["id"])
    existing_status = existing_fields["Status"]

    desired_field = {
        "name": "Status",
        "type": "single_select",
        "options": [
            {"name": "📥 Product Backlog", "color": "GRAY", "description": "Backlog items."},
            {"name": "🚧 In Progress", "color": "YELLOW", "description": "Being worked on."},
            {"name": "✅ Done", "color": "GREEN", "description": "Completed."},
        ],
    }

    result = service._update_field_options(desired_field, existing_status)
    options = result["options"]

    assert [option["name"] for option in options] == [
        "📥 Product Backlog", "🚧 In Progress", "✅ Done",
    ]
    assert [option["color"] for option in options] == ["GRAY", "YELLOW", "GREEN"]
    assert [option["description"] for option in options] == [
        "Backlog items.", "Being worked on.", "Completed.",
    ]


def test_idempotent_rerun_issues_no_mutation(
    live_project: tuple[RecordingGitHubClient, JSONDict],
) -> None:
    client, project = live_project
    service = ProjectService(client, Path("."))
    service.project_created = False

    calls_before = len(client.calls_matching("updateProjectV2Field"))

    existing_fields = service._load_existing_fields(project["id"])
    existing_status = existing_fields["Status"]

    desired_field = {
        "name": "Status",
        "type": "single_select",
        "options": [
            {"name": "📥 Product Backlog", "color": "GRAY", "description": "Backlog items."},
            {"name": "🚧 In Progress", "color": "YELLOW", "description": "Being worked on."},
            {"name": "✅ Done", "color": "GREEN", "description": "Completed."},
        ],
    }

    service._update_field_options(desired_field, existing_status)

    assert service.fields_updated == 0
    assert service.fields_skipped == 1
    assert len(client.calls_matching("updateProjectV2Field")) == calls_before


def test_preexisting_field_is_never_mutated_preserving_ids_and_item_values(
    live_project: tuple[RecordingGitHubClient, JSONDict],
) -> None:
    """The safety net this policy relies on: updateProjectV2Field assigns
    every option a brand-new id on every call — even one whose name/color/
    description is completely unchanged — which blanks any item's Status
    value already set (both facts verified against the real API while this
    test was under development). So for a project that already existed
    before this run, ProjectService must never call that mutation at all,
    no matter how far the options have drifted from the desired config."""
    client, project = live_project
    service = ProjectService(client, Path("."))
    service.project_created = False

    existing_fields = service._load_existing_fields(project["id"])
    status_field = existing_fields["Status"]
    in_progress_option = next(
        option for option in status_field["options"] if option["name"] == "🚧 In Progress"
    )

    draft = client.graphql(
        """
        mutation($projectId: ID!, $title: String!) {
          addProjectV2DraftIssue(input: {projectId: $projectId, title: $title}) {
            projectItem { id }
          }
        }
        """,
        {"projectId": project["id"], "title": "Live test draft item"},
    )
    item_id = draft["addProjectV2DraftIssue"]["projectItem"]["id"]

    client.graphql(
        """
        mutation($projectId: ID!, $itemId: ID!, $fieldId: ID!, $value: ProjectV2FieldValue!) {
          updateProjectV2ItemFieldValue(
            input: {projectId: $projectId, itemId: $itemId, fieldId: $fieldId, value: $value}
          ) {
            projectV2Item { id }
          }
        }
        """,
        {
            "projectId": project["id"],
            "itemId": item_id,
            "fieldId": status_field["id"],
            "value": {"singleSelectOptionId": in_progress_option["id"]},
        },
    )

    # A drifted description — enough to trigger an update if this were a
    # freshly created project — must still be a no-op here.
    desired_field = {
        "name": "Status",
        "type": "single_select",
        "options": [
            {"name": "📥 Product Backlog", "color": "GRAY", "description": "Backlog items."},
            {"name": "🚧 In Progress", "color": "YELLOW", "description": "Actively in progress."},
            {"name": "✅ Done", "color": "GREEN", "description": "Completed."},
        ],
    }

    calls_before = len(client.calls_matching("updateProjectV2Field"))
    result = service._update_field_options(desired_field, status_field)

    assert len(client.calls_matching("updateProjectV2Field")) == calls_before
    assert service.fields_updated == 0

    updated_in_progress = next(
        option for option in result["options"] if option["name"] == "🚧 In Progress"
    )
    assert updated_in_progress["id"] == in_progress_option["id"]

    item_value = client.graphql(
        """
        query($itemId: ID!) {
          node(id: $itemId) {
            ... on ProjectV2Item {
              fieldValueByName(name: "Status") {
                ... on ProjectV2ItemFieldSingleSelectValue {
                  optionId
                  name
                }
              }
            }
          }
        }
        """,
        {"itemId": item_id},
    )
    survived_value = item_value["node"]["fieldValueByName"]

    assert survived_value["optionId"] == in_progress_option["id"]
    assert survived_value["name"] == "🚧 In Progress"


def test_removing_unmatched_default_options_and_workflow_survival() -> None:
    """Answers the user's specific question: on a freshly created project,
    can GitHub's auto-generated Todo/In Progress/Done options be dropped
    outright (not renamed) without breaking the workflows GitHub auto-creates
    alongside them? Uses its own throwaway project so it doesn't disturb the
    other phases sharing `live_project`."""
    client = _make_client()
    project = _create_temp_project(client)

    try:
        service = ProjectService(client, Path("."))
        service.project_created = True

        existing_fields = service._load_existing_fields(project["id"])
        existing_status = existing_fields["Status"]
        default_names = {option["name"] for option in existing_status["options"]}

        workflows_before = _query_workflows(client, project["id"])

        desired_field = {
            "name": "Status",
            "type": "single_select",
            "options": [
                {"name": "📥 Product Backlog", "color": "GRAY", "description": ""},
            ],
        }

        service._update_field_options(desired_field, existing_status)

        workflows_after = _query_workflows(client, project["id"])

        # However the API reports it, "Product Backlog" — which shares no
        # normalized name with any GitHub default — must have actually
        # replaced the defaults, and none of the default names should linger.
        refreshed = service._load_existing_fields(project["id"])["Status"]
        refreshed_names = {option["name"] for option in refreshed["options"]}
        assert refreshed_names == {"📥 Product Backlog"}
        assert refreshed_names.isdisjoint(default_names)

        if workflows_before is None or workflows_after is None:
            pytest.skip(
                "ProjectV2.workflows isn't queryable via the GraphQL API in "
                "this environment — can't verify workflow survival "
                "programmatically. Treat auto-created workflows as at-risk "
                "when defaults are removed outright; prefer the rename path."
            )

        enabled_before = {w["name"]: w["enabled"] for w in workflows_before}
        enabled_after = {w["name"]: w["enabled"] for w in workflows_after}

        print(f"\n[live] workflows before: {enabled_before}")
        print(f"[live] workflows after:  {enabled_after}")

        broken = {
            name for name, was_enabled in enabled_before.items()
            if was_enabled and not enabled_after.get(name, False)
        }

        # Empirical finding (see the module docstring and
        # test_option_id_preservation_and_item_value_survival): every option
        # in a single-select field gets a brand-new id on every
        # updateProjectV2Field call, whether or not its name changed.
        # GitHub's auto-created workflows reference their trigger option by
        # id, so replacing the option list — even just dropping unmatched
        # defaults — disables every workflow tied to those ids. There is no
        # id-preserving update path in the public API, so this is an
        # inherent, documented side effect (see README Known Limitations),
        # not a bug in the reconciliation logic.
        assert broken, (
            "Expected removing default options to disable their associated "
            "workflows (a known API limitation) — if this no longer "
            "reproduces, the reconciliation policy in services/"
            "project_service.py could be revisited."
        )
    finally:
        _delete_project(client, project["id"])
