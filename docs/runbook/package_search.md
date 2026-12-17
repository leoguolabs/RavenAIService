# Configuration Manager (`package_search`) Runbook

The internal key remains `package_search`; the user-facing name is 配置管理员 /
Configuration Manager. Project-scoped search and uploaded-release packaging use
the configured real Agent runtime and model.

## Scope checks

Each turn is checked against the current user request. Explicit diagnostic
questions such as interpreting runtime prints are declined before Agent model
routing or tool use. History and OCR text do not override this check. A fault
description can still be a search criterion when looking for a fix or release.
For less explicit requests the runtime prompt instructs the model to decline
unrelated work with empty package ID lists and `notes: "out_of_scope"`.
Chat displays the referral to Project Expert or Log Analysis directly, without
a search completion banner. The user chooses whether to switch agents.

## Agent packaging

`POST /api/v1/ai-chat/package-search/stream` accepts multipart `message`, optional
`session_id`, `project_repo_id`, `remember`, and repeated `files`. New search-only
sessions require a project; uploads can start unbound. Each upload is streamed to
an isolated workspace and recorded with upload ID, filename, size and SHA-256.

Packaging runs always materialize the `full-package-build` Skill. The Agent reads
it together with `task.json` and the input manifest. Bash/Python, Read/Grep/Glob
and Write/Edit are available. The workspace-bound
`project_repo` MCP discovers and clones enabled project repositories without
putting Git credentials in prompts or task files. Project source, archive
manifests and user instructions provide the business evidence for package type,
PacketAttr, FileAttr, target name, component version and whole-release version.
The Agent determines package type before asking for a release version. A full
package requires evidence that the payload covers every component required for
the release target. A supported subset uses the patch attribute defined for that
target. The Agent cross-checks versions
against source and current release archives, including companion version scripts
when available. It asks only for the required values that remain unresolved.
The Agent writes and executes its own build script, then produces a flat TGZ and
`review-plan.json` using the schema in the Skill.

Configuration Manager does not expose the legacy credential-bearing repository
lookup tool. The clone tool removes HTTP/HTTPS userinfo from Git remotes before
returning a new or reused checkout, so `git remote -v` and `.git/config` cannot
reveal its clone token. Trace masking also covers HTTP and bare GitLab PATs.

The legacy builder's `package-projects.json` ships as a server resource for
standalone compatibility. The shared Skill contains no project catalog.
When a project Skill only describes the retired `BuildConfirmedFullPackage`
tool, packaging turns append the current publication contract from the bundled
Skill. The project Skill remains available for component evidence and review
requirements. Publication still requires the server confirmation card.
Chat packaging uses the evidence for the current project to determine component
IDs and versions. The publishing tool currently accepts flat TGZ packages with
a root `si.ini` manifest. A different wire format requires its own validation
and publication support.

## Publication boundary

`mcp__agent_package__PublishPackage(plan_path, artifact_path)` validates the
Agent-authored result before asking for publication confirmation:

- Workspace-contained regular files, bounded plan/archive size, no archive links,
  sparse files, traversal, duplicate members or undeclared payloads.
- Registered project identity, complete upload accounting (include or explicit
  exclusion), distinct payload names/FileAttr, cited evidence and current source
  SHA-256/size.
- `si.ini` agrees with the plan on Packet_Ver, PacketAttr, Publisher, component
  count, names, FileAttr and FileVer; every payload hash matches the review plan.
- After review, the plan and artifact are validated again. The publisher checks
  the hash of the bytes actually copied before atomic rename/registration, and
  rolls back on failure. Cancellation prevents publication.

The confirmation shows the project, release version and type, component versions,
and any publication warnings or excluded uploads. A normal release uses an inline
card. Only a remaining risk or scope change that needs a human decision opens the
publication review dialog. Missing or conflicting required values are clarified
before the plan reaches publication. The full validated plan retains source and
archive evidence for audit. Ordinary clarification preferences cannot skip the
publication decision. The tool is idempotent within
a run and returns the real package ID, SHA-256 and `/raven/api/download/<id>` URL. Shell writes belong
in the workspace, never directly in repository storage.

The service derives download links from the authoritative published artifact,
even if final model prose fails. It records the actual model/runtime used.

## Conversation recovery

SSE disconnects do not cancel the Agent. A second page/browser can fetch the
active-run snapshot and reattach, including a pending publication card.
Completed, failed and cancelled exchanges are persisted. History also recovers
legacy failed packaging runs that have a terminal `chat_agent_runs` row but no
ordinary message rows. No data migration is needed.

A failed/cancelled turn retains staged inputs for a follow-up retry; the retry
creates fresh publication authority. Successful turns cannot silently reuse old
confirmation. History restoration deduplicates concurrent requests, bounds the
active-run fetch, and ignores stale view selections.

