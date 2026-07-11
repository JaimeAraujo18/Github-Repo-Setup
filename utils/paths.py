from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
# This tool's own resources/ — only the *.example.json files live here now.
# A real project's resources live wherever Config.resources_path points to
# (see core/config.py and utils/config_prompt.resolve_resources_path).
RESOURCES_DIR = PROJECT_ROOT / "resources"
COMMANDS_DIR = PROJECT_ROOT / "commands"
SERVICES_DIR = PROJECT_ROOT / "services"
UTILS_DIR = PROJECT_ROOT / "utils"
LOGS_DIR = PROJECT_ROOT / "logs"
