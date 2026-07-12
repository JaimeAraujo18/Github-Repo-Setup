import sys
from pathlib import Path

from commands.demo import run_demo
from commands.export import run_export
from commands.init import initialize


def _ensure_utf8_stdio():
    # Windows terminals often default stdout/stderr to the system codepage
    # (e.g. cp1252), which can't encode the ✓/➕/⏭ symbols the services print.
    # Reconfiguring to UTF-8 keeps that output readable everywhere.
    for stream in (sys.stdout, sys.stderr):
        # Not every TextIO implementation exposes reconfigure — look it up
        # dynamically instead of asserting it's there (keeps type checkers
        # happy without a blanket try/except).
        reconfigure = getattr(stream, "reconfigure", None)

        if callable(reconfigure):
            reconfigure(encoding="utf-8")


def main():
    _ensure_utf8_stdio()

    if len(sys.argv) < 2:
        print("Usage:")
        print("python bootstrap.py init                  # sync your repo from RESOURCES_PATH")
        print("python bootstrap.py export                # export the repo's current state into JSON files")
        print("python bootstrap.py export --in-place     #   ...overwriting RESOURCES_PATH directly")
        print("python bootstrap.py export --output PATH  #   ...into a custom folder")
        print("python bootstrap.py export --yes          #   ...skipping the overwrite confirmation")
        print("python bootstrap.py demo                  # try the tool on a throwaway demo repo")
        print("python bootstrap.py demo --cleanup        # delete the demo repo and project")

        return

    command = sys.argv[1]
    args = sys.argv[2:]

    if command == "init":
        initialize()
    elif command == "export":
        run_export(
            output=_parse_output_flag(args),
            in_place="--in-place" in args,
            assume_yes="--yes" in args,
        )
    elif command == "demo":
        run_demo(cleanup="--cleanup" in args)
    else:
        print(f"Unknown command: {command}")


def _parse_output_flag(args: list[str]) -> Path | None:
    if "--output" not in args:
        return None

    index = args.index("--output")

    if index + 1 >= len(args):
        print("--output requires a path argument.")
        sys.exit(1)

    return Path(args[index + 1])


if __name__ == "__main__":
    main()