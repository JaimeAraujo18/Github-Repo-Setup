import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

from utils.paths import PROJECT_ROOT

ENV_PATH = PROJECT_ROOT / ".env"

load_dotenv(ENV_PATH)


@dataclass
class Config:
    token: str
    owner: str
    repo: str
    project_name: str
    resources_path: Path

def load_config() -> Config:
    # Imported lazily so config_prompt (which imports ENV_PATH back from this
    # module) doesn't create a circular import at module load time.
    from utils.config_prompt import abort_missing_token, resolve_required, resolve_resources_path

    token = os.getenv("GITHUB_TOKEN") or ""

    if not token:
        abort_missing_token()

    owner = resolve_required("GITHUB_OWNER", "usuário/organização do GitHub", os.getenv("GITHUB_OWNER") or "")
    repo = resolve_required("GITHUB_REPO", "nome do repositório", os.getenv("GITHUB_REPO") or "")
    resources_path = resolve_resources_path(os.getenv("RESOURCES_PATH") or "")

    project_name = os.getenv("PROJECT_NAME") or f"{repo} Project Board"

    return Config(
        token=token,
        owner=owner,
        repo=repo,
        project_name=project_name,
        resources_path=resources_path,
    )
