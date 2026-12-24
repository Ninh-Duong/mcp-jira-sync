# Features (the spec)

This is the list of what the project does, and **does not** do. An agent adding behavior must first add or extend a block here (see [AGENTS.md §2](../AGENTS.md#2-how-to-add-a-feature-in-this-order)). Anything not listed is out of scope until it is written down here.

**Product goal (one line)**: let an AI agent read the full, current context of one Jira ticket (requirements, images, history, relations) before it works on it, with **read-only** access to Jira and an **encrypted** local cache that only a logged-in user can open.

Typical use, through batonworks: `/batonworks mcp-jira-sync PROJ-123 read this ticket first, then we discuss the feature`. The agent reads the cached ticket (F8), syncs it (F1) only when it is missing, stale, or the user asks (an unchanged ticket costs one small request, F9), lists every use case, and waits.

**Global non-goals**:
- No writes to Jira (no comments, transitions, field edits).
- No search, JQL, or bulk sync of many tickets.
- No database, vector store, or embeddings: plain files only.
- No Jira Server/Data Center specifics: Jira Cloud REST v3 is the target.
- No OAuth flow: Basic auth with an Atlassian API token (classic or scoped).

---

## F1. Sync one ticket

| | |
|---|---|
| Entry points | MCP `jira_sync_ticket(issue_key, force=false)` · CLI menu `[1]` |
| Core | `SyncService.sync` ([core/sync_service.py](../core/sync_service.py)) |
| Output | [AI_CONTEXT_FORMAT.md](AI_CONTEXT_FORMAT.md) |
| Tests | `TestSyncServiceWithMock.test_full_sync_flow`, `test_sync_key_from_url`, `test_sync_refuses_without_access`, `TestContracts.test_issue_key_extraction`, `test_frontmatter_is_valid_and_complete` |

Behavior rules:
1. Input is a bare key (`PROJ-123`, `my_proj-1`, case-insensitive) or a URL containing `/browse/KEY` or `selectedIssue=KEY`. Anything else returns `success=False` with no Jira call. A hostname such as `team-2.atlassian.net` is never taken for a key.
2. Unconfigured credentials return `success=False` with a message to log in. Nothing is written.
3. The access gate (F7) runs first; when it refuses, the message starts with `No access:` and nothing is fetched or written.
4. One `GET /rest/api/3/issue/{key}?expand=changelog,names` (with endpoint fallback, see [ARCHITECTURE.md](ARCHITECTURE.md#3-jira-access-strategy)), unless the ticket is already cached and unchanged (F9).
5. All attachments download **into memory** and are written encrypted to assets/<file>.enc, within the configured size limit. Same-id/size files are reused; original names, MIME, size and unavailable status are listed (F10).
6. Description ADF → Markdown; `ticket.md.enc` and `history.md.enc` are fully rewritten (same Jira state gives the same plaintext; the ciphertext differs each time).
7. The encrypted catalog is updated. Plaintext files left by older versions (`ticket.md`, `history.md`, unencrypted assets, `catalog.json`, `INDEX.md`) are deleted.
8. Errors never raise out of `sync()`: `JiraApiError` / `NoAccessError` → its message (404 not found / 403 forbidden / 401 auth / `No access:`); anything else → `Unexpected error: ...`, with the stack trace in `logs/app.log`.
9. The MCP reply holds image and attachment counts, reused counts and an explicit warning when any attachment is unavailable, not file paths.

Non-goals: no document text extraction, comments, worklogs or custom-field mapping (only the fields in the frontmatter table).

## F2. Asset purge on re-sync

| | |
|---|---|
| Entry points | part of F1 |
| Tests | `TestSyncServiceWithMock.test_sync_purges_obsolete_assets` |

Rules: after downloading, delete every file in `tickets/<KEY>/assets/` whose name is not `<current image attachment>.enc` (this also removes plaintext images from older versions); remove the folder if it is empty. Outside `assets/`, only the legacy plaintext files of F1 rule 7 are deleted.

Non-goals: no purge of whole ticket folders or catalog entries for tickets deleted in Jira.

## F3. List synced tickets

| | |
|---|---|
| Entry points | MCP `jira_list_synced()` · CLI menu `[2]` |
| Core | `list_indexed_tickets(fernet)` ([core/indexer.py](../core/indexer.py)) |
| Tests | `TestSyncServiceWithMock.test_full_sync_flow`, `TestReadTools.test_reads_refused_without_access` |

Rules: passes the access gate (F7, one Jira call), then decrypts `catalog.json.enc`; sorted by `jira_updated_at` desc. Each line: key, summary, status, assignee, `synced_at`. No file paths.

Non-goals: no filtering or search parameters until an agent needs them (then add them here first).

## F4. Account login, check, and switch

| | |
|---|---|
| Entry points | CLI at start (required before the menu) and menu `[3]` · MCP `jira_check_connection()` (check only) |
| Core | `JiraClient.verify_account`, `check_permissions`, `save_config` |
| Tests | `TestContracts.test_config_priority_env_then_dotenv_then_central`, `test_config_sources_per_field`, `test_relative_central_path_resolves_against_base_dir`, `test_missing_central_file_warns_and_falls_back_to_dotenv`, `test_check_connection_reports_sources`, `test_save_config_keeps_other_env_lines` |

Rules:
1. The CLI prints the required permissions and scopes ([JIRA_ACCESS.md](JIRA_ACCESS.md)), asks for URL, email, and token (Enter keeps the saved value), verifies, audits `BROWSE_PROJECTS`, then saves to `.env`, keeping every other line in it. When no source has a `JIRA_AI_CONTEXT_KEY` yet, it also writes a new one (F7); an existing key is never replaced, so switching account keeps old data readable.
2. A missing `BROWSE_PROJECTS` is a **warning** with a y/n prompt, not a block (the global check can be false while one project still grants access).
3. The MCP tool never asks for or saves credentials; it tells the agent to have the user run `python cli.py` (standalone; under batonworks fix the `jira` block in the Hub private config).
4. Credential priority, per value: process env > `.env` > central JSON (`CENTRAL_CONFIG_PATH`, relative to the repo root) > default; empty = unset. A missing or broken central file is a logged warning, then `.env` is used.
5. The CLI start-up check and `jira_check_connection` (success text still starts with `✅`) report each value's source, `env` | `hub` | `local` | `unset`: names only, never values or the central file path.

Non-goals: no multi-account switching inside the MCP server, no keychain storage.

## F5. MCP server (standalone and mountable)

| | |
|---|---|
| Entry points | `python server.py` · CLI menu `[4]` · `mcp-jira-sync` script · `register_jira_tools(app, prefix)` |
| Tests | `TestContracts.test_tools_mount_with_prefix` |

Rules: stdio transport; sends `jira_instructions()` on connect; 5 tools with annotations, plus the 3 batonworks tools of F11 ([AGENTS.md §4](../AGENTS.md#4-mcp-tools-reference)); importing `server` has no side effects besides logger setup; nothing is written to stdout except JSON-RPC. Works with mcp 1.x (`FastMCP`) and 2.x (`MCPServer`).

Non-goals: no HTTP/SSE transport, no MCP resources or prompts. The `/batonworks mcp-jira-sync <task>` command is the hub's prompt (it loads the hub's `contracts/mcp-jira-sync/` (`rules.md`, `skills.md`)), so this server needs none.

## F6. Pre-flight environment check

| | |
|---|---|
| Entry points | `python utils/env_check.py` · automatically when running `cli.py` or `server.py` as a script |
| Core | `verify_environment` ([utils/env_check.py](../utils/env_check.py)) |

Rules: Python ≥ 3.10 and `mcp`, `httpx`, `dotenv`, `cryptography` importable; on failure, print the fix (`pip install -r requirements.txt`) to **stderr** and exit 1.

## F7. Encrypted `.ai-context/` and the access gate

| | |
|---|---|
| Entry points | every write (F1) and read (F3, F8, CLI `[5]`) |
| Core | `unlock`, `write_encrypted`, `read_encrypted`, `NoAccessError` ([core/vault.py](../core/vault.py)), the only module that uses the cipher |
| Format | [AI_CONTEXT_FORMAT.md](AI_CONTEXT_FORMAT.md) |
| Tests | `TestSyncServiceWithMock.test_full_sync_flow` (nothing readable on disk), `test_sync_refuses_without_access`, `test_sync_purges_obsolete_assets`, `TestReadTools.test_reads_refused_without_access`, `TestAccessCache`, `TestContracts.test_save_config_keeps_other_env_lines` |

Purpose: someone who opens the repository or the `.ai-context/` folder sees only ciphertext. Ticket content is readable only through this server's tools or the CLI, by a user whose Jira login works right now.

Rules:
1. Every file under `.ai-context/` is a Fernet token (`cryptography`: AES-128-CBC + HMAC-SHA256, authenticated) named `<name>.enc`. Plaintext never touches the disk: images are encrypted from memory.
2. The key is `JIRA_AI_CONTEXT_KEY` (process env > `.env` > central JSON `ai_context_key`, the same priority as the token). The CLI writes one at the first login. The server never writes it: under a hub it comes from `.env` when filled, else from the hub's `ai_context_key` (so the CLI and the hub share one key); with `PYTHON_DOTENV_DISABLED=1` it must be injected.
3. The gate `unlock(config)` passes only when the key is set and valid **and** `verify_account()` succeeds. It runs on every sync, read, and list call. A successful login check is reused for `ACCESS_TTL_SECONDS` (60 s) per process and account (site + email + token, kept only as a SHA-256 fingerprint); the key is checked every time, and a failed check is never cached. So a revoked token can still read for up to 60 s.
4. A refusal, or a file that fails to decrypt (wrong key, edited file), gives a message starting with `No access:`. Agents are told to stop and send the user to `python cli.py` (standalone; under batonworks fix the `jira` block in the Hub private config).
5. The key and decrypted content are never logged. The log records only the error type of a failed access check.

Non-goals: no per-user or per-project keys (one key per `.ai-context/`; share it with teammates who should read the same folder), no key rotation (a lost or changed key means deleting `.ai-context/` and syncing again), no hidden file or folder names (ticket keys and image names stay visible), no migration of old plaintext folders (re-sync or delete them).

## F8. Read a synced ticket

| | |
|---|---|
| Entry points | MCP `jira_read_ticket(issue_key)`, `jira_read_asset(issue_key, filename)` · CLI menu `[5]` (prints `ticket.md`) |
| Core | `read_synced_file(issue_key, name, fernet)` ([core/sync_service.py](../core/sync_service.py)) |
| Tests | `TestReadTools` |

Purpose: the agent gets the ticket's text and screenshots in its context, so it misses no use case and the user does not have to retell it.

Rules:
1. Both tools pass the gate (F7) first.
2. `jira_read_ticket` returns `✅ <KEY>: ...` then the decrypted `ticket.md`, a `---` line, and `history.md`.
3. jira_read_asset returns an image block for IMAGE_MIME_TYPES, or a binary embedded resource for other cached files. MIME comes from the encrypted manifest; legacy images use their extension. It accepts the cached filename listed in ticket.md, with or without assets/. A file not marked cached is refused. Document text extraction is a client concern (F10).
4. A name that resolves outside `tickets/<KEY>/` is refused. A ticket that was never synced returns `❌ ... Call jira_sync_ticket first.`
5. Reading never calls Jira for ticket data (only the gate's `/myself`, at most once a minute); call `jira_sync_ticket` to refresh.

Non-goals: no paging/search inside a ticket, automatic sync on read, document conversion or archive extraction.

## F10. Complete attachment sync

Purpose, behavior, non-goals and tests: [Complete attachment sync](ATTACHMENTS.md). This extends F1/F8/F9: all attachment types are synced by default, with explicit completeness and safe read access.

## F9. Incremental sync (skip what did not change)

| | |
|---|---|
| Entry points | part of F1: MCP `jira_sync_ticket(issue_key, force=false)` · CLI menu `[1]` (never forced) |
| Core | SyncService._unchanged_result, sync_attachments ([core/attachments.py](../core/attachments.py)), JiraClient.get_issue_updated, get_indexed_ticket ([core/indexer.py](../core/indexer.py)) |
| Tests | `TestSyncSkipWhenUnchanged`, `TestAttachmentReuse`, `TestCloudIdCache`, `TestContracts.test_tools_mount_with_prefix` |

Purpose: an agent that syncs a ticket it already has costs Jira one small request, not a full fetch and every image again.

Rules:
1. When the ticket has a catalog entry with `jira_updated_at`, both `ticket.md.enc` and `history.md.enc` exist, the attachment manifest is current and complete with every cached file present, and `force` is false: one `GET /rest/api/3/issue/{key}?fields=updated` (same endpoint fallback and errors as F1). If it equals `jira_updated_at`, the sync returns success with `unchanged=True` and writes nothing (not even `synced_at`). The MCP reply starts `✅ Ticket <KEY> is up to date` and keeps the `- Images: <n>` and `Next:` lines.
2. Otherwise (not cached, legacy attachment schema, any cached file missing, incomplete attachments, a different updated, or force=true) the full sync of F1 runs. The fast path also requires a complete current attachment manifest; see F10.
3. In a full sync any attachment is reused when its catalog assets identity (id/size) and encrypted file match. A new id/size, missing file or missing Jira id means a download. force does not change this rule.
4. `JiraClient` resolves the `cloudId` (`/_edge/tenant_info`) once per process and site; a failed lookup is tried again on the next construction.

Non-goals: no content hashing of images (Jira gives a new attachment id for a new upload), no background or scheduled refresh, no `synced_at` update on an unchanged check.

## F12. Ticket review data (format 2)

| | |
|---|---|
| Entry points | part of F1 and F8 |
| Core | `ticket_details`, `field_text`, `_description_diff` ([core/sync_service.py](../core/sync_service.py)), `JiraClient.search_children` |
| Tests | `TestTicketReviewData` |

Purpose: a reviewer reads what decides the requirement, not only the first description. Comments often change a rule, a description edit changes acceptance criteria, and a linked or sibling issue may conflict with this one.

Rules:
1. A full sync writes the comments (newest first, the newest page read again when the issue read returned only part), fix and affects versions, components, due date, resolution, sprint, the environment and every non-empty custom field, the linked issues' status, the parent's other issues and a diff of each description edit, all bounded, with the sync time ([AI_CONTEXT_FORMAT.md](AI_CONTEXT_FORMAT.md) section 3.2 and 4). Missing data is said, never shown as empty: comments Jira did not return are `unavailable`, and a cut list says that more exist.
2. The parent search is one bounded `GET /rest/api/3/search/jql`; only validated issue keys reach the query. A failure or a missing permission writes `unavailable`, the sync still succeeds, and the next sync is a full one.
3. The catalog records `format_version`. A ticket cached in an older format is not up to date for F9, and `jira_read_ticket` asks for a sync (`cache_missing` for batonworks), which renders it again and reuses unchanged attachments.

Non-goals: no comment threads or reactions, no search beyond the parent's issues, no writes to Jira.

## F11. Batonworks child protocol

| | |
|---|---|
| Entry points | `baton.py`: `register_baton_tools` (called by `register_jira_tools`), `enveloped`, `TOOLS` |
| Tests | `TestBatonProtocol` |

Purpose: batonworks connects this server with no Hub code of its own ([Batonworks Child Protocol v1](../../batonworks/docs/child-protocol.md)).

Rules:
1. `baton_describe` returns the manifest `TOOLS`: what each tool means (kind, access, capability, entities, scope, evidence, cache), under protocol `1.1`. `access` is the group the user switches on or off in batonworks: `sync` for `jira_sync_ticket`, `read` for every other tool. `jira_read_ticket` declares `cache.sync_tool: jira_sync_ticket`, so the Hub syncs a ticket that is not cached yet and reads it again.
2. `baton_health` (`check`: `config` or `connection`) returns the source of the `jira_account` group (base URL, email, API token: `unset` when any is unset, else the token's source), which matches the `id` in `hub-requirements.json`; `connection` also logs in to Jira (`upstream`: `ok`, `no_access` on 401/403, `unreachable`). Names only, never values.
3. `baton_fetch` answers `not_found`: this server keeps no result pages.
4. Every tool's reply keeps its text and gains `structuredContent` `{"schema": "batonworks.result/v1", "status": "ok"}`; a `❌` reply is `status: "error"` with `error.kind` (`no_access`, `not_configured`, `cache_missing` for a ticket that is not synced, `not_found`, `invalid_input`, else `upstream`) and `isError: true`. No tool declares an `outputSchema`.

Non-goals: no result paging; the three tools return no ticket data. A new or renamed tool, or one whose kind or access changes, updates `TOOLS` in the same change; batonworks checks it with `uv run python scripts/check_child.py mcp-jira-sync`.
