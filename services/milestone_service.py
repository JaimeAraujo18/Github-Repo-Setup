from pathlib import Path

from core.github_client import GitHubClient
from utils.json_loader import load_json, save_json
from utils.markers import CREATED, DELETED, SKIPPED, UPDATED
from utils.types import JSONDict, JSONList


class MilestoneService:
    def __init__(self, client: GitHubClient, resources_dir: Path):
        self.client = client
        self.resources_dir = resources_dir
        self.created = 0
        self.updated = 0
        self.skipped = 0
        self.deleted = 0

    def sync(self) -> dict[str, int]:
        desired_milestones = self._load_desired_milestones()
        existing_milestones = self._load_existing_milestones()

        for milestone in desired_milestones:
            self._sync_milestone(milestone, existing_milestones)

        self._delete_orphan_milestones(desired_milestones, existing_milestones)

        self._print_summary()

        # Re-fetch so callers (e.g. IssueService) get every milestone's
        # number, including the ones just created/updated above.
        return self._title_to_number(self._load_existing_milestones())

    def _load_desired_milestones(self) -> JSONList:
        return load_json(self.resources_dir / 'milestones.json')

    def _load_existing_milestones(self) -> dict[str, JSONDict]:
        # state=all — a milestone closed manually still exists and must be
        # matched by title, or it would be recreated as a duplicate (GitHub
        # allows more than one milestone with the same title).
        milestones: JSONList = self.client.get(f"{self.client.repo_url}/milestones?state=all")

        return {
            milestone['title']: milestone
            for milestone in milestones
        }

    def _title_to_number(self, milestones_by_title: dict[str, JSONDict]) -> dict[str, int]:
        return {
            title: milestone['number']
            for title, milestone in milestones_by_title.items()
        }

    def _sync_milestone(self, desired_milestone: JSONDict, existing_milestones: dict[str, JSONDict]) -> None:
        existing = existing_milestones.get(desired_milestone['title'])

        if existing is None:
            self._create_milestone(desired_milestone)
            return

        if self._milestones_are_equal(desired_milestone, existing):
            print(f"{SKIPPED} {desired_milestone['title']}")
            self.skipped += 1
            return

        self._update_milestone(desired_milestone, existing)

    def _create_milestone(self, milestone: JSONDict) -> None:
        print(f"{CREATED} {milestone['title']}")

        self.client.post(f"{self.client.repo_url}/milestones", milestone)

        self.created += 1

    def _update_milestone(self, milestone: JSONDict, existing: JSONDict) -> None:
        print(f"{UPDATED} {milestone['title']}")

        # The milestones API is keyed by number, not title — title is just a
        # field on the resource, so it can't be used as the URL identifier.
        self.client.patch(
            f"{self.client.repo_url}/milestones/{existing['number']}",
            milestone
        )

        self.updated += 1

    def _milestones_are_equal(self, desired: JSONDict, existing: JSONDict) -> bool:
        return desired['description'] == existing['description']

    def _delete_orphan_milestones(self, desired_milestones: JSONList, existing_milestones: dict[str, JSONDict]) -> None:
        desired_titles = {
            milestone['title']
            for milestone in desired_milestones
        }

        for milestone_title, existing in existing_milestones.items():
            # Only reconcile open milestones — now that _load_existing_milestones
            # fetches state=all (to avoid duplicate-creating a closed one), a
            # closed milestone left out of the JSON must NOT be auto-deleted;
            # closing/removing it was a deliberate action outside this tool.
            if existing['state'] == 'open' and milestone_title not in desired_titles:
                self._delete_milestone(existing)

    def _delete_milestone(self, existing: JSONDict) -> None:
        print(f"{DELETED} {existing['title']}")

        self.client.delete(f"{self.client.repo_url}/milestones/{existing['number']}")

        self.deleted += 1

    def _print_summary(self) -> None:
        print('\nMilestones Summary:')
        print(f"Created: {self.created}")
        print(f"Updated: {self.updated}")
        print(f"Skipped: {self.skipped}")
        print(f"Deleted: {self.deleted}")

    # --- Export ------------------------------------------------------------

    def export(self) -> dict[int, str]:
        milestones = self.client.paginate(f"{self.client.repo_url}/milestones?state=all")
        exported = [self._to_json(milestone) for milestone in milestones]

        path = self.resources_dir / "milestones.json"
        save_json(path, exported)

        print(f"Exported {len(exported)} milestones -> {path}")

        # {number: title} — IssueService.export() needs this to turn an
        # issue's milestone number back into the title milestones.json uses.
        return {milestone["number"]: milestone["title"] for milestone in milestones}

    def _to_json(self, milestone: JSONDict) -> JSONDict:
        return {
            "title": milestone["title"],
            "description": milestone.get("description") or "",
        }