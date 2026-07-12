from pathlib import Path

import pytest

from services.project_service import ProjectService
from tests.fakes import FakeGitHubClient
from utils.json_loader import load_json
from utils.types import JSONDict


def make_service(tmp_path: Path) -> tuple[ProjectService, FakeGitHubClient]:
    client = FakeGitHubClient()
    service = ProjectService(client, tmp_path)
    return service, client


def test_export_returns_none_when_no_project_linked(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    service, client = make_service(tmp_path)
    client.on_get(client.repo_url, {"node_id": "repo-1"})
    client.on("projectsV2", lambda _v: {"node": {"projectsV2": {"nodes": []}}})

    data, item_values = service.export()

    assert data is None
    assert item_values == {}
    assert "No project board linked" in capsys.readouterr().out
    assert not (tmp_path / "project.json").exists()


def test_export_writes_project_json_and_item_values(tmp_path: Path) -> None:
    service, client = make_service(tmp_path)
    client.on_get(client.repo_url, {"node_id": "repo-1"})
    client.on(
        "projectsV2",
        lambda _v: {
            "node": {
                "projectsV2": {
                    "nodes": [{"id": "proj-1", "title": "Dev Board", "shortDescription": "desc"}]
                }
            }
        },
    )
    client.on(
        "fields(first: 50)",
        lambda _v: {
            "node": {
                "fields": {
                    "nodes": [
                        {"id": "field-status", "name": "Status", "dataType": "SINGLE_SELECT",
                         "options": [{"id": "opt-done", "name": "Done", "color": "GREEN", "description": ""}]},
                        {"id": "field-sp", "name": "Story Points", "dataType": "NUMBER"},
                        {"id": "field-title", "name": "Title", "dataType": "TITLE"},
                    ]
                }
            }
        },
    )
    client.on(
        "items(first: 100",
        lambda _v: {
            "node": {
                "items": {
                    "pageInfo": {"hasNextPage": False, "endCursor": None},
                    "nodes": [
                        {
                            "content": {"id": "I_1"},
                            "fieldValues": {
                                "nodes": [
                                    {"name": "Done", "field": {"id": "field-status"}},
                                    {"number": 5, "field": {"id": "field-sp"}},
                                ]
                            },
                        },
                        {
                            "content": None,  # draft item, no linked issue
                            "fieldValues": {"nodes": []},
                        },
                    ],
                }
            }
        },
    )

    data, item_values = service.export()

    assert data == {
        "name": "Dev Board",
        "description": "desc",
        "fields": [
            {
                "name": "Status",
                "type": "single_select",
                "options": [{"name": "Done", "color": "GREEN", "description": ""}],
            },
            {"name": "Story Points", "type": "number"},
        ],
    }
    assert load_json(tmp_path / "project.json") == data
    assert item_values == {"I_1": {"status": "Done", "story_points": 5}}


def test_extract_item_values_ignores_unknown_fields() -> None:
    service, _ = make_service(Path("."))

    item: JSONDict = {
        "fieldValues": {
            "nodes": [
                {"name": "Backend", "field": {"id": "field-epic"}},
                {"number": 42, "field": {"id": "field-unmapped"}},
            ]
        }
    }

    result = service._extract_item_values(item, {"field-epic": "Epic"})

    assert result == {"epic": "Backend"}
