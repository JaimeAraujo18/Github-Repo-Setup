from pathlib import Path

import pytest

from services.label_service import LabelService
from tests.fakes import FakeGitHubClient
from utils.json_loader import load_json


def test_export_writes_labels_json(tmp_path: Path) -> None:
    client = FakeGitHubClient()
    client.on_paginate(
        f"{client.repo_url}/labels",
        [
            {"name": "type: bug", "color": "D73A4A", "description": "Something isn't working."},
            {"name": "type: feature", "color": "0E8A16", "description": None},
        ],
    )

    LabelService(client, tmp_path).export()

    assert load_json(tmp_path / "labels.json") == [
        {"name": "type: bug", "color": "D73A4A", "description": "Something isn't working."},
        {"name": "type: feature", "color": "0E8A16", "description": ""},
    ]


def test_export_prints_summary(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    client = FakeGitHubClient()
    client.on_paginate(f"{client.repo_url}/labels", [])

    LabelService(client, tmp_path).export()

    assert "Exported 0 labels" in capsys.readouterr().out
