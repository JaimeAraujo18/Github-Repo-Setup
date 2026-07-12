# GitHub Repo Setup

A Python CLI that bootstraps and synchronizes GitHub repositories from declarative JSON configuration files.

Instead of manually configuring repositories through the GitHub UI, the tool reconciles the desired state defined in a `resources/` folder with the current state of a repository, creating, updating, or skipping resources as needed.

This repo only ships **example** resources (`resources/*.example.json`) as a starting kit. A real project's `resources/` folder — its actual labels, milestones, project board and issues — is meant to live and be versioned inside *that project's own repo*, not here. Point `RESOURCES_PATH` at it (see below).

The project follows a single principle throughout its implementation: **reconciliation**. Each service loads the desired configuration from JSON, retrieves the current state from the GitHub API, and performs only the changes required to reach the desired state. This makes the setup **idempotent**—running it multiple times produces the same result without creating duplicates.

> [!WARNING]
> **Two things must still be done BY HAND after every project-board sync — GitHub's GraphQL API has no mutations for Projects v2 *views* or *workflows*, so no tool can automate them:**
>
> 1. **Edit/Create the board view** (project page → *View settings (cog icon)* → Board/project page → *New view* → Board). Only the *view* itself is manual — its columns come out correct automatically, because they are the Status options this tool just synced.
> 2. **Adjust the project workflows** (project page → *…* menu → *Workflows*). Syncing the Status options **disables GitHub's built-in workflows** (e.g. *set status when an item is closed*): they were keyed to the default options, which no longer exist after the sync.
>
> Both `init` and `demo` end by printing a loud reminder with these exact steps. See [Known Limitations](#known-limitations) for the details.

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
* `RESOURCES_PATH` — Path to your project's own `resources/` folder (see [Resources](#resources) below).

If `GITHUB_OWNER`, `GITHUB_REPO` or `RESOURCES_PATH` are missing, the tool prompts for them interactively — offering previously used values as suggestions — and offers to save the value to `.env` for next time. `GITHUB_TOKEN` is never prompted for (it's long and secret); if it's missing, the tool aborts with instructions. In a non-interactive session (e.g. CI), any missing value aborts immediately instead of hanging on a prompt.

Running `init` multiple times is expected and safe. If the repository is already synchronized, subsequent executions should report that no changes were necessary.

## Try it: the `demo` command

Want to see what the tool does **without touching any real repository**?

```bash
uv run python -m bootstrap demo
```

`demo` only needs `GITHUB_TOKEN` in `.env` (a classic PAT with `repo` + `project` — see [docs/TOKEN_PERMISSIONS.md](docs/TOKEN_PERMISSIONS.md)). It ignores `GITHUB_OWNER`/`GITHUB_REPO`/`RESOURCES_PATH` entirely and, under the token owner's account:

1. Creates a **private** repository named `repo-setup-demo` (or reuses it — the demo is idempotent, like everything else here);
2. Runs the exact same sync pipeline as `init`, fed by the example resources (`resources/*.example.json`): labels, milestones, the "Example Project" board with its custom fields, and issues placed on the board;
3. Prints links to everything it created — plus the manual-steps warning above, which applies to the demo board too.

When you're done exploring:

```bash
uv run python -m bootstrap demo --cleanup
```

This deletes the demo project and the demo repository (after an explicit confirmation). Deleting a repository requires the extra **`delete_repo`** classic scope, which is **optional and used exclusively against `repo-setup-demo`** — and only when the repo's description still carries the marker the demo wrote, so a pre-existing repo that happens to share the name is never touched. Without the scope, the cleanup deletes the project, then prints the link to delete the repo manually.

## Exporting a repo's current state

Already have labels, milestones, a project board and issues set up by hand, and want a `resources/` folder to start reconciling from? `export` reads the configured repo's current state from the GitHub API and writes it out as `labels.json`, `milestones.json`, `project.json` and `issues/exported.json`, in the same shape `init` expects — so you can review/edit the result and run `init` against it going forward.

```bash
uv run python -m bootstrap export
```

By default, `export` writes into a sibling folder next to `RESOURCES_PATH` (e.g. `RESOURCES_PATH=.github/resources` exports to `.github/resources-export`), so it never touches your real resources by accident. Two flags change where it writes:

* `--in-place` — export directly into `RESOURCES_PATH`, overwriting it.
* `--output PATH` — export into an arbitrary folder instead.

If the target folder already has any of `labels.json`/`milestones.json`/`project.json`/`issues/*.json`, `export` lists what it's about to overwrite and asks for confirmation (refused automatically in a non-interactive session, e.g. CI). Pass `--yes` to skip the confirmation.

What gets exported:

* **Labels** — every label on the repo (name, color, description).
* **Milestones** — every milestone, open or closed (title, description).
* **Project board** — the Projects v2 board linked to the repo (name, description, and its `single_select`/`number` custom fields with their options). If more than one project is linked, only the first is exported. Boards have no API-level "default option" flag, so re-running `init` against the export falls back to its own default rule (first option, or none marked) — see [Issues](#features) below.
* **Issues** — every issue, open or closed, as `issues/exported.json` (title, body, labels, milestone; plus `status`/`epic`/`sprint`/`story_points` for issues that are on the exported project board).

Nothing is deleted or modified on GitHub — `export` only performs reads.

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

This repo only versions `resources/*.example.json` as a starting kit. Point `RESOURCES_PATH` (env or prompt) at your real project's resources folder — which should be versioned inside that project's own repo, not here. If the folder doesn't exist yet, the tool offers to scaffold it from the examples.

We **recommend keeping it at `.github/resources/`** inside your project — it's a conventional place for repo metadata and keeps the desired state versioned right next to the code it configures. But nothing depends on that: any folder works, as long as `RESOURCES_PATH` points at it.

For a full, real-world example, this repo **dogfoods itself**: [`.github/resources/`](.github/resources/) holds the labels, milestones, board and issues used to manage this project's own development. Point `RESOURCES_PATH` at it to see the tool set up its own repo.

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
   * If `project.json` declares no `Status` field, the example one (📥 Product Backlog → ✅ Done) is injected automatically, so the board always comes out with usable columns
   * Links the project to the target repository
   * Ends with a prominent reminder of the two manual steps — creating the views and re-creating the workflows (see the warning at the top and Known Limitations)

4. **Issues** (`services/issue_service.py`)

   * Creates issues declared under `<RESOURCES_PATH>/issues/*.json`
   * Prevents duplicate issues by title
   * Optionally associates issues with milestones and project fields (`epic`, `sprint`, `story_points`, and `status` — matched against the project's `Status` single-select field, if declared in `project.json`)
   * Issues never land on the board without a Status: one option in `project.json` can be marked with `"default": true` (see `resources/project.example.json`); if none is marked, the **first** Status option is the default. An issue that declares no `status` gets the default, and an issue whose declared `status` doesn't match any option also falls back to it, with a warning (check for typos against `project.json`)

Issues are intentionally **never deleted or automatically closed**, since those actions represent project management decisions rather than repository configuration.

## Known Limitations

* **Project views cannot currently be automated.** GitHub's GraphQL API does not expose mutations for creating or configuring Projects v2 views (Board, Table, Roadmap, etc.). These must be configured manually after project creation — `init` ends with a prominent reminder listing the views declared under `project.json`'s optional `views` array (or a generic Board reminder if it's absent). Only the view itself is manual: the board's columns are the Status options, which the tool does sync.

* **Project workflows cannot be automated either — and syncing Status options disables them.** The API has no mutations for GitHub's built-in project workflows (*Item closed → set status*, *Auto-add*, ...), and each workflow is keyed to a specific Status **option id**. Since syncing the options replaces those ids (see the next bullet), the built-in workflows tied to the old options are silently disabled and must be re-created by hand in *project page → … menu → Workflows*. The end-of-sync reminder calls this out whenever options were replaced.

* **Single-select field options (e.g. Status) are only synchronized on a project this run just created.** GitHub always assigns a brand-new id to every option on an `updateProjectV2Field` call — even to an option whose name/color/description didn't change, and regardless of whether the new name matches an old one. That id change silently blanks the value already set on any existing project item, and disables any GitHub-managed workflow (Auto-close, Item added/closed, ...) keyed to an old option id. There is no id-preserving update path in the public API. Because of this:
  * On a project created by this run — before it has any items — `init` safely replaces GitHub's default Status options (Todo/In Progress/Done) with the ones declared in `project.json` (name, color and description all take effect). This does disable the default workflows tied to those original options; `init` prints a reminder to re-enable/reconfigure them manually in *Project Settings > Workflows* if needed.
  * On a project that already existed before this run, options are **never** mutated — `init` only logs a warning listing what's missing or out of sync, for a human to update by hand in the project settings, so no item's value is put at risk.

* Issue definitions are loaded from every non-`.example.json` file inside `<RESOURCES_PATH>/issues/`, allowing large backlogs to be organized into multiple files.

## Testing

```bash
uv sync              # installs pytest and pyright from the dev dependency group
uv run pytest        # unit tests — fast, no network access
uv run pyright       # strict static type check (see pyrightconfig.json)
```

Unit tests live under `tests/` and exercise the reconciliation logic (option normalization, diffing, id/field mapping) against a fake `GitHubClient` — see `tests/fakes.py`.

The codebase is typed under pyright's `strict` mode — any new code should pass `uv run pyright` with no errors.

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
