from pathlib import Path

from services.issue_service import IssueService
from tests.fakes import FakeGitHubClient
from utils.json_loader import load_json


def make_service(tmp_path: Path) -> tuple[IssueService, FakeGitHubClient]:
    client = FakeGitHubClient()
    (tmp_path / "issues").mkdir()
    service = IssueService(client, {}, None, tmp_path)
    return service, client


def test_export_writes_issues_and_skips_pull_requests(tmp_path: Path) -> None:
    service, client = make_service(tmp_path)
    client.on_paginate(
        f"{client.repo_url}/issues?state=all",
        [
            {
                "number": 2,
                "node_id": "I_2",
                "title": "Second issue",
                "body": "Body 2",
                "labels": [{"name": "type: bug"}],
                "milestone": {"number": 1, "title": "stale title"},
            },
            {
                "number": 1,
                "node_id": "I_1",
                "title": "First issue",
                "body": None,
                "labels": [],
            },
            {
                "number": 3,
                "node_id": "I_3",
                "title": "A pull request",
                "pull_request": {"url": "..."},
            },
        ],
    )

    service.export(milestones_by_number={1: "Core"}, item_values={})

    exported = load_json(tmp_path / "issues" / "exported.json")

    assert exported == [
        {"title": "First issue", "body": ""},
        {
            "title": "Second issue",
            "body": "Body 2",
            "labels": ["type: bug"],
            "milestone": "Core",
        },
    ]


def test_export_merges_project_item_values(tmp_path: Path) -> None:
    service, client = make_service(tmp_path)
    client.on_paginate(
        f"{client.repo_url}/issues?state=all",
        [{"number": 1, "node_id": "I_1", "title": "An issue", "body": "", "labels": []}],
    )

    service.export(
        milestones_by_number={},
        item_values={"I_1": {"status": "Done", "story_points": 3}},
    )

    exported = load_json(tmp_path / "issues" / "exported.json")

    assert exported == [
        {"title": "An issue", "body": "", "status": "Done", "story_points": 3},
    ]
