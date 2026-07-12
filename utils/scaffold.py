from pathlib import Path

from utils.paths import RESOURCES_DIR


def scaffold_resources(target: Path) -> None:
    """Copy the tool's *.example.json starting kit into `target`, renamed to
    the real filenames the sync services load (labels.json, project.json,
    issues/*.json). Used both to scaffold a new project's resources folder
    (see utils/config_prompt.py) and to build the demo command's throwaway
    resources."""
    target.mkdir(parents=True, exist_ok=True)
    (target / "issues").mkdir(exist_ok=True)

    for example in RESOURCES_DIR.glob("*.example.json"):
        destination = target / example.name.replace(".example.json", ".json")
        destination.write_text(example.read_text(encoding="utf-8"), encoding="utf-8")

    for example in (RESOURCES_DIR / "issues").glob("*.example.json"):
        destination = target / "issues" / example.name.replace(".example.json", ".json")
        destination.write_text(example.read_text(encoding="utf-8"), encoding="utf-8")
