from pathlib import Path

from core.github_client import GitHubClient
from utils.json_loader import load_json
from utils.logger import get_logger
from utils.markers import CREATED, SKIPPED, UPDATED, WARNING
from utils.types import JSONDict, JSONList

logger = get_logger(__name__)

# GitHub Projects (v2) lives entirely behind the GraphQL API — there is no
# REST equivalent for creating a project board or its custom fields.
#
# Also: "views" (the Board/Table/Roadmap layouts described in views.json)
# have no mutation anywhere in the public schema. They can only be created
# and arranged by hand in the GitHub UI, so views.json stays as
# documentation only — this service never touches it.

_DATA_TYPE_BY_FIELD_TYPE = {
    "single_select": "SINGLE_SELECT",
    "number": "NUMBER",
}


class ProjectService:
    def __init__(self, client: GitHubClient, resources_dir: Path):
        self.client = client
        self.resources_dir = resources_dir
        self.project_created = False
        self.fields_created = 0
        self.fields_updated = 0
        self.fields_skipped = 0

    def sync(self) -> JSONDict:
        desired = self._load_desired_project()
        viewer_id = self._fetch_viewer_id()

        project = self._find_or_create_project(
            viewer_id, desired["name"], desired.get("description")
        )
        self._ensure_linked_to_repository(project["id"])

        field_ids, option_ids = self._sync_fields(project["id"], desired["fields"])

        self._print_summary()
        self._print_view_reminder(desired.get("views"))

        # Context the IssueService needs to add issues to the board and fill
        # in their Epic/Sprint/Story Points values.
        return {
            "project_id": project["id"],
            "fields": field_ids,
            "options": option_ids,
            "defaults": self._resolve_default_options(desired["fields"]),
        }

    def _load_desired_project(self) -> JSONDict:
        return load_json(self.resources_dir / "project.json")

    # --- Project ---------------------------------------------------------

    def _fetch_viewer_id(self) -> str:
        data = self.client.graphql("query { viewer { id } }")
        return data["viewer"]["id"]

    def _find_or_create_project(self, viewer_id: str, title: str, description: str | None) -> JSONDict:
        existing = self._find_project(title)

        if existing:
            print(f"{SKIPPED} Project: {title}")
            return existing

        return self._create_project(viewer_id, title, description)

    def _find_project(self, title: str) -> JSONDict | None:
        data = self.client.graphql(
            """
            query {
              viewer {
                projectsV2(first: 100) {
                  nodes { id title }
                }
              }
            }
            """
        )

        for project in data["viewer"]["projectsV2"]["nodes"]:
            if project["title"] == title:
                return project

        return None

    def _create_project(self, viewer_id: str, title: str, description: str | None) -> JSONDict:
        print(f"{CREATED} Project: {title}")

        data = self.client.graphql(
            """
            mutation($ownerId: ID!, $title: String!) {
              createProjectV2(input: {ownerId: $ownerId, title: $title}) {
                projectV2 { id title }
              }
            }
            """,
            {"ownerId": viewer_id, "title": title},
        )

        project = data["createProjectV2"]["projectV2"]
        self.project_created = True

        if description:
            self._set_project_description(project["id"], description)

        return project

    def _set_project_description(self, project_id: str, description: str) -> None:
        self.client.graphql(
            """
            mutation($projectId: ID!, $description: String!) {
              updateProjectV2(
                input: {projectId: $projectId, shortDescription: $description}
              ) {
                projectV2 { id }
              }
            }
            """,
            {"projectId": project_id, "description": description},
        )

    def _ensure_linked_to_repository(self, project_id: str) -> None:
        repository = self.client.get(self.client.repo_url)
        repository_id = repository["node_id"]

        if self._is_already_linked(project_id, repository_id):
            return

        self.client.graphql(
            """
            mutation($projectId: ID!, $repositoryId: ID!) {
              linkProjectV2ToRepository(
                input: {projectId: $projectId, repositoryId: $repositoryId}
              ) {
                repository { id }
              }
            }
            """,
            {"projectId": project_id, "repositoryId": repository_id},
        )

    def _is_already_linked(self, project_id: str, repository_id: str) -> bool:
        data = self.client.graphql(
            """
            query($id: ID!) {
              node(id: $id) {
                ... on Repository {
                  projectsV2(first: 50) {
                    nodes { id }
                  }
                }
              }
            }
            """,
            {"id": repository_id},
        )

        linked_ids = {node["id"] for node in data["node"]["projectsV2"]["nodes"]}
        return project_id in linked_ids

    # --- Fields ------------------------------------------------------------

    def _sync_fields(
        self, project_id: str, desired_fields: JSONList
    ) -> tuple[dict[str, str], dict[str, dict[str, str]]]:
        existing_fields = self._load_existing_fields(project_id)

        field_ids: dict[str, str] = {}
        option_ids: dict[str, dict[str, str]] = {}

        for field in desired_fields:
            existing = existing_fields.get(field["name"])

            if existing is None:
                existing = self._create_field(project_id, field)
                self.fields_created += 1
            else:
                existing = self._update_field_options(field, existing)

            field_ids[field["name"]] = existing["id"]
            option_ids[field["name"]] = {
                option["name"]: option["id"]
                for option in existing.get("options", [])
            }

        return field_ids, option_ids

    def _load_existing_fields(self, project_id: str) -> dict[str, JSONDict]:
        data = self.client.graphql(
            """
            query($projectId: ID!) {
              node(id: $projectId) {
                ... on ProjectV2 {
                  fields(first: 50) {
                    nodes {
                      ... on ProjectV2FieldCommon {
                        id
                        name
                      }
                      ... on ProjectV2SingleSelectField {
                        options { id name color description }
                      }
                    }
                  }
                }
              }
            }
            """,
            {"projectId": project_id},
        )

        return {
            field["name"]: field
            for field in data["node"]["fields"]["nodes"]
            if field.get("name")
        }

    def _create_field(self, project_id: str, field: JSONDict) -> JSONDict:
        print(f"{CREATED} Field: {field['name']}")

        variables: JSONDict = {
            "projectId": project_id,
            "dataType": _DATA_TYPE_BY_FIELD_TYPE[field["type"]],
            "name": field["name"],
            "options": self._build_options_input(field),
        }

        data = self.client.graphql(
            """
            mutation(
              $projectId: ID!
              $dataType: ProjectV2CustomFieldType!
              $name: String!
              $options: [ProjectV2SingleSelectFieldOptionInput!]
            ) {
              createProjectV2Field(
                input: {
                  projectId: $projectId
                  dataType: $dataType
                  name: $name
                  singleSelectOptions: $options
                }
              ) {
                projectV2Field {
                  ... on ProjectV2FieldCommon { id name }
                  ... on ProjectV2SingleSelectField { id name options { id name } }
                }
              }
            }
            """,
            variables,
        )

        return data["createProjectV2Field"]["projectV2Field"]

    def _build_options_input(self, field: JSONDict) -> JSONList | None:
        if field["type"] != "single_select":
            return None

        return [self._normalize_option(option) for option in field["options"]]

    def _normalize_option(self, option: str | JSONDict) -> JSONDict:
        # Options can be a plain name, or an object with color/description —
        # e.g. {"name": "In Progress", "color": "YELLOW", "description": "..."}
        if isinstance(option, str):
            return {"name": option, "color": "GRAY", "description": ""}

        return {
            "name": option["name"],
            "color": option.get("color", "GRAY"),
            "description": option.get("description", ""),
        }

    def _resolve_default_options(self, desired_fields: JSONList) -> dict[str, str]:
        """Which option each single-select field should fall back to when an
        issue doesn't declare a (valid) value for it — see IssueService.

        An option opts in with `"default": true` in project.json. Only the
        Status field gets an implicit default (its first option) when none is
        marked: a status-less issue still belongs on the board, but silently
        assigning e.g. an Epic to every issue would be wrong.
        """
        defaults: dict[str, str] = {}

        for field in desired_fields:
            if field["type"] != "single_select":
                continue

            marked: list[str] = [
                option["name"]
                for option in field["options"]
                # Plain-string options (e.g. "Backend") can't carry a flag.
                if not isinstance(option, str) and option.get("default")
            ]

            if len(marked) > 1:
                logger.warning(
                    f"Field '{field['name']}' has multiple options marked as "
                    f"default ({marked}) — using the first one: '{marked[0]}'."
                )

            if marked:
                defaults[field["name"]] = marked[0]
            elif field["name"] == "Status" and field["options"]:
                defaults["Status"] = self._normalize_option(field["options"][0])["name"]

        return defaults

    def _normalize_existing_option(self, option: JSONDict) -> JSONDict:
        return {
            "name": option["name"],
            "color": option["color"],
            "description": option.get("description") or "",
        }

    def _update_field_options(self, desired_field: JSONDict, existing_field: JSONDict) -> JSONDict:
        if desired_field["type"] != "single_select":
            print(f"{SKIPPED} Field: {desired_field['name']}")
            self.fields_skipped += 1
            return existing_field

        if not self.project_created:
            # updateProjectV2Field assigns every option a brand-new id on
            # every call — even one whose name/color/description is
            # completely unchanged (verified empirically; see
            # tests/integration/test_live_option_reconciliation.py). That
            # silently blanks the Status value already set on any existing
            # project item, and disables any of GitHub's auto-created
            # workflows keyed to the old option ids. Only safe to touch
            # options on a project this run just created, before it has any
            # items — otherwise, just flag what's out of sync and let a
            # human update it by hand in the project settings.
            self._warn_about_option_drift(desired_field, existing_field)
            print(f"{SKIPPED} Field: {desired_field['name']}")
            self.fields_skipped += 1
            return existing_field

        target = [self._normalize_option(option) for option in desired_field["options"]]
        current = [
            self._normalize_existing_option(option)
            for option in existing_field.get("options", [])
        ]

        if target == current:
            print(f"{SKIPPED} Field: {desired_field['name']}")
            self.fields_skipped += 1
            return existing_field

        print(f"{UPDATED} Field: {desired_field['name']}")
        self.fields_updated += 1

        data = self.client.graphql(
            """
            mutation($fieldId: ID!, $options: [ProjectV2SingleSelectFieldOptionInput!]!) {
              updateProjectV2Field(
                input: {fieldId: $fieldId, singleSelectOptions: $options}
              ) {
                projectV2Field {
                  ... on ProjectV2SingleSelectField {
                    id
                    name
                    options { id name color description }
                  }
                }
              }
            }
            """,
            {"fieldId": existing_field["id"], "options": target},
        )

        self._warn_about_workflow_impact(desired_field["name"])

        return data["updateProjectV2Field"]["projectV2Field"]

    def _warn_about_option_drift(self, desired_field: JSONDict, existing_field: JSONDict) -> None:
        existing_names = {option["name"] for option in existing_field.get("options", [])}
        desired_options = [self._normalize_option(option) for option in desired_field["options"]]
        missing = [option["name"] for option in desired_options if option["name"] not in existing_names]

        if missing:
            logger.warning(
                f"Field '{desired_field['name']}' is missing options {missing} — "
                "add them manually in the project settings (updating options "
                "on an existing project would reset the Status value already "
                "set on every item using this field)."
            )

    def _warn_about_workflow_impact(self, field_name: str) -> None:
        # Verified empirically (see tests/integration/test_live_option_
        # reconciliation.py): replacing a field's options disables every
        # GitHub-managed workflow keyed to the old option ids (e.g. "Item
        # closed" moves an issue to Done), since there's no id-preserving
        # update path in the public API.
        print(
            f"\n{WARNING} '{field_name}' options were just set on a newly "
            "created project — any of GitHub's default workflows tied to "
            "the previous options (e.g. auto-close on Done) were disabled "
            "as a result. Re-enable/reconfigure them manually in Project "
            "Settings > Workflows if needed."
        )

    def _print_summary(self) -> None:
        print('\nProject Summary:')
        print(f"Project created: {self.project_created}")
        print(f"Fields created: {self.fields_created}")
        print(f"Fields updated: {self.fields_updated}")
        print(f"Fields skipped: {self.fields_skipped}")

    def _print_view_reminder(self, desired_views: JSONList | None) -> None:
        # GitHub's GraphQL API has no mutation to create or configure views
        # (Board/Table/Roadmap) — see the module docstring above. The best
        # this tool can do is remind whoever ran it to set them up by hand.
        # ASCII-only marker (see utils/markers.py) — avoids the same Windows
        # console mojibake/UnicodeEncodeError this codebase already worked
        # around elsewhere.
        print(f"\n{WARNING} Views must be created manually in the GitHub UI "
              "— the API doesn't support automating them:")

        if desired_views:
            for view in desired_views:
                print(f"  - {view['name']} ({view['layout']})")
        else:
            print("  - Board (board)")
            print("  - Backlog (table)")
            print("  - Roadmap (roadmap)")
