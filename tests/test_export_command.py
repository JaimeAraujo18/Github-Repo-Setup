from pathlib import Path

from commands.export import _confirm_overwrite, _existing_resource_files, _resolve_target_dir


def test_default_target_is_a_sibling_export_folder() -> None:
    resources_path = Path(".github/resources")

    assert _resolve_target_dir(resources_path, output=None, in_place=False) == Path(
        ".github/resources-export"
    )


def test_in_place_reuses_resources_path() -> None:
    resources_path = Path(".github/resources")

    assert _resolve_target_dir(resources_path, output=None, in_place=True) == resources_path


def test_explicit_output_wins_over_in_place() -> None:
    resources_path = Path(".github/resources")
    output = Path("/tmp/custom")

    assert _resolve_target_dir(resources_path, output=output, in_place=True) == output


def test_confirm_overwrite_skips_prompt_when_dir_is_empty(tmp_path: Path) -> None:
    assert _confirm_overwrite(tmp_path / "does-not-exist-yet", assume_yes=False) is True


def test_confirm_overwrite_bypassed_with_assume_yes(tmp_path: Path) -> None:
    (tmp_path / "labels.json").write_text("[]", encoding="utf-8")

    assert _confirm_overwrite(tmp_path, assume_yes=True) is True


def test_existing_resource_files_lists_only_present_files(tmp_path: Path) -> None:
    (tmp_path / "labels.json").write_text("[]", encoding="utf-8")
    (tmp_path / "issues").mkdir()
    (tmp_path / "issues" / "exported.json").write_text("[]", encoding="utf-8")

    assert _existing_resource_files(tmp_path) == ["labels.json", "issues/*.json"]


def test_existing_resource_files_empty_for_fresh_dir(tmp_path: Path) -> None:
    assert _existing_resource_files(tmp_path / "brand-new") == []
