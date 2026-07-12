from pathlib import Path

from core.github_client import GitHubClient
from utils.json_loader import load_json, save_json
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
_FIELD_TYPE_BY_DATA_TYPE = {value: key for key, value in _DATA_TYPE_BY_FIELD_TYPE.items()}

# The only per-issue project fields IssueService reads/writes (see its
# `_add_to_project`) — export mirrors that same fixed set, translating field
# ids back to these JSON keys instead of exporting every field on the board.
_EXPORT_KEY_BY_FIELD_NAME = {
    "Status": "status",
    "Epic": "epic",
    "Sprint": "sprint",
    "Story Points": "story_points",
}

# Fallback Status field used when project.json declares none — a board whose
# Status field was never synced has whatever GitHub's defaults happen to be,
# and issues declaring one of these statuses would fall off their column.
# Mirrors resources/project.example.json; hardcoded (instead of read at
# runtime) so behavior doesn't depend on an editable example file.
DEFAULT_STATUS_FIELD: JSONDict = {
    "name": "Status",
    "type": "single_select",
    "options": [
        {"name": "📥 Product Backlog", "color": "GRAY", "description": "Features waiting to be prioritized.", "default": True},
        {"name": "🎯 Sprint Backlog", "color": "BLUE", "description": "Planned work for the current sprint."},
        {"name": "🚧 In Progress", "color": "YELLOW", "description": "Currently being worked on."},
        {"name": "🧪 Testing", "color": "ORANGE", "description": "Ready for validation and functional testing."},
        {"name": "✅ Done", "color": "GREEN", "description": "Completed, tested and merged into main."},
    ],
}


