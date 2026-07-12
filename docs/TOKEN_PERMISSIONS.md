# Token permissions

`GITHUB_TOKEN` is sent as a `Bearer` token on every REST and GraphQL request (`core/github_client.py`). Which type of Personal Access Token (PAT) you need depends on whether your `RESOURCES_PATH` has a `project.json` file.

## If you don't have a `project.json` (no Project board)

`init` skips `ProjectService` entirely and never touches the Projects v2 GraphQL API. A **fine-grained PAT** is enough, with:

* **Repository permissions**
  * `Contents: Read-only`
  * `Issues: Read and write` — covers issues, labels and milestones (all managed under this permission by fine-grained PATs)
  * `Metadata: Read-only` — required automatically on every fine-grained PAT

## If you have a `project.json` (using the Project board)

You **must use a classic PAT** with the `repo` and `project` scopes. **Fine-grained PATs cannot create or update Projects v2 boards** — the `createProjectV2` mutation (and the other Projects v2 mutations below) isn't accessible through them, regardless of which permissions you grant. There is currently no fine-grained alternative for this part of the tool.

* **Classic PAT scopes**
  * `repo` — labels, milestones, issues (`/repos/{owner}/{repo}/...`)
  * `project` — Projects v2 GraphQL mutations: `createProjectV2`, `updateProjectV2`, `linkProjectV2ToRepository`, `createProjectV2Field`, `updateProjectV2Field`, `addProjectV2ItemById`, `updateProjectV2ItemFieldValue`

The live integration test suite (`tests/integration/`, opt-in via `-m live` — see [README](../README.md#testing)) additionally uses `deleteProjectV2` and `addProjectV2DraftIssue` to create and clean up its own throwaway project. Neither is used by `init` itself.

## The `demo` command

`demo` runs the full pipeline (including the Projects v2 board), so it needs the same **classic PAT with `repo` + `project`** as an `init` with a `project.json`. Creating the demo repository (`POST /user/repos`) is covered by `repo`.

`demo --cleanup` deletes the demo project (`deleteProjectV2`, covered by `project`) and the demo repository (`DELETE /repos/{owner}/repo-setup-demo`), which requires the extra **`delete_repo`** classic scope:

* `delete_repo` is **optional** — without it, the cleanup still deletes the project and prints the link to delete the repo manually.
* It is used **exclusively against the fixed-name `repo-setup-demo` repository** under the token owner's account — never against the repo configured in `.env` — and only when the repo's description still carries the marker the demo wrote, so a pre-existing repo that happens to share the name is never deleted.

## Reference: operation → permission

| Operation | Endpoint / mutation | Service | Requires |
|---|---|---|---|
| List/create/update/delete labels | `GET/POST/PATCH/DELETE /repos/{o}/{r}/labels` | `LabelService` | `repo` (classic) or `Issues: Read and write` (fine-grained) |
| List/create/update/delete milestones | `GET/POST/PATCH/DELETE /repos/{o}/{r}/milestones` | `MilestoneService` | `repo` (classic) or `Issues: Read and write` (fine-grained) |
| List/create issues | `GET/POST /repos/{o}/{r}/issues` | `IssueService` | `repo` (classic) or `Issues: Read and write` (fine-grained) |
| Fetch repo (link project) | `GET /repos/{o}/{r}` | `ProjectService` | `repo` (classic) or `Contents: Read-only` (fine-grained) |
| Create/update/link the Project board, create/update fields | `createProjectV2`, `updateProjectV2`, `linkProjectV2ToRepository`, `createProjectV2Field`, `updateProjectV2Field` | `ProjectService` | `project` (classic **only**) |
| Add issue to board, set field values | `addProjectV2ItemById`, `updateProjectV2ItemFieldValue` | `IssueService` | `project` (classic **only**) |
| Create the demo repo (`demo`) | `POST /user/repos` | `commands/demo.py` | `repo` (classic) |
| Delete the demo project (`demo --cleanup`) | `deleteProjectV2` | `commands/demo.py` | `project` (classic **only**) |
| Delete the demo repo (`demo --cleanup`) | `DELETE /repos/{o}/repo-setup-demo` | `commands/demo.py` | `delete_repo` (classic, optional) |

See [.env.example](../.env.example) for where `GITHUB_TOKEN` is configured, and the [Features](../README.md#features) section of the README for what each service does.