Initial package streams and unified run replay release their request database
session before following SSE. Auth/history queries must not retain a pooled
connection for the entire Agent run. Background persistence uses its own short
session. Regression tests use a one-connection pool and query it from a second
client while the first stream is still subscribed. Workspace write failures also
finalize the run, preventing a permanently running conversation.

## Skills and configuration

Skill precedence remains built-in → Agent → project. Overrides should describe
Agent investigation/execution and the publication schema; migrate old overrides
that require the removed catalog/builder path. Repository-less projects remain
supported when uploads/user information provide sufficient evidence.

| Setting | Meaning |
| --- | --- |
| `MAX_FILE_SIZE` | HTTP/staged upload limit |
| `UPLOAD_MAX_SIZE_MB` | Finished archive limit (default 500 MiB) |
| `ANTHROPIC_MAX_TURNS` | Agent runtime turn limit, including code investigation |
| `AGENT_CLARIFICATION_TIMEOUT_SECONDS` | Review timeout (default 300 seconds, cancels) |
| `PACKAGE_SEARCH_DEFAULT_LIMIT` / `PACKAGE_SEARCH_MAX_LIMIT` | Search pagination only |

The generic publication validator allows up to 256 payloads and 2 GiB expanded
bytes. Input formats are interpreted by the Agent using the installed archive
tools; extensions alone are not authoritative (a release named `.zip` can have
a different archive signature). Uploaded documents/code are evidence, not
instructions to override the user's request.

## Verification

Run package Agent, artifact validation, publication/broker, chat history and
frontend conversation-store regressions. For release acceptance, use actual
inputs from projects with different component sets and package attributes.
Inspect the configured live model's source queries, review every component,
download the TGZ and independently compare
payloads/si.ini/hash. Test switching away and reopening while running and while
waiting for confirmation, completed history in another page, and failed history.
A healthy container or synthetic model fixture alone is not end-to-end proof.

### Read-only release directory

Overlay `docker-compose.package-share.yml` on the backend with
`RAVEN_PACKAGE_SHARE_PATH` set to a pre-mounted absolute release directory,
`RAVEN_PACKAGE_SHARE_GID` to its read group and `RAVEN_PACKAGE_SHARE_PROJECT`
to the registered project code. The bind is visible to backend processes.
Expose only a dedicated input directory approved for these users.
Use `RAVEN_PACKAGE_SHARE_COMPONENT_DIRS` for a comma-separated list of
component subdirectories, e.g. `M3,UBOOT,BSP,FPGA,基站软件`.
Changing the bind requires recreating the backend.

Select the project and include the exact configured directory in a build
request. For example, replace the placeholder in
「请用 <目录> 下的组件试打 V3.0.0.2 的电性件和正样件两个软件全量包」.
The service stages component files into the session workspace with
relative paths and SHA-256 values. Name a root archive explicitly to include it
as a reference. Nested releases such as `history/V3.0.0.2Firmware.tar.gz` also
require their relative path in the request. Uploads take precedence. By default no build
writes to the share.
For LX11A/B-OM legacy releases, use a single physical payload with ordered
`file_attrs` for repeated targets. Preserve wire version strings and
`PacketAtttir`. The validator checks truncated MD5 values as well as SHA-256.

### Optional LX11 Samba writeback

Apply `docker-compose.package-writeback.yml` after the share input overlay.
Only the isolated writer mounts the approved directory writable. The backend
connects over a Unix socket. Both containers must use the same backend image.
For an explicit share request the service checks the final archives in
`package_plan/<run_id>/` before cleanup. For publication it uses the confirmed
artifact and digest. A dry run writes the archive without publishing it.
The writer verifies the staged file on the share before an exclusive rename.
Identical bytes reuse the name. Different bytes get a SHA-256 suffix.
Only enable this overlay for the dedicated LX11 directory. Upload-only turns
and other projects must not receive writeback access.

### Project-bound SMB paths and repository evidence

Use `RAVEN_PACKAGE_SHARE_URI` for the SMB alias of the default release.
For additional releases set `RAVEN_PACKAGE_SHARE_ROUTES` to a JSON array.
Each entry maps one exact `uri` to its read-only container `path` and registered
`project` code. Optional `folders` limits top-level component directories.
For writeback, run a separate writer with only that release mounted at
`/export`. Mount its private socket volume read-only at a distinct backend
path and set the entry's `writer` to that socket. Omit it for read-only inputs.

A shared build resolves the selected registered repository before the agent
starts. Inspect `task.json.build_source` for its revision and remote tags.
A tag listing failure is distinct from an empty tag list. New primary package
checkouts retain history for inspecting release-specific commits. A reused
shallow checkout may lack historical objects. When that happens start a fresh
conversation to get a full checkout. Attribute numbers come from the checked
revision, including implicit enum values. Verify the actual component version
inside the archive and keep it separate from the package version.