class ProjectService:
    def __init__(self, client: GitHubClient, resources_dir: Path):
        self.client = client
        self.resources_dir = resources_dir
        self.project_created = False
        self.fields_created = 0
        self.fields_updated = 0
        self.fields_skipped = 0
        self.desired_views: JSONList | None = None
        self.project_url: str | None = None
        # Single-select fields whose options this run replaced — each one
        # disabled the GitHub-managed workflows keyed to the old option ids
        # (see _update_field_options), which the final disclaimer calls out.
        self.replaced_option_fields: list[str] = []

    def sync(self) -> JSONDict:
        desired = self._load_desired_project()
        desired_fields = self._ensure_status_field(desired.get("fields", []))
        viewer_id = self._fetch_viewer_id()

        project = self._find_or_create_project(
            viewer_id, desired["name"], desired.get("description")
        )
        self.project_url = project.get("url")
        self._ensure_linked_to_repository(project["id"])

        field_ids, option_ids = self._sync_fields(project["id"], desired_fields)

        self.desired_views = desired.get("views")
        self._print_summary()

        # Context the IssueService needs to add issues to the board and fill
        # in their Epic/Sprint/Story Points values.
        return {
            "project_id": project["id"],
            "url": project.get("url"),
            "fields": field_ids,
            "options": option_ids,
            "defaults": self._resolve_default_options(desired_fields),
        }

    def _ensure_status_field(self, fields: JSONList) -> JSONList:
        """A board without a Status single-select has no usable columns, and
        every issue would land on it status-less. When project.json doesn't
        declare one, prepend the example defaults instead of syncing a board
        that comes out broken."""
        if any(field.get("name") == "Status" for field in fields):
            return fields

        option_names = " / ".join(
            option["name"] for option in DEFAULT_STATUS_FIELD["options"]
        )
        print(
            f"{WARNING} project.json declares no Status field — using the "
            f"example defaults ({option_names})."
        )

        return [DEFAULT_STATUS_FIELD, *fields]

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
                  nodes { id title url }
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
                projectV2 { id title url }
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

        # Replacing the options just disabled any GitHub-managed workflow
        # keyed to the old option ids — flagged in the final disclaimer.
        self.replaced_option_fields.append(desired_field["name"])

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

    def _print_summary(self) -> None:
        print('\nProject Summary:')
        print(f"Project created: {self.project_created}")
        print(f"Fields created: {self.fields_created}")
        print(f"Fields updated: {self.fields_updated}")
        print(f"Fields skipped: {self.fields_skipped}")

        if self.project_url:
            print(f"Project URL: {self.project_url}")
            print(f"Delete manually at: {self.project_url}/settings")

    # --- Export ------------------------------------------------------------

    def export(self) -> tuple[JSONDict | None, dict[str, JSONDict]]:
        """Writes project.json from the board currently linked to the repo
        and returns (project_json, item_values): item_values maps each
        issue's node_id to the {"status", "epic", "sprint", "story_points"}
        values read off its board item, for IssueService.export() to merge
        into the exported issue. Returns (None, {}) when no project is
        linked — there's nothing to export."""
        project = self._find_linked_project()

        if project is None:
            print(f"{SKIPPED} No project board linked to this repository.")
            return None, {}

        fields, field_names_by_id = self._export_fields(project["id"])

        data: JSONDict = {"name": project["title"], "fields": fields}

        if project.get("shortDescription"):
            data["description"] = project["shortDescription"]

        item_values = self._export_item_values(project["id"], field_names_by_id)

        path = self.resources_dir / "project.json"
        save_json(path, data)

        print(f"Exported project '{project['title']}' ({len(fields)} fields) -> {path}")

        return data, item_values

    def _find_linked_project(self) -> JSONDict | None:
        repository = self.client.get(self.client.repo_url)

        data = self.client.graphql(
            """
            query($id: ID!) {
              node(id: $id) {
                ... on Repository {
                  projectsV2(first: 50) {
                    nodes { id title shortDescription }
                  }
                }
              }
            }
            """,
            {"id": repository["node_id"]},
        )

        projects = data["node"]["projectsV2"]["nodes"]

        if not projects:
            return None

        if len(projects) > 1:
            titles = ", ".join(project["title"] for project in projects)
            print(f"{WARNING} Multiple projects linked to this repo ({titles}) - exporting the first one.")

        return projects[0]

    def _export_fields(self, project_id: str) -> tuple[JSONList, dict[str, str]]:
        data = self.client.graphql(
            """
            query($projectId: ID!) {
              node(id: $projectId) {
                ... on ProjectV2 {
                  fields(first: 50) {
                    nodes {
                      ... on ProjectV2FieldCommon { id name dataType }
                      ... on ProjectV2SingleSelectField { options { id name color description } }
                    }
                  }
                }
              }
            }
            """,
            {"projectId": project_id},
        )

        fields: JSONList = []
        field_names_by_id: dict[str, str] = {}

        for field in data["node"]["fields"]["nodes"]:
            field_type = _FIELD_TYPE_BY_DATA_TYPE.get(field.get("dataType"))

            if field_type is None:
                # Built-in fields this tool doesn't manage (Title, Assignees,
                # Labels, Milestone, Repository, ...) - not part of the schema.
                continue

            entry: JSONDict = {"name": field["name"], "type": field_type}
            field_names_by_id[field["id"]] = field["name"]

            if field_type == "single_select":
                entry["options"] = [
                    self._normalize_existing_option(option)
                    for option in field.get("options", [])
                ]

            fields.append(entry)

        return fields, field_names_by_id

    def _export_item_values(
        self, project_id: str, field_names_by_id: dict[str, str]
    ) -> dict[str, JSONDict]:
        values: dict[str, JSONDict] = {}
        cursor: str | None = None

        while True:
            data = self.client.graphql(
                """
                query($projectId: ID!, $after: String) {
                  node(id: $projectId) {
                    ... on ProjectV2 {
                      items(first: 100, after: $after) {
                        pageInfo { hasNextPage endCursor }
                        nodes {
                          content { ... on Issue { id } }
                          fieldValues(first: 20) {
                            nodes {
                              ... on ProjectV2ItemFieldSingleSelectValue {
                                name
                                field { ... on ProjectV2FieldCommon { id } }
                              }
                              ... on ProjectV2ItemFieldNumberValue {
                                number
                                field { ... on ProjectV2FieldCommon { id } }
                              }
                            }
                          }
                        }
                      }
                    }
                  }
                }
                """,
                {"projectId": project_id, "after": cursor},
            )

            items = data["node"]["items"]

            for item in items["nodes"]:
                content = item.get("content")

                if not content:  # a draft item has no linked issue
                    continue

                entry = self._extract_item_values(item, field_names_by_id)

                if entry:
                    values[content["id"]] = entry

            if not items["pageInfo"]["hasNextPage"]:
                break

            cursor = items["pageInfo"]["endCursor"]

        return values

    def _extract_item_values(
        self, item: JSONDict, field_names_by_id: dict[str, str]
    ) -> JSONDict:
        entry: JSONDict = {}

        for field_value in item["fieldValues"]["nodes"]:
            field = field_value.get("field")

            if not field:
                continue

            field_name = field_names_by_id.get(field["id"])
            export_key = _EXPORT_KEY_BY_FIELD_NAME.get(field_name or "")

            if export_key is None:
                continue

            if "name" in field_value:
                entry[export_key] = field_value["name"]
            elif "number" in field_value:
                number = field_value["number"]
                # GraphQL numbers always come back as floats — write 3, not
                # 3.0, to match how the JSONs are written by hand.
                entry[export_key] = int(number) if number == int(number) else number

        return entry

    def print_manual_steps_disclaimer(self) -> None:
        # GitHub's GraphQL API has no mutation to create or configure views
        # (Board/Table/Roadmap) nor project workflows — see the module
        # docstring above and tests/integration/test_live_option_
        # reconciliation.py, where the workflow impact was verified
        # empirically ("Item closed" workflows die with the option ids they
        # were keyed to). The best this tool can do is spell out, loudly,
        # exactly what's left to set up by hand.
        #
        # Called by the caller (run_sync) once the whole pipeline — labels,
        # milestones, project board, issues — has finished, so this is the
        # last thing printed instead of getting buried mid-run.
        line = "=" * 70
        print(f"\n{line}")
        print(f" {WARNING}{WARNING} MANUAL STEPS REQUIRED — the GitHub API cannot do these {WARNING}{WARNING}")
        print(line)
        print(" 1. CREATE THE BOARD VIEW yourself (project page > New view).")
        print("    OR edit the created view to be a board (project page > view settings > board).")
        print("    Only the *view* is manual — its columns are already correct:")
        print("    they are the Status options synced above. Views to create:")

        views = self.desired_views or [{"name": "Board", "layout": "board", "groupBy": "Status"}]

        for view in views:
            group_by = f", group by {view['groupBy']}" if view.get("groupBy") else ""
            print(f"      - {view['name']} ({view['layout']}{group_by})")

        if self.replaced_option_fields:
            fields = ", ".join(f"'{name}'" for name in self.replaced_option_fields)
            print(" 2. ADJUST THE PROJECT WORKFLOWS (project page > ... menu > Workflows).")
            print(f"   Replacing the {fields} options DISABLED the")
            print("    built-in workflows (e.g. set status when an item closes):")
            print("    they were keyed to the old options, which no longer exist.")

        print(" Why: GitHub's GraphQL API has NO mutations for Projects v2 views")
        print(" or workflows — they can only be edited in the web UI.")
        print(line)
