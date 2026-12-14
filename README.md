# mcp-jira-sync

Local MCP server and CLI that lets an AI agent read a Jira Cloud ticket before it works on it: description, screenshots, change history, related issues. The local copy is **encrypted**: only someone with the key and a working Jira login can read it, through the tools or the CLI. Read-only on Jira; runs standalone or as a child of an MCP hub (`/batonworks mcp-jira-sync PROJ-123 read this ticket first`).

## Quick start

Sync includes all attachments by default, including images, PDF/Office files, text and archives, within the configured per-file size limit. Original filenames and file status remain visible in the ticket. Read images or retrieve other file bytes with jira_read_asset; binary retrieval is distinct from document text extraction. See [attachment sync](docs/ATTACHMENTS.md).

Python 3.10+ and [uv](https://docs.astral.sh/uv/getting-started/installation/). Run these commands from this clone.

```bash
uv sync --locked
uv run --locked python utils/env_check.py
uv run --locked python cli.py                 # log in once (also creates the encryption key), then sync and read tickets
```

Start the standalone stdio server with `uv run --locked python server.py`. For clients, replace `<JIRA_SYNC_PYTHON>` below with the absolute interpreter created by `uv sync`: `<JIRA_SYNC_PATH>/.venv/Scripts/python.exe` on Windows or `<JIRA_SYNC_PATH>/.venv/bin/python` on macOS/Linux.

`python -m pip install -r requirements.txt` remains available for an existing environment; it installs compatible ranges rather than the exact versions in `uv.lock`.

MCP client entry (details per client: [docs/AI_AGENT_SETUP.md](docs/AI_AGENT_SETUP.md)):

```json
{
  "mcpServers": {
    "mcp-jira-sync": {
      "command": "<JIRA_SYNC_PYTHON>",
      "args": ["<JIRA_SYNC_PATH>/server.py"]
    }
  }
}
```

## Running under batonworks

**Former name:** the hub was called `mcp-hub` until 2026-12-05, so older commits, issues, and notes use that name.

With batonworks cloned as a sibling (`../batonworks` next to this repo), register the hub in your client instead of the entry above. Setup: `../batonworks/README.md`, section "Default setup".

- The hub launches `server.py` with its own interpreter (`../batonworks/.venv/Scripts/python.exe`, macOS/Linux `../batonworks/.venv/bin/python`), `cwd` this repo. Dependencies come from `uv sync` in `batonworks`, not `pip install` here.
- Required settings for the desktop app's Config tab: `jira.base_url`, `jira.email`, `jira.api_token`, declared in this repo's `hub-requirements.json`.
- Credentials go in the `jira` block (`base_url`, `email`, `api_token`, `ai_context_key`, `max_asset_size_mb`) of `../batonworks/config/private/mcps/mcp-jira-sync.json`, passed as `CENTRAL_CONFIG_PATH` (relative to this repo). Each value comes from process env, then that `jira` block, then this repo's `.env` as the fallback, so a value left empty in the hub file (e.g. `ai_context_key`) is taken from `.env` and the CLI and the hub share the same key. `jira_check_connection` shows where each value came from (`env` / `hub` / `local` / `unset`).
- Tools are exposed as `jira__<tool>` (e.g. `jira__sync_ticket`). The hub does not forward `jira_instructions()`; agents get the hub contract `../batonworks/contracts/mcp-jira-sync/` (`rules.md`, `skills.md`) instead.

## Documentation

- [docs/USAGE.md](docs/USAGE.md): CLI, MCP tools, output, debugging
- [docs/AI_AGENT_SETUP.md](docs/AI_AGENT_SETUP.md): connect an AI client
- [docs/JIRA_ACCESS.md](docs/JIRA_ACCESS.md): token, permissions, configuration
- [docs/AI_CONTEXT_FORMAT.md](docs/AI_CONTEXT_FORMAT.md): output format and encryption contract
- [docs/PARENT_MCP_GUIDE.md](docs/PARENT_MCP_GUIDE.md): MCP hub integration
- [docs/FEATURES.md](docs/FEATURES.md): what each feature does and does not do
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): modules and data flow
- [docs/STANDARDS.md](docs/STANDARDS.md), [docs/DEPENDENCIES.md](docs/DEPENDENCIES.md), [docs/BACKLOG.md](docs/BACKLOG.md)

## Contributing (humans and AI agents)

Read [AGENTS.md](AGENTS.md) first. This repository is **public**: [docs/SECURITY.md](docs/SECURITY.md) is mandatory (no local paths, no real tenant, project, ticket, or people data, no secrets).

## Development checks

```bash
uv sync --locked
uv run --locked python utils/env_check.py
uv run --locked python -m unittest discover tests
uv run --locked python -m compileall -q cli.py server.py core utils tests
```

CI runs these checks on Windows, macOS, and Ubuntu with Python 3.10 and 3.12.
