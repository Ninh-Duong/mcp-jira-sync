"""The Batonworks Child Protocol v1 (batonworks docs/child-protocol.md): the envelope and the three tools only the Hub calls.

`baton_describe` returns the manifest (what each tool means), `baton_health` the settings and connection report,
`baton_fetch` the next page of a cut result. `enveloped` turns a tool's ✅/❌ text into a `CallToolResult` whose
`structuredContent` is the `batonworks.result/v1` envelope; the text is unchanged. When a tool is added, renamed or
changes kind or access, update TOOLS in the same change (batonworks checks it with scripts/check_child.py).
"""
import functools
import inspect
import json
from typing import Any, Callable, Dict, Literal, Optional

from mcp.types import CallToolResult

RESULT = "batonworks.result/v1"

# What each tool means to the Hub: kind, access, capability, entities, scope, evidence, cache and writes.
TOOLS: Dict[str, Dict[str, Any]] = {
    "jira_check_connection": {
        "kind": "check",
        "access": "read",
        "capability": "tickets.check"
    },
    "jira_list_synced": {
        "kind": "list",
        "access": "read",
        "capability": "tickets.list_synced"
    },
    "jira_sync_ticket": {
        "kind": "cache_sync",
        "access": "sync",
        "capability": "tickets.sync",
        "writes": "local_cache",
        "entities": {
            "issue_key": "issue_key"
        },
        "scope": {
            "bind": [
                "issue_key"
            ]
        }
    },
    "jira_read_ticket": {
        "kind": "read",
        "access": "read",
        "capability": "tickets.read",
        "evidence": [
            "ticket"
        ],
        "entities": {
            "issue_key": "issue_key"
        },
        "scope": {
            "bind": [
                "issue_key"
            ]
        },
        "cache": {
            "missing_error": "cache_missing",
            "sync_tool": "jira_sync_ticket"
        }
    },
    "jira_read_asset": {
        "kind": "read",
        "access": "read",
        "capability": "tickets.read_asset",
        "evidence": [
            "asset"
        ],
        "entities": {
            "issue_key": "issue_key"
        },
        "scope": {
            "bind": [
                "issue_key"
            ],
            "requires_prior": "issue_key"
        }
    }
}

# The envelope's error.kind for a ❌ reply, by the first phrase it contains; `upstream` when none fits.
ERROR_KINDS = (
    ("No access", "no_access"),
    ("not configured", "not_configured"),
    ("jira_sync_ticket first", "cache_missing"),
    ("not found", "not_found"),
    ("Invalid", "invalid_input"),
)


def error_kind(text: str) -> str:
    return next((kind for phrase, kind in ERROR_KINDS if phrase.lower() in text.lower()), "upstream")


def _result(content: list, envelope: Dict[str, Any], is_error: bool = False) -> CallToolResult:
    return CallToolResult.model_validate({"content": content, "structuredContent": envelope, "isError": is_error})


def structured(data: Dict[str, Any], is_error: bool = False) -> CallToolResult:
    """A result whose structuredContent is `data`, with the same JSON as its one text block."""
    return _result([{"type": "text", "text": json.dumps(data)}], data, is_error)


def enveloped(tool: Callable) -> Callable:
    """`tool` with its reply wrapped in the envelope: ❌ text is an error (isError), an image or resource block is ok."""
    @functools.wraps(tool)
    def wrapper(*args: Any, **kwargs: Any) -> CallToolResult:
        reply = tool(*args, **kwargs)
        if not isinstance(reply, str):
            return _result([reply], {"schema": RESULT, "status": "ok"})
        if not reply.startswith("❌"):
            return _result([{"type": "text", "text": reply}], {"schema": RESULT, "status": "ok"})
        error = {"kind": error_kind(reply), "message": reply[:2000]}
        return _result([{"type": "text", "text": reply}], {"schema": RESULT, "status": "error", "error": error}, True)

    # No return annotation, so the server infers no outputSchema for the wrapped text.
    wrapper.__signature__ = inspect.signature(tool).replace(return_annotation=inspect.Signature.empty)
    wrapper.__annotations__ = {k: v for k, v in tool.__annotations__.items() if k != "return"}
    return wrapper


def manifest(prefix: str = "") -> Dict[str, Any]:
    tools = {f"{prefix}{name}": meaning for name, meaning in TOOLS.items()}
    return {"schema": "batonworks.describe/v1", "protocol": "1.1", "domain": "tickets", "tools": tools}


def account_source(sources: Dict[str, str]) -> str:
    """Where the Jira account (base URL, email, API token) comes from: unset when any part is unset, else the token's source."""
    parts = [sources.get(key, "unset") for key in ("base_url", "email", "api_token")]
    return "unset" if "unset" in parts else parts[2]


def health(check: str, load_config: Callable, client_factory: Callable) -> Dict[str, Any]:
    """The batonworks.health/v1 report; `connection` also logs in to Jira when the account is set."""
    config = load_config()
    source = account_source(config.sources)
    upstream = "skipped"
    if check == "connection" and source != "unset":
        try:
            client_factory(config).verify_account()
            upstream = "ok"
        except Exception as exc:  # any failure is a report, never a raise
            upstream = "no_access" if getattr(exc, "status_code", None) in (401, 403) else "unreachable"
    status = "not_configured" if source == "unset" else "ok" if upstream in ("ok", "skipped") else "unreachable"
    return {"schema": "batonworks.health/v1", "status": status, "groups": {"jira_account": source}, "upstream": upstream}


def register_baton_tools(app, prefix: str, load_config: Callable, client_factory: Callable) -> None:
    """Mounts baton_describe, baton_health and baton_fetch: for batonworks only, they return no ticket data."""
    from mcp.types import ToolAnnotations

    def baton_describe() -> CallToolResult:
        """For batonworks only: the manifest that says what each tool of this server means (batonworks.describe/v1)."""
        return structured(manifest(prefix))

    def baton_health(check: Literal["config", "connection"]) -> CallToolResult:
        """For batonworks only: where the Jira account comes from (env, hub, local, unset) and, with check='connection', whether Jira accepts it.

        Args:
            check: 'config' (setting sources only, no network call) or 'connection' (also logs in to Jira).
        """
        return structured(health(check, load_config, client_factory))

    def baton_fetch(ref: str, cursor: Optional[str] = None) -> CallToolResult:
        """For batonworks only: the next page of a cut result. This server keeps no result pages, so every ref is not_found.

        Args:
            ref: The page.ref of a cut result.
            cursor: The page.next_cursor of that result.
        """
        error = {"kind": "not_found", "message": f"No result page '{ref[:64]}'"}
        return structured({"schema": RESULT, "status": "error", "error": error}, True)

    local = ToolAnnotations(readOnlyHint=True, idempotentHint=True, openWorldHint=False)
    app.add_tool(baton_describe, name=f"{prefix}baton_describe", annotations=local)
    app.add_tool(baton_health, name=f"{prefix}baton_health", annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
    app.add_tool(baton_fetch, name=f"{prefix}baton_fetch", annotations=local)
