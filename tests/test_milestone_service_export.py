from pathlib import Path

from services.milestone_service import MilestoneService
from tests.fakes import FakeGitHubClient
from utils.json_loader import load_json


def test_export_writes_milestones_json_and_returns_number_to_title(tmp_path: Path) -> None:
    client = FakeGitHubClient()
    client.on_paginate(
        f"{client.repo_url}/milestones?state=all",
        [
            {"number": 1, "title": "Core", "description": "Core work."},
            {"number": 2, "title": "DX", "description": None},
        ],
    )

    result = MilestoneService(client, tmp_path).export()

    assert load_json(tmp_path / "milestones.json") == [
        {"title": "Core", "description": "Core work."},
        {"title": "DX", "description": ""},
    ]
    assert result == {1: "Core", 2: "DX"}
