# GitHub Repo Setup

A Python CLI that bootstraps and synchronizes GitHub repositories from declarative JSON configuration files.

Instead of manually configuring repositories through the GitHub UI, the tool reconciles the desired state defined in a `resources/` folder with the current state of a repository, creating, updating, or skipping resources as needed.

This repo only ships **example** resources (`resources/*.example.json`) as a starting kit. A real project's `resources/` folder — its actual labels, milestones, project board and issues — is meant to live and be versioned inside *that project's own repo*, not here. Point `RESOURCES_PATH` at it (see below).

The project follows a single principle throughout its implementation: **reconciliation**. Each service loads the desired configuration from JSON, retrieves the current state from the GitHub API, and performs only the changes required to reach the desired state. This makes the setup **idempotent**—running it multiple times produces the same result without creating duplicates.

`LabelService` serves as the reference implementation for this reconciliation pattern and provides a good starting point for understanding the project's architecture.

## Requirements

* **Python 3.10+.** [uv](https://docs.astral.sh/uv/) manages this for you — see below.
* **[uv](https://docs.astral.sh/uv/getting-started/installation/)**, to install dependencies and run the project in an isolated environment:

  ```bash
  # macOS / Linux
  curl -LsSf https://astral.sh/uv/install.sh | sh

  # Windows (PowerShell)
  powershell -c "irm https://astral.sh/uv/install.ps1 | iex"

  # or, if you already have pip/winget:
  pip install uv
  winget install astral-sh.uv
  ```

  `uv sync` (below) reads `.python-version` and installs the matching Python automatically if it's missing — no separate Python install needed.
* **A GitHub Personal Access Token** — see [docs/TOKEN_PERMISSIONS.md](docs/TOKEN_PERMISSIONS.md) for exactly which scopes/permissions you need. In short: a classic PAT with `repo` + `project` scopes if you use the Project board (`project.json`), otherwise a fine-grained PAT is enough.

## Running

```bash
uv sync
uv run python -m bootstrap init
```

`uv sync` creates an isolated `.venv` and installs the exact dependency versions locked in `uv.lock`.

Create a `.env` file in the project root (or copy `.env.example`) containing:

* `GITHUB_TOKEN` — Personal Access Token (see [Requirements](#requirements) and [docs/TOKEN_PERMISSIONS.md](docs/TOKEN_PERMISSIONS.md) for which scopes it needs).
* `GITHUB_OWNER` — GitHub organization or user.
* `GITHUB_REPO` — Repository name.
* `PROJECT_NAME` — Optional. Defaults to `"{repo} Project Board"`.
* `RESOURCES_PATH` — Path to your project's own `resources/` folder (see [Resources](#resources) below).

If `GITHUB_OWNER`, `GITHUB_REPO` or `RESOURCES_PATH` are missing, the tool prompts for them interactively — offering previously used values as suggestions — and offers to save the value to `.env` for next time. `GITHUB_TOKEN` is never prompted for (it's long and secret); if it's missing, the tool aborts with instructions. In a non-interactive session (e.g. CI), any missing value aborts immediately instead of hanging on a prompt.

Running `init` multiple times is expected and safe. If the repository is already synchronized, subsequent executions should report that no changes were necessary.

## Resources

Each project's desired state — labels, milestones, project board and issues — lives in a `resources/` folder:

```text
resources/
├── labels.json
├── milestones.json
├── project.json
└── issues/
    └── *.json
```

This repo only versions `resources/*.example.json` as a starting kit. Point `RESOURCES_PATH` (env or prompt) at your real project's `resources/` folder — which should be versioned inside that project's own repo, not here. If the folder doesn't exist yet, the tool offers to scaffold it from the examples.

Files ending in `.example.json` are always ignored during sync (so the examples never run alongside real data).

## Features

The bootstrap process currently supports:

1. **Labels** (`services/label_service.py`)

   * Synchronizes `<RESOURCES_PATH>/labels.json`
   * Creates, updates and removes labels to match the desired configuration

2. **Milestones** (`services/milestone_service.py`)

   * Synchronizes `<RESOURCES_PATH>/milestones.json`
   * Creates, updates and removes milestones
   * Returns milestone mappings for dependent services

3. **Projects v2** (`services/project_service.py`)

   * Only runs if `<RESOURCES_PATH>/project.json` exists — otherwise `init` skips this step entirely and issues are created without being added to a board (see [docs/TOKEN_PERMISSIONS.md](docs/TOKEN_PERMISSIONS.md) for what this means for token scopes)
   * Creates or reuses a Projects v2 board
   * Synchronizes description and custom fields, including single-select option name/color/description (see Known Limitations for what this can and can't safely change)
   * Links the project to the target repository
   * Prints a reminder of the views to set up manually (see Known Limitations)

4. **Issues** (`services/issue_service.py`)

   * Creates issues declared under `<RESOURCES_PATH>/issues/*.json`
   * Prevents duplicate issues by title
   * Optionally associates issues with milestones and project fields (`epic`, `sprint`, `story_points`, and `status` — matched against the project's `Status` single-select field, if declared in `project.json`)
   * Issues never land on the board without a Status: one option in `project.json` can be marked with `"default": true` (see `resources/project.example.json`); if none is marked, the **first** Status option is the default. An issue that declares no `status` gets the default, and an issue whose declared `status` doesn't match any option also falls back to it, with a warning (check for typos against `project.json`)

Issues are intentionally **never deleted or automatically closed**, since those actions represent project management decisions rather than repository configuration.

## Known Limitations

* **Project views cannot currently be automated.** GitHub's GraphQL API does not expose mutations for creating or configuring Projects v2 views (Board, Table, Roadmap, etc.). These must be configured manually after project creation — `init` prints a reminder listing the views declared under `project.json`'s optional `views` array (or a generic Board/Table/Roadmap reminder if it's absent).

* **Single-select field options (e.g. Status) are only synchronized on a project this run just created.** GitHub always assigns a brand-new id to every option on an `updateProjectV2Field` call — even to an option whose name/color/description didn't change, and regardless of whether the new name matches an old one. That id change silently blanks the value already set on any existing project item, and disables any GitHub-managed workflow (Auto-close, Item added/closed, ...) keyed to an old option id. There is no id-preserving update path in the public API. Because of this:
  * On a project created by this run — before it has any items — `init` safely replaces GitHub's default Status options (Todo/In Progress/Done) with the ones declared in `project.json` (name, color and description all take effect). This does disable the default workflows tied to those original options; `init` prints a reminder to re-enable/reconfigure them manually in *Project Settings > Workflows* if needed.
  * On a project that already existed before this run, options are **never** mutated — `init` only logs a warning listing what's missing or out of sync, for a human to update by hand in the project settings, so no item's value is put at risk.

* Issue definitions are loaded from every non-`.example.json` file inside `<RESOURCES_PATH>/issues/`, allowing large backlogs to be organized into multiple files.

## Testing

```bash
uv sync              # installs pytest from the dev dependency group
uv run pytest        # unit tests — fast, no network access
```

Unit tests live under `tests/` and exercise the reconciliation logic (option normalization, diffing, id/field mapping) against a fake `GitHubClient` — see `tests/fakes.py`.

`tests/integration/` additionally has a **live** test suite that runs against the real GitHub API, gated behind a `live` marker excluded by default:

```bash
uv run pytest -m live tests/integration
```

It requires `GITHUB_TOKEN` (classic PAT, `repo` + `project` scopes) and creates/deletes its own throwaway project (named `repo-setup-livetest-<hex8>`) under the token owner's account — it never touches the repo configured in `.env`. This is also how the option-reconciliation limitations described above were verified empirically rather than assumed.

## Logging

Every REST and GraphQL request performed by the tool is logged to:

```
logs/bootstrap.log
```

The log file is ignored by Git and provides a complete execution history for troubleshooting synchronization failures.
