import sys

from commands.demo import run_demo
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
        print("python bootstrap.py init             # sync your repo from RESOURCES_PATH")
        print("python bootstrap.py demo             # try the tool on a throwaway demo repo")
        print("python bootstrap.py demo --cleanup   # delete the demo repo and project")

        return

    command = sys.argv[1]

    if command == "init":
        initialize()
    elif command == "demo":
        run_demo(cleanup="--cleanup" in sys.argv[2:])
    else:
        print(f"Unknown command: {command}")


if __name__ == "__main__":
    main()