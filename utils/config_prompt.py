"""Interactive fallback used by config.load_config() when a required .env
value is missing.

Kept out of config.py so that module stays a plain "read the env" file — all
the terminal I/O (prompting, listing suggestions, writing back to .env) lives
here instead.
"""
import json
import sys
from pathlib import Path

from utils.json_loader import load_json
from utils.paths import PROJECT_ROOT

SUGGESTIONS_PATH = PROJECT_ROOT / ".env.suggestions.json"


def abort_missing_token():
    print("GITHUB_TOKEN is not set.")
    print(
        "Create a Personal Access Token (classic or fine-grained) with the "
        "`repo` and `project` scopes, then set GITHUB_TOKEN in .env — see "
        ".env.example for the other required variables."
    )
    sys.exit(1)


def resolve_required(key: str, label: str, current: str) -> str:
    """Return `current` unchanged if it's set. Otherwise prompt for it —
    offering previously used values as numbered suggestions — or abort if the
    user cancels (blank input) or if stdin isn't interactive."""
    if current:
        return current

    print(f"{key} is not set ({label}).")

    if not sys.stdin.isatty():
        # No one to prompt (e.g. running in CI) — fail instead of hanging.
        print(f"Cannot prompt for {key} in a non-interactive session. Aborting.")
        sys.exit(1)

    suggestions = _load_suggestions().get(key, [])

    if suggestions:
        print("Previously used values:")
        for index, value in enumerate(suggestions, start=1):
            print(f"  {index}. {value}")

    value = input(
        f"Enter {label} (blank to cancel"
        + (", or a number from the list above): " if suggestions else "): ")
    ).strip()

    if not value:
        print("Cancelled.")
        sys.exit(1)

    if value.isdigit():
        index = int(value) - 1
        if 0 <= index < len(suggestions):
            return suggestions[index]

        print(f"'{value}' doesn't match any suggestion. Aborting.")
        sys.exit(1)

    _save_suggestion(key, value)
    _maybe_write_to_env(key, value)

    return value


def resolve_resources_path(current: str) -> Path:
    """Return the resources folder to sync from. `current` is the raw
    RESOURCES_PATH env value (may be empty or invalid).

    Unlike owner/repo, a real project keeps its own resources/ folder
    versioned inside its own repo — this tool only ships *.example.json as a
    starting kit (see resources/). So instead of a single value, this prompts
    for a *path*, offering previously used paths as suggestions and a
    scaffold option (copy the examples there) when the target doesn't exist
    yet. Aborts if the user cancels (blank input) or stdin isn't interactive.
    """
    if current:
        path = Path(current)

        if _is_valid_resources_dir(path):
            return path

        print(
            f"RESOURCES_PATH is set to '{current}', but it doesn't look like a "
            "valid resources folder (must be a directory containing project.json)."
        )

    if not sys.stdin.isatty():
        print("Cannot prompt for RESOURCES_PATH in a non-interactive session. Aborting.")
        sys.exit(1)

    return _prompt_resources_path()


def _prompt_resources_path() -> Path:
    while True:
        suggestions = _load_suggestions().get("RESOURCES_PATH", [])

        if suggestions:
            print("Previously used paths:")
            for index, value in enumerate(suggestions, start=1):
                print(f"  {index}. {value}")

        raw = input(
            "Enter the path to your project's resources folder (blank to cancel"
            + (", or a number from the list above): " if suggestions else "): ")
        ).strip()

        if not raw:
            print("Cancelled.")
            sys.exit(1)

        if raw.isdigit():
            index = int(raw) - 1

            if 0 <= index < len(suggestions):
                path = Path(suggestions[index])

                if _is_valid_resources_dir(path):
                    return path

                print(f"'{path}' no longer looks like a valid resources folder.")
                continue

            print(f"'{raw}' doesn't match any suggestion.")
            continue

        path = Path(raw)

        if not path.exists():
            if _maybe_scaffold(path):
                _save_suggestion("RESOURCES_PATH", str(path))
                _maybe_write_to_env("RESOURCES_PATH", str(path))
                return path

            continue

        if not _is_valid_resources_dir(path):
            print(f"'{path}' exists but doesn't contain a project.json — not a valid resources folder.")
            continue

        _save_suggestion("RESOURCES_PATH", str(path))
        _maybe_write_to_env("RESOURCES_PATH", str(path))

        return path


def _is_valid_resources_dir(path: Path) -> bool:
    return path.is_dir() and (path / "project.json").is_file()


def _maybe_scaffold(path: Path) -> bool:
    answer = input(
        f"'{path}' doesn't exist. Create it from the example resources? [y/N] "
    ).strip().lower()

    if answer not in ("y", "yes", "s", "sim"):
        return False

    _scaffold_resources(path)
    print(f"Created {path} from the example resources — edit the files there before running again.")

    return True


def _scaffold_resources(target: Path) -> None:
    from utils.paths import RESOURCES_DIR

    target.mkdir(parents=True, exist_ok=True)
    (target / "issues").mkdir(exist_ok=True)

    for example in RESOURCES_DIR.glob("*.example.json"):
        destination = target / example.name.replace(".example.json", ".json")
        destination.write_text(example.read_text(encoding="utf-8"), encoding="utf-8")

    for example in (RESOURCES_DIR / "issues").glob("*.example.json"):
        destination = target / "issues" / example.name.replace(".example.json", ".json")
        destination.write_text(example.read_text(encoding="utf-8"), encoding="utf-8")


def _load_suggestions() -> dict[str, list[str]]:
    if not SUGGESTIONS_PATH.exists():
        return {}

    try:
        return load_json(SUGGESTIONS_PATH)
    except ValueError:
        # Corrupted/hand-edited file — treat as no suggestions rather than
        # crashing the whole bootstrap over a cache file.
        return {}


def _save_suggestion(key: str, value: str):
    suggestions = _load_suggestions()
    values = suggestions.setdefault(key, [])

    if value in values:
        values.remove(value)

    values.insert(0, value)
    suggestions[key] = values[:5]  # keep the list short

    SUGGESTIONS_PATH.write_text(
        json.dumps(suggestions, indent=2), encoding="utf-8"
    )


def _maybe_write_to_env(key: str, value: str):
    answer = input(f"Save {key} to .env for next time? [y/N] ").strip().lower()

    if answer not in ("y", "yes", "s", "sim"):
        return

    _write_env_value(key, value)
    print(f"Saved {key} to .env.")


def _write_env_value(key: str, value: str):
    from core.config import ENV_PATH  # local import — avoids a circular import

    lines = (
        ENV_PATH.read_text(encoding="utf-8").splitlines()
        if ENV_PATH.exists()
        else []
    )

    prefix = f"{key}="
    for index, line in enumerate(lines):
        if line.startswith(prefix):
            lines[index] = f"{key}={value}"
            break
    else:
        lines.append(f"{key}={value}")

    ENV_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
