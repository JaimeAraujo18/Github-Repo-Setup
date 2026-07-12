from pathlib import Path

from core.github_client import GitHubClient
from utils.json_loader import load_json, save_json
from utils.markers import CREATED, DELETED, SKIPPED, UPDATED
from utils.types import JSONDict, JSONList


class LabelService:
    def __init__(self, client: GitHubClient, resources_dir: Path):
        self.client = client
        self.resources_dir = resources_dir
        self.created = 0
        self.updated = 0
        self.skipped = 0
        self.deleted = 0

    def sync(self) -> None:
        desired_labels = self._load_desired_labels()
        existing_labels = self._load_existing_labels()

        for label in desired_labels:
            self._sync_label(label, existing_labels)

        self._delete_orphan_labels(desired_labels, existing_labels)

        self._print_summary()

    def _load_desired_labels(self) -> JSONList:
        return load_json(self.resources_dir / 'labels.json')

    def _load_existing_labels(self) -> dict[str, JSONDict]:
        labels: JSONList = self.client.get(f"{self.client.repo_url}/labels")

        return {
            label['name']: label
            for label in labels
        }

    def _sync_label(self, desired_label: JSONDict, existing_labels: dict[str, JSONDict]) -> None:
        existing = existing_labels.get(desired_label['name'])

        if existing is None:
            self._create_label(desired_label)
            return

        if self._labels_are_equal(desired_label, existing):
            print(f"{SKIPPED} {desired_label['name']}")
            self.skipped += 1
            return

        self._update_label(desired_label)

    def _create_label(self, label: JSONDict) -> None:
        print(f"{CREATED} {label['name']}")

        self.client.post(f"{self.client.repo_url}/labels", label)

        self.created += 1

    def _update_label(self, label: JSONDict) -> None:
        print(f"{UPDATED} {label['name']}")

        self.client.patch(
            f"{self.client.repo_url}/labels/{label['name']}",
            label
        )

        self.updated += 1

    def _labels_are_equal(self, desired: JSONDict, existing: JSONDict) -> bool:
        return (
            desired['color'] == existing['color']
            and
            desired['description'] == existing['description']
        )

    def _delete_orphan_labels(self, desired_labels: JSONList, existing_labels: dict[str, JSONDict]) -> None:
        desired_names = {
            label['name']
            for label in desired_labels
        }

        for label_name in existing_labels:
            if label_name not in desired_names:
                self._delete_label(label_name)

    def _delete_label(self, name: str) -> None:
        print(f"{DELETED} {name}")

        self.client.delete(f"{self.client.repo_url}/labels/{name}")

        self.deleted += 1

    def _print_summary(self) -> None:
        print('\nLabels Summary:')
        print(f"Created: {self.created}")
        print(f"Updated: {self.updated}")
        print(f"Skipped: {self.skipped}")
        print(f"Deleted: {self.deleted}")

    # --- Export ------------------------------------------------------------

    def export(self) -> None:
        labels = self.client.paginate(f"{self.client.repo_url}/labels")
        exported = [self._to_json(label) for label in labels]

        path = self.resources_dir / "labels.json"
        save_json(path, exported)

        print(f"Exported {len(exported)} labels -> {path}")

    def _to_json(self, label: JSONDict) -> JSONDict:
        return {
            "name": label["name"],
            "color": label["color"],
            "description": label.get("description") or "",
        }