from pathlib import Path
from typing import Callable

import pytest

from services.project_service import ProjectService
from tests.fakes import FakeGitHubClient
from utils.markers import SKIPPED, UPDATED
from utils.types import JSONDict, JSONList


def make_service(*, project_created: bool = False) -> tuple[ProjectService, FakeGitHubClient]:
    client = FakeGitHubClient()
    service = ProjectService(client, Path("."))
    service.project_created = project_created
    return service, client


def status_field(options: JSONList) -> JSONDict:
    return {"name": "Status", "type": "single_select", "options": options}


def existing_field(id_: str, options: JSONList) -> JSONDict:
    return {"id": id_, "name": "Status", "options": options}


def update_response(field_id: str, prefix: str) -> Callable[[JSONDict], JSONDict]:
    def responder(variables: JSONDict) -> JSONDict:
        options: JSONList = variables["options"]
        return {
            "updateProjectV2Field": {
                "projectV2Field": {
                    "id": field_id,
                    "name": "Status",
                    "options": [
                        {**option, "id": f"{prefix}-{i}"}
                        for i, option in enumerate(options)
                    ],
                }
            }
        }

    return responder


def test_normalize_option_string_defaults() -> None:
    service, _ = make_service()

    assert service._normalize_option("Todo") == {
        "name": "Todo",
        "color": "GRAY",
        "description": "",
    }


def test_new_project_replaces_default_status_options() -> None:
    service, client = make_service(project_created=True)
    client.on("updateProjectV2Field", update_response("field-1", "new"))

    desired = status_field([
        {"name": "📥 Product Backlog", "color": "GRAY", "description": "Backlog."},
        {"name": "🚧 In Progress", "color": "YELLOW", "description": "In progress."},
        {"name": "✅ Done", "color": "GREEN", "description": "Done."},
    ])
    existing = existing_field("field-1", [
        {"id": "old-1", "name": "Todo", "color": "GRAY", "description": ""},
        {"id": "old-2", "name": "In Progress", "color": "YELLOW", "description": ""},
        {"id": "old-3", "name": "Done", "color": "GREEN", "description": ""},
    ])

    result = service._update_field_options(desired, existing)

    mutation_calls = client.calls_matching("updateProjectV2Field")
    assert len(mutation_calls) == 1

    _, variables = mutation_calls[0]
    assert variables["options"] == [
        {"name": "📥 Product Backlog", "color": "GRAY", "description": "Backlog."},
        {"name": "🚧 In Progress", "color": "YELLOW", "description": "In progress."},
        {"name": "✅ Done", "color": "GREEN", "description": "Done."},
    ]
    assert [option["name"] for option in result["options"]] == [
        "📥 Product Backlog", "🚧 In Progress", "✅ Done",
    ]
    assert service.fields_updated == 1


def test_new_project_full_replacement_ignores_similarly_named_existing_options() -> None:
    # Even though "In Progress"/"Done" look like the same columns as the
    # desired emoji-prefixed names, a project this run just created has no
    # items yet, so the whole option list is replaced outright rather than
    # trying to line them up — there's nothing to preserve.
    service, client = make_service(project_created=True)
    client.on("updateProjectV2Field", update_response("field-1", "new"))

    desired = status_field([
        {"name": "🚧 In Progress", "color": "YELLOW", "description": ""},
        {"name": "✅ Done", "color": "GREEN", "description": ""},
    ])
    existing = existing_field("field-1", [
        {"id": "old-1", "name": "In Progress", "color": "YELLOW", "description": ""},
        {"id": "old-2", "name": "Done", "color": "GREEN", "description": ""},
    ])

    service._update_field_options(desired, existing)

    _, variables = client.calls_matching("updateProjectV2Field")[0]
    names = [option["name"] for option in variables["options"]]

    assert names == ["🚧 In Progress", "✅ Done"]
    assert "In Progress" not in names
    assert "Done" not in names


def test_preexisting_project_never_mutates_even_with_drift() -> None:
    # updateProjectV2Field assigns every option a brand-new id on every call
    # (verified against the live API — see tests/integration/
    # test_live_option_reconciliation.py), which would blank the Status
    # value already set on any existing project item. So a field on a
    # project that already existed before this run is never mutated, no
    # matter how far it's drifted from the desired config.
    service, client = make_service(project_created=False)

    desired = status_field([
        {"name": "📥 Product Backlog", "color": "GRAY", "description": "Backlog."},
        {"name": "New Column", "color": "PURPLE", "description": "Not present yet."},
    ])
    existing = existing_field("field-1", [
        {"id": "old-1", "name": "📥 Product Backlog", "color": "BLUE", "description": "stale"},
    ])

    result = service._update_field_options(desired, existing)

    assert client.calls_matching("updateProjectV2Field") == []
    assert service.fields_updated == 0
    assert service.fields_skipped == 1
    assert result is existing


def test_preexisting_project_warns_about_missing_options(
    caplog: pytest.LogCaptureFixture,
) -> None:
    service, _ = make_service(project_created=False)

    desired = status_field([
        {"name": "📥 Product Backlog", "color": "GRAY", "description": ""},
        {"name": "New Column", "color": "PURPLE", "description": ""},
    ])
    existing = existing_field("field-1", [
        {"id": "old-1", "name": "📥 Product Backlog", "color": "GRAY", "description": ""},
    ])

    with caplog.at_level("WARNING"):
        service._update_field_options(desired, existing)

    assert "New Column" in caplog.text


