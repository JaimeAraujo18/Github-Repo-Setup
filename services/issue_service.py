from pathlib import Path
from typing import Any

from core.github_client import GitHubClient
from utils.json_loader import load_json, save_json
from utils.logger import get_logger
from utils.markers import CREATED, SKIPPED, WARNING
from utils.types import JSONDict, JSONList

logger = get_logger(__name__)

# {project_id, fields, options}, as returned by ProjectService.sync().
ProjectContext = dict[str, Any]


class IssueService:
    """Creates the backlog issues and places each one on the project board
    with its Epic/Sprint/Story Points fields filled in.

    Unlike labels and milestones, issues are never deleted here: closing or
    removing a real GitHub issue is a product decision, not something a
    reconcile script should do automatically.
    """

    def __init__(
        self,
        client: GitHubClient,
        milestones: dict[str, int],
        project: ProjectContext | None,
        resources_dir: Path,
    ):
        self.client = client
        # {title: number}, from MilestoneService.sync()
        self.milestones = milestones
        # {project_id, fields, options} from ProjectService.sync(), or None
        # when there's no project.json — issues are still created, just never
        # added to a board.
        self.project = project
        self.resources_dir = resources_dir
        self.created = 0
        self.skipped = 0
        self.orphans = 0

    def sync(self) -> None:
        desired_issues = self._load_desired_issues()
        existing_issues = self._load_existing_issues()

        for issue in desired_issues:
            self._sync_issue(issue, existing_issues)

        self._list_orphan_issues(desired_issues, existing_issues)

        self._print_summary()

    def _load_desired_issues(self) -> JSONList:
        issues_dir = self.resources_dir / "issues"
        issues: JSONList = []

        # Every *.json file under <resources>/issues/ contributes issues —
        # this lets the backlog be split by epic instead of one giant file.
        # *.example.json is the tool's own starting kit, not real data — skip it.
        for path in sorted(issues_dir.glob("*.json")):
            if path.name.endswith(".example.json"):
                continue

            issues.extend(load_json(path))

        return issues

    def _load_existing_issues(self) -> dict[str, JSONDict]:
        # state=all so an issue that was already closed isn't recreated.
        issues = self.client.paginate(f"{self.client.repo_url}/issues?state=all")

        return {
            issue["title"]: issue
            for issue in issues
            if "pull_request" not in issue  # the issues endpoint also lists PRs
        }

    def _sync_issue(self, desired: JSONDict, existing_issues: dict[str, JSONDict]) -> None:
        existing = existing_issues.get(desired["title"])

        if existing is None:
            issue = self._create_issue(desired)
            self.created += 1
        else:
            print(f"{SKIPPED} {desired['title']}")
            self.skipped += 1
            issue = existing

        self._add_to_project(issue, desired)

    def _list_orphan_issues(self, desired_issues: JSONList, existing_issues: dict[str, JSONDict]) -> None:
        """Report issues that exist on GitHub but aren't in any desired *.json
        file. Informational only — per the class docstring, closing/removing
        a real issue is a human call, not something this sync makes."""
        desired_titles = {issue["title"] for issue in desired_issues}
        orphans = [
            issue for title, issue in existing_issues.items()
            if title not in desired_titles
        ]

        if not orphans:
            return

        self.orphans = len(orphans)

        print(f"\n{WARNING} Issues in the repo but not in any JSON file:")

        for issue in sorted(orphans, key=lambda issue: issue["number"]):
            print(f"  {WARNING} #{issue['number']} [{issue['state']}] {issue['title']}")

    def _create_issue(self, desired: JSONDict) -> JSONDict:
        print(f"{CREATED} {desired['title']}")

        body: JSONDict = {
            "title": desired["title"],
            "body": desired.get("body", ""),
            "labels": desired.get("labels", []),
        }

        milestone_title = desired.get("milestone")

        if milestone_title:
            milestone_number = self.milestones.get(milestone_title)

            if milestone_number is None:
                logger.warning(
                    f"Milestone '{milestone_title}' not found for issue "
                    f"'{desired['title']}' — creating without a milestone."
                )
            else:
                body["milestone"] = milestone_number

        return self.client.post(f"{self.client.repo_url}/issues", body)

    # --- Project board ------------------------------------------------

    def _add_to_project(self, issue: JSONDict, desired: JSONDict) -> None:
        # No project.json means there's no board to add issues to — the
        # issue itself is still created/updated above, just never placed
        # on a board or given Status/Epic/Sprint/Story Points.
        if self.project is None:
            return

        project = self.project

        # addProjectV2ItemById is idempotent — adding the same issue twice
        # returns the existing item instead of duplicating it, so this is
        # safe to run again even for issues that were skipped above.
        item_id = self._add_item(project, issue["node_id"])

        status = self._resolve_status(project, desired)

        self._set_option_field(project, item_id, "Status", status)
        self._set_option_field(project, item_id, "Epic", desired.get("epic"))
        self._set_option_field(project, item_id, "Sprint", desired.get("sprint"))
        self._set_number_field(project, item_id, "Story Points", desired.get("story_points"))

    def _resolve_status(self, project: ProjectContext, desired: JSONDict) -> str | None:
        """The Status option an issue should land on: the one it declares, or
        the project's default (see ProjectService._resolve_default_options)
        when it declares none — so no issue sits on the board without a
        column. A declared status that doesn't exist on the project also
        falls back to the default, with a warning: a typo'd name would
        otherwise silently leave the issue status-less."""
        declared = desired.get("status")
        default = project.get("defaults", {}).get("Status")

        if declared is None:
            return default

        if declared in project["options"].get("Status", {}):
            return declared

        if default is None:
            # No default to fall back to — _set_option_field will warn that
            # the declared option doesn't exist and skip, as before.
            return declared

        logger.warning(
            f"Status '{declared}' on issue '{desired['title']}' doesn't exist "
            f"on the project — falling back to the default '{default}'. Check "
            "the issue's \"status\" against the Status options in project.json."
        )

        return default

    def _add_item(self, project: ProjectContext, content_id: str) -> str:
        data = self.client.graphql(
            """
            mutation($projectId: ID!, $contentId: ID!) {
              addProjectV2ItemById(
                input: {projectId: $projectId, contentId: $contentId}
              ) {
                item { id }
              }
            }
            """,
            {"projectId": project["project_id"], "contentId": content_id},
        )

        return data["addProjectV2ItemById"]["item"]["id"]

    def _set_option_field(
        self, project: ProjectContext, item_id: str, field_name: str, option_name: str | None
    ) -> None:
        if option_name is None:
            return

        field_id = project["fields"].get(field_name)
        option_id = project["options"].get(field_name, {}).get(option_name)

        if field_id is None or option_id is None:
            logger.warning(
                f"Skipping '{field_name}' = '{option_name}' — field or option "
                "not found on the project."
            )
            return

        self._set_field_value(project, item_id, field_id, {"singleSelectOptionId": option_id})

    def _set_number_field(
        self, project: ProjectContext, item_id: str, field_name: str, value: float | None
    ) -> None:
        if value is None:
            return

        field_id = project["fields"].get(field_name)

        if field_id is None:
            logger.warning(f"Skipping '{field_name}' — field not found on the project.")
            return

        self._set_field_value(project, item_id, field_id, {"number": value})

    def _set_field_value(
        self, project: ProjectContext, item_id: str, field_id: str, value: JSONDict
    ) -> None:
        self.client.graphql(
            """
            mutation(
              $projectId: ID!
              $itemId: ID!
              $fieldId: ID!
              $value: ProjectV2FieldValue!
            ) {
              updateProjectV2ItemFieldValue(
                input: {
                  projectId: $projectId
                  itemId: $itemId
                  fieldId: $fieldId
                  value: $value
                }
              ) {
                projectV2Item { id }
              }
            }
            """,
            {
                "projectId": project["project_id"],
                "itemId": item_id,
                "fieldId": field_id,
                "value": value,
            },
        )

    def _print_summary(self) -> None:
        print('\nIssues Summary:')
        print(f"Created: {self.created}")
        print(f"Skipped: {self.skipped}")
        print(f"Orphans (in repo, not in JSON): {self.orphans}")

    # --- Export ------------------------------------------------------------

    def export(
        self, milestones_by_number: dict[int, str], item_values: dict[str, JSONDict]
    ) -> None:
        """Writes issues/exported.json from every issue currently in the repo.
        `milestones_by_number` comes from MilestoneService.export() (issues.json
        stores a milestone's title, not its number); `item_values` comes from
        ProjectService.export() (status/epic/sprint/story_points, keyed by
        issue node_id) and is merged in for issues that are on the board."""
        issues = self.client.paginate(f"{self.client.repo_url}/issues?state=all")
        issues = [issue for issue in issues if "pull_request" not in issue]

        exported = [
            self._to_json(issue, milestones_by_number, item_values)
            for issue in sorted(issues, key=lambda issue: issue["number"])
        ]

        path = self.resources_dir / "issues" / "exported.json"
        save_json(path, exported)

        print(f"Exported {len(exported)} issues -> {path}")

    def _to_json(
        self,
        issue: JSONDict,
        milestones_by_number: dict[int, str],
        item_values: dict[str, JSONDict],
    ) -> JSONDict:
        entry: JSONDict = {
            "title": issue["title"],
            "body": issue.get("body") or "",
        }

        labels = [label["name"] for label in issue.get("labels", [])]

        if labels:
            entry["labels"] = labels

        milestone = issue.get("milestone")

        if milestone:
            entry["milestone"] = milestones_by_number.get(milestone["number"], milestone["title"])

        entry.update(item_values.get(issue["node_id"], {}))

        return entry
