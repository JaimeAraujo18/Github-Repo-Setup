import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

from utils.paths import PROJECT_ROOT

ENV_PATH = PROJECT_ROOT / ".env"

load_dotenv(ENV_PATH)


DEFAULT_HTTP_TIMEOUT = 30.0
DEFAULT_HTTP_MAX_RETRIES = 4
DEFAULT_HTTP_RETRY_BASE_DELAY = 1.0


@dataclass
class Config:
    token: str
    owner: str
    repo: str
    project_name: str
    resources_path: Path
    http_timeout: float
    http_max_retries: int
    http_retry_base_delay: float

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

    return build_config(
        token=token,
        owner=owner,
        repo=repo,
        project_name=project_name,
        resources_path=resources_path,
    )


def build_config(
    *, token: str, owner: str, repo: str, project_name: str, resources_path: Path
) -> Config:
    """Assemble a Config without any prompting — for commands (like demo)
    that determine owner/repo themselves instead of reading them from .env.
    The HTTP tuning knobs still come from the environment."""
    return Config(
        token=token,
        owner=owner,
        repo=repo,
        project_name=project_name,
        resources_path=resources_path,
        http_timeout=_getenv_float("HTTP_TIMEOUT", DEFAULT_HTTP_TIMEOUT),
        http_max_retries=_getenv_int("HTTP_MAX_RETRIES", DEFAULT_HTTP_MAX_RETRIES),
        http_retry_base_delay=_getenv_float("HTTP_RETRY_BASE_DELAY", DEFAULT_HTTP_RETRY_BASE_DELAY),
    )


def _getenv_float(name: str, default: float) -> float:
    # Tolerant parsing — an unset/blank/malformed env var falls back to the
    # default instead of crashing the whole run over a typo in .env.
    raw = os.getenv(name)

    if not raw:
        return default

    try:
        return float(raw)
    except ValueError:
        return default


def _getenv_int(name: str, default: int) -> int:
    raw = os.getenv(name)

    if not raw:
        return default

    try:
        return int(raw)
    except ValueError:
        return default