def test_skip_when_options_already_match(capsys: pytest.CaptureFixture[str]) -> None:
    service, client = make_service(project_created=True)

    desired = status_field([
        {"name": "Todo", "color": "GRAY", "description": "d"},
    ])
    existing = existing_field("field-1", [
        {"id": "old-1", "name": "Todo", "color": "GRAY", "description": "d"},
    ])

    result = service._update_field_options(desired, existing)

    assert client.calls_matching("updateProjectV2Field") == []
    assert service.fields_skipped == 1
    assert service.fields_updated == 0
    assert result is existing
    assert f"{SKIPPED} Field: Status" in capsys.readouterr().out


def test_update_on_color_drift(capsys: pytest.CaptureFixture[str]) -> None:
    service, client = make_service(project_created=True)
    client.on("updateProjectV2Field", update_response("field-1", "new"))

    desired = status_field([
        {"name": "Todo", "color": "BLUE", "description": "d"},
    ])
    existing = existing_field("field-1", [
        {"id": "old-1", "name": "Todo", "color": "GRAY", "description": "d"},
    ])

    service._update_field_options(desired, existing)

    assert len(client.calls_matching("updateProjectV2Field")) == 1
    assert service.fields_updated == 1
    assert f"{UPDATED} Field: Status" in capsys.readouterr().out


def test_update_on_description_drift() -> None:
    service, client = make_service(project_created=True)
    client.on("updateProjectV2Field", update_response("field-1", "new"))

    desired = status_field([
        {"name": "Todo", "color": "GRAY", "description": "new desc"},
    ])
    existing = existing_field("field-1", [
        {"id": "old-1", "name": "Todo", "color": "GRAY", "description": "old desc"},
    ])

    service._update_field_options(desired, existing)

    assert len(client.calls_matching("updateProjectV2Field")) == 1
    assert service.fields_updated == 1


def test_option_ids_refreshed_from_mutation_response() -> None:
    service, client = make_service(project_created=True)
    client.on("updateProjectV2Field", update_response("field-1", "fresh"))

    desired = status_field([
        {"name": "Todo", "color": "BLUE", "description": ""},
    ])
    existing = existing_field("field-1", [
        {"id": "old-1", "name": "Todo", "color": "GRAY", "description": ""},
    ])

    result = service._update_field_options(desired, existing)

    ids = {option["name"]: option["id"] for option in result["options"]}
    assert ids["Todo"] == "fresh-0"
    assert ids["Todo"] != "old-1"


def test_order_follows_config() -> None:
    service, client = make_service(project_created=True)
    client.on("updateProjectV2Field", update_response("field-1", "new"))

    desired = status_field([
        {"name": "A", "color": "GRAY", "description": ""},
        {"name": "B", "color": "GRAY", "description": ""},
    ])
    existing = existing_field("field-1", [
        {"id": "old-1", "name": "B", "color": "GRAY", "description": ""},
        {"id": "old-2", "name": "A", "color": "GRAY", "description": ""},
    ])

    service._update_field_options(desired, existing)

    _, variables = client.calls_matching("updateProjectV2Field")[0]
    assert [option["name"] for option in variables["options"]] == ["A", "B"]


def test_null_description_treated_as_empty() -> None:
    service, client = make_service(project_created=True)

    desired = status_field([
        {"name": "Todo", "color": "GRAY"},
    ])
    existing = existing_field("field-1", [
        {"id": "old-1", "name": "Todo", "color": "GRAY", "description": None},
    ])

    service._update_field_options(desired, existing)

    assert client.calls_matching("updateProjectV2Field") == []
    assert service.fields_skipped == 1


def test_number_field_untouched(capsys: pytest.CaptureFixture[str]) -> None:
    service, client = make_service(project_created=False)

    desired: JSONDict = {"name": "Story Points", "type": "number"}
    existing: JSONDict = {"id": "field-2", "name": "Story Points"}

    result = service._update_field_options(desired, existing)

    assert client.calls == []
    assert service.fields_skipped == 1
    assert result is existing
    assert f"{SKIPPED} Field: Story Points" in capsys.readouterr().out


def test_sync_fields_wires_created_and_updated_fields() -> None:
    service, client = make_service(project_created=True)

    def existing_fields_response(_variables: JSONDict) -> JSONDict:
        return {
            "node": {
                "fields": {
                    "nodes": [
                        {
                            "id": "field-1",
                            "name": "Status",
                            "options": [
                                {"id": "old-1", "name": "Todo", "color": "GRAY", "description": ""},
                            ],
                        },
                    ]
                }
            }
        }

    def create_field_response(_variables: JSONDict) -> JSONDict:
        return {
            "createProjectV2Field": {
                "projectV2Field": {
                    "id": "field-3",
                    "name": "Epic",
                    "options": [{"id": "opt-1", "name": "Backend"}],
                }
            }
        }

    client.on("fields(first", existing_fields_response)
    client.on("createProjectV2Field", create_field_response)
    client.on("updateProjectV2Field", update_response("field-1", "new"))

    desired_fields: JSONList = [
        status_field([{"name": "📥 Backlog", "color": "GRAY", "description": ""}]),
        {"name": "Epic", "type": "single_select", "options": ["Backend"]},
    ]

    field_ids, option_ids = service._sync_fields("project-1", desired_fields)

    assert field_ids == {"Status": "field-1", "Epic": "field-3"}
    assert option_ids["Status"] == {"📥 Backlog": "new-0"}
    assert option_ids["Epic"] == {"Backend": "opt-1"}
    assert service.fields_created == 1
    assert service.fields_updated == 1
