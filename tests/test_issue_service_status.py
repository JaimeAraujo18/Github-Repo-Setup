from pathlib import Path

import pytest

from services.issue_service import IssueService, ProjectContext
from tests.fakes import FakeGitHubClient
from utils.types import JSONDict


def make_service(project: ProjectContext) -> tuple[IssueService, FakeGitHubClient]:
    client = FakeGitHubClient()
    client.on(
        "addProjectV2ItemById",
        lambda _variables: {"addProjectV2ItemById": {"item": {"id": "item-1"}}},
    )
    client.on(
        "updateProjectV2ItemFieldValue",
        lambda _variables: {"updateProjectV2ItemFieldValue": {"projectV2Item": {"id": "item-1"}}},
    )

    service = IssueService(client, {}, project, Path("."))
    return service, client


def make_project(**overrides: object) -> ProjectContext:
    project: ProjectContext = {
        "project_id": "proj-1",
        "fields": {"Status": "field-status", "Epic": "field-epic"},
        "options": {
            "Status": {"Product Backlog": "opt-pb", "Done": "opt-done"},
            "Epic": {"Backend": "opt-be"},
        },
        "defaults": {"Status": "Product Backlog"},
    }
    project.update(overrides)
    return project


def set_option_ids(client: FakeGitHubClient) -> list[str]:
    return [
        variables["value"]["singleSelectOptionId"]
        for _, variables in client.calls_matching("updateProjectV2ItemFieldValue")
    ]


def test_issue_without_status_gets_the_default() -> None:
    service, client = make_service(make_project())

    service._add_to_project({"node_id": "I_1"}, {"title": "An issue"})

    assert set_option_ids(client) == ["opt-pb"]


def test_issue_with_unknown_status_warns_and_falls_back_to_default(
    caplog: pytest.LogCaptureFixture,
) -> None:
    service, client = make_service(make_project())

    with caplog.at_level("WARNING"):
        service._add_to_project(
            {"node_id": "I_1"},
            {"title": "An issue", "status": "Backlogg"},
        )

    assert set_option_ids(client) == ["opt-pb"]
    assert "Backlogg" in caplog.text
    assert "Product Backlog" in caplog.text


def test_issue_with_valid_status_keeps_it() -> None:
    service, client = make_service(make_project())

    service._add_to_project({"node_id": "I_1"}, {"title": "An issue", "status": "Done"})

    assert set_option_ids(client) == ["opt-done"]


def test_unknown_status_without_default_skips_as_before(
    caplog: pytest.LogCaptureFixture,
) -> None:
    service, client = make_service(make_project(defaults={}))

    with caplog.at_level("WARNING"):
        service._add_to_project(
            {"node_id": "I_1"},
            {"title": "An issue", "status": "Nope"},
        )

    assert set_option_ids(client) == []
    assert "Nope" in caplog.text


def test_no_status_and_no_default_sets_nothing() -> None:
    service, client = make_service(make_project(defaults={}))

    service._add_to_project({"node_id": "I_1"}, {"title": "An issue"})

    assert set_option_ids(client) == []


def test_context_without_defaults_key_is_tolerated() -> None:
    # Older ProjectService context (or a hand-built one) may not carry
    # "defaults" at all — behave exactly like before the feature existed.
    project = make_project()
    del project["defaults"]
    service, client = make_service(project)

    service._add_to_project({"node_id": "I_1"}, {"title": "An issue"})

    assert set_option_ids(client) == []


def test_default_does_not_leak_into_other_option_fields() -> None:
    service, client = make_service(make_project())

    service._add_to_project({"node_id": "I_1"}, {"title": "An issue"})

    field_ids = [
        variables["fieldId"]
        for _, variables in client.calls_matching("updateProjectV2ItemFieldValue")
    ]

    assert field_ids == ["field-status"]  # no Epic value was set


def test_resolve_status_prefers_declared_over_default() -> None:
    service, _ = make_service(make_project())

    desired: JSONDict = {"title": "An issue", "status": "Done"}

    assert service._resolve_status(make_project(), desired) == "Done"
