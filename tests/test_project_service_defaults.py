from pathlib import Path

import pytest

from services.project_service import ProjectService
from tests.fakes import FakeGitHubClient
from utils.types import JSONList


def make_service() -> tuple[ProjectService, FakeGitHubClient]:
    client = FakeGitHubClient()
    service = ProjectService(client, Path("."))
    return service, client


def test_explicitly_marked_option_wins() -> None:
    service, _ = make_service()

    fields: JSONList = [
        {
            "name": "Status",
            "type": "single_select",
            "options": [
                {"name": "Backlog", "color": "GRAY", "description": ""},
                {"name": "In Progress", "color": "YELLOW", "description": "", "default": True},
            ],
        },
    ]

    assert service._resolve_default_options(fields) == {"Status": "In Progress"}


def test_status_defaults_to_first_option_when_none_marked() -> None:
    service, _ = make_service()

    fields: JSONList = [
        {
            "name": "Status",
            "type": "single_select",
            "options": [
                {"name": "Product Backlog", "color": "GRAY", "description": ""},
                {"name": "Done", "color": "GREEN", "description": ""},
            ],
        },
    ]

    assert service._resolve_default_options(fields) == {"Status": "Product Backlog"}


def test_status_first_option_default_works_for_plain_string_options() -> None:
    service, _ = make_service()

    fields: JSONList = [
        {"name": "Status", "type": "single_select", "options": ["Todo", "Done"]},
    ]

    assert service._resolve_default_options(fields) == {"Status": "Todo"}


def test_multiple_marked_options_warn_and_use_first(
    caplog: pytest.LogCaptureFixture,
) -> None:
    service, _ = make_service()

    fields: JSONList = [
        {
            "name": "Status",
            "type": "single_select",
            "options": [
                {"name": "A", "color": "GRAY", "description": "", "default": True},
                {"name": "B", "color": "BLUE", "description": "", "default": True},
            ],
        },
    ]

    with caplog.at_level("WARNING"):
        defaults = service._resolve_default_options(fields)

    assert defaults == {"Status": "A"}
    assert "multiple options marked as default" in caplog.text


def test_non_status_field_gets_no_implicit_default() -> None:
    # A status-less issue still belongs on the board, but silently assigning
    # an Epic to every issue that doesn't declare one would be wrong — only
    # an explicit "default": true opts a non-Status field in.
    service, _ = make_service()

    fields: JSONList = [
        {"name": "Epic", "type": "single_select", "options": ["Backend", "Frontend"]},
        {
            "name": "Sprint",
            "type": "single_select",
            "options": [
                {"name": "Sprint 1", "color": "BLUE", "description": "", "default": True},
                {"name": "Sprint 2", "color": "GREEN", "description": ""},
            ],
        },
        {"name": "Story Points", "type": "number"},
    ]

    assert service._resolve_default_options(fields) == {"Sprint": "Sprint 1"}


def test_default_flag_does_not_break_option_idempotency() -> None:
    # "default": true is config-only metadata — it must not leak into the
    # GraphQL options input nor make an otherwise-identical option list look
    # drifted (which would trigger a pointless, id-resetting mutation).
    service, client = make_service()
    service.project_created = True

    desired = {
        "name": "Status",
        "type": "single_select",
        "options": [
            {"name": "Todo", "color": "GRAY", "description": "d", "default": True},
        ],
    }
    existing = {
        "id": "field-1",
        "name": "Status",
        "options": [
            {"id": "old-1", "name": "Todo", "color": "GRAY", "description": "d"},
        ],
    }

    result = service._update_field_options(desired, existing)

    assert client.calls_matching("updateProjectV2Field") == []
    assert result is existing
