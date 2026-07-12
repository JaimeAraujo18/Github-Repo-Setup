from pathlib import Path

import pytest

from services.project_service import DEFAULT_STATUS_FIELD, ProjectService
from tests.fakes import FakeGitHubClient
from utils.json_loader import load_json
from utils.paths import RESOURCES_DIR
from utils.types import JSONList


def make_service() -> ProjectService:
    return ProjectService(FakeGitHubClient(), Path("."))


def test_injects_example_status_when_absent(capsys: pytest.CaptureFixture[str]) -> None:
    service = make_service()

    fields: JSONList = [
        {"name": "Epic", "type": "single_select", "options": ["Backend"]},
    ]

    result = service._ensure_status_field(fields)

    assert result[0] is DEFAULT_STATUS_FIELD
    assert result[1:] == fields
    assert "declares no Status field" in capsys.readouterr().out


def test_injects_when_no_fields_declared_at_all() -> None:
    # sync() passes desired.get("fields", []) — a project.json without the
    # key entirely still comes out with a usable Status field.
    service = make_service()

    assert service._ensure_status_field([]) == [DEFAULT_STATUS_FIELD]


def test_keeps_declared_status_untouched(capsys: pytest.CaptureFixture[str]) -> None:
    service = make_service()

    fields: JSONList = [
        {"name": "Status", "type": "single_select", "options": ["Todo", "Done"]},
        {"name": "Story Points", "type": "number"},
    ]

    result = service._ensure_status_field(fields)

    assert result is fields
    assert "declares no Status field" not in capsys.readouterr().out


def test_injected_status_provides_the_default_option() -> None:
    # The injected field feeds _resolve_default_options like any declared
    # one — its first option is marked "default": true, so status-less
    # issues land on Product Backlog.
    service = make_service()

    fields = service._ensure_status_field([])
    defaults = service._resolve_default_options(fields)

    assert defaults["Status"] == "📥 Product Backlog"


def test_default_status_field_matches_the_example() -> None:
    # DEFAULT_STATUS_FIELD is hardcoded rather than read from
    # project.example.json at runtime (see the comment above it in
    # project_service.py) — but the two are meant to describe the same
    # Status field. This is the tripwire: edit one without the other and
    # this fails instead of the two silently drifting apart.
    example = load_json(RESOURCES_DIR / "project.example.json")
    example_status = next(
        field for field in example["fields"] if field["name"] == "Status"
    )

    assert DEFAULT_STATUS_FIELD == example_status
