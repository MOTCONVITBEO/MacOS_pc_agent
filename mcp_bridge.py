"""MCP Client Bridge: connects to stdio MCP servers and converts schemas for google-genai."""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import threading
from contextlib import AsyncExitStack
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from google.genai import types
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

JSON_TYPE_MAP: dict[str, types.Type] = {
    "string": types.Type.STRING,
    "integer": types.Type.INTEGER,
    "number": types.Type.NUMBER,
    "boolean": types.Type.BOOLEAN,
    "array": types.Type.ARRAY,
    "object": types.Type.OBJECT,
}


@dataclass(frozen=True)
class MCPToolBinding:
    """Maps a Gemini-safe function name back to its origin MCP server and tool."""

    gemini_name: str
    server_name: str
    original_name: str
    declaration: types.FunctionDeclaration


def _is_mcp_tool_enabled(tool_name: str, server_cfg: dict[str, Any]) -> bool:
    """Filter MCP tools using optional allowlist/denylist fields in mcp_servers.json."""
    included = server_cfg.get("included_tools")
    if included is None:
        included = server_cfg.get("allowed_tools")
    if isinstance(included, list) and included:
        allowed_set = {str(name).strip() for name in included if str(name).strip()}
        if tool_name not in allowed_set:
            return False

    excluded = server_cfg.get("excluded_tools")
    if excluded is None:
        excluded = server_cfg.get("disabled_tools")
    if isinstance(excluded, list) and excluded:
        denied_set = {str(name).strip() for name in excluded if str(name).strip()}
        if tool_name in denied_set:
            return False
    return True


def _sanitize_tool_name(raw_name: str) -> str:
    """Sanitize a tool name to satisfy Gemini function declaration constraints."""
    cleaned = re.sub(r"[^a-zA-Z0-9_.-]", "_", raw_name)
    if not cleaned or not re.match(r"^[a-zA-Z_]", cleaned):
        cleaned = f"mcp_{cleaned}"
    return cleaned[:64]


def _resolve_ref(schema: dict[str, Any], root_defs: dict[str, Any]) -> dict[str, Any]:
    """Resolve a local JSON Schema $ref against $defs or definitions if present."""
    ref = schema.get("$ref")
    if not isinstance(ref, str):
        return schema

    for prefix in ("#/$defs/", "#/definitions/"):
        if ref.startswith(prefix):
            def_name = ref[len(prefix):]
            target = root_defs.get(def_name)
            if isinstance(target, dict):
                merged = dict(target)
                for key, value in schema.items():
                    if key != "$ref":
                        merged[key] = value
                return merged
    return schema


def json_schema_to_gemini_schema(
    schema: dict[str, Any] | None,
    root_defs: dict[str, Any] | None = None,
    is_root: bool = True,
) -> types.Schema | None:
    """Convert an MCP JSON Schema dict into a google.genai.types.Schema object."""
    if not schema or not isinstance(schema, dict):
        return None

    if root_defs is None:
        defs = {}
        if isinstance(schema.get("$defs"), dict):
            defs.update(schema["$defs"])
        if isinstance(schema.get("definitions"), dict):
            defs.update(schema["definitions"])
        root_defs = defs

    resolved = _resolve_ref(schema, root_defs)

    description = resolved.get("description")
    nullable = False

    # Handle JSON Schema union types in anyOf / oneOf (common in Pydantic/FastMCP schemas).
    union_branches = resolved.get("anyOf") or resolved.get("oneOf")
    if isinstance(union_branches, list) and union_branches:
        non_null_branches = [
            b for b in union_branches
            if isinstance(b, dict) and b.get("type") != "null"
        ]
        if len(non_null_branches) < len(union_branches):
            nullable = True

        if len(non_null_branches) == 1:
            merged_branch = dict(non_null_branches[0])
            if description and not merged_branch.get("description"):
                merged_branch["description"] = description
            converted = json_schema_to_gemini_schema(
                merged_branch,
                root_defs=root_defs,
                is_root=is_root,
            )
            if converted is not None and nullable:
                converted.nullable = True
            return converted

        if len(non_null_branches) > 1:
            converted_branches: list[types.Schema] = []
            for branch in non_null_branches:
                sub = json_schema_to_gemini_schema(
                    branch,
                    root_defs=root_defs,
                    is_root=False,
                )
                if sub is not None:
                    converted_branches.append(sub)
            if converted_branches:
                return types.Schema(
                    any_of=converted_branches,
                    description=description,
                    nullable=nullable or None,
                )

    raw_type = resolved.get("type")
    if isinstance(raw_type, list):
        non_null_types = [t for t in raw_type if t != "null"]
        if len(non_null_types) < len(raw_type):
            nullable = True
        raw_type = non_null_types[0] if non_null_types else "string"

    if not raw_type:
        if "properties" in resolved:
            raw_type = "object"
        elif "items" in resolved:
            raw_type = "array"
        elif "enum" in resolved:
            raw_type = "string"
        else:
            raw_type = "string"

    gemini_type = JSON_TYPE_MAP.get(str(raw_type).lower(), types.Type.STRING)

    kwargs: dict[str, Any] = {
        "type": gemini_type,
    }
    if description:
        kwargs["description"] = str(description)
    if nullable:
        kwargs["nullable"] = True

    raw_enum = resolved.get("enum")
    if isinstance(raw_enum, list) and raw_enum:
        kwargs["enum"] = [str(item) for item in raw_enum]

    if "default" in resolved and resolved["default"] is not None:
        kwargs["default"] = resolved["default"]

    if gemini_type == types.Type.OBJECT:
        raw_props = resolved.get("properties")
        converted_props: dict[str, types.Schema] = {}
        if isinstance(raw_props, dict):
            for prop_name, prop_schema in raw_props.items():
                if isinstance(prop_schema, dict):
                    sub_schema = json_schema_to_gemini_schema(
                        prop_schema,
                        root_defs=root_defs,
                        is_root=False,
                    )
                    if sub_schema is not None:
                        converted_props[str(prop_name)] = sub_schema

        # Gemini rejects empty OBJECT schemas on top-level FunctionDeclaration.parameters.
        if is_root and not converted_props:
            return None

        kwargs["properties"] = converted_props
        raw_required = resolved.get("required")
        if isinstance(raw_required, list) and raw_required:
            valid_required = [
                str(req) for req in raw_required if str(req) in converted_props
            ]
            if valid_required:
                kwargs["required"] = valid_required

    elif gemini_type == types.Type.ARRAY:
        raw_items = resolved.get("items")
        if isinstance(raw_items, dict):
            items_schema = json_schema_to_gemini_schema(
                raw_items,
                root_defs=root_defs,
                is_root=False,
            )
            kwargs["items"] = items_schema or types.Schema(type=types.Type.STRING)
        else:
            kwargs["items"] = types.Schema(type=types.Type.STRING)

    return types.Schema(**kwargs)


def mcp_tool_to_function_declaration(
    gemini_name: str,
    mcp_tool: Any,
) -> types.FunctionDeclaration:
    """Convert an MCP Tool object into a google.genai.types.FunctionDeclaration."""
    input_schema = getattr(mcp_tool, "inputSchema", None)
    parameters_schema = json_schema_to_gemini_schema(input_schema, is_root=True)
    description = getattr(mcp_tool, "description", None) or f"MCP tool {mcp_tool.name}"

    return types.FunctionDeclaration(
        name=gemini_name,
        description=description,
        parameters=parameters_schema,
    )


def _expand_path_value(value: str) -> str:
    """Expand ~ and environment variables in MCP server config values."""
    return os.path.expanduser(os.path.expandvars(value))


def _build_server_env(custom_env: dict[str, Any] | None) -> dict[str, str]:
    """Build subprocess environment ensuring local .tools/node/bin and macOS paths exist."""
    merged = dict(os.environ)
    existing_path = merged.get("PATH", "")
    local_node_bin = str(Path(__file__).resolve().parent / ".tools" / "node" / "bin")
    extra_bins = [local_node_bin, "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin"]
    path_parts = [p for p in existing_path.split(":") if p]
    for candidate in reversed(extra_bins):
        if Path(candidate).exists() and candidate not in path_parts:
            path_parts.insert(0, candidate)
    merged["PATH"] = ":".join(path_parts)

    if isinstance(custom_env, dict):
        for key, val in custom_env.items():
            merged[str(key)] = _expand_path_value(str(val))
    return merged


class MCPBridge:
    """Manages multiple stdio MCP server sessions on a dedicated asyncio background thread."""

    def __init__(
        self,
        config_path: str | Path = "mcp_servers.json",
        log_callback: Callable[[str], None] | None = None,
    ) -> None:
        self.config_path = Path(config_path)
        self._log_callback = log_callback
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._stop_async_event: asyncio.Event | None = None
        self._lifecycle_future: Any = None

        self._sessions: dict[str, ClientSession] = {}
        self._tool_bindings: dict[str, MCPToolBinding] = {}
        self._lock = threading.Lock()
        self._lifecycle_lock = threading.RLock()

    def _log(self, message: str) -> None:
        if self._log_callback is not None:
            self._log_callback(message)

    def _load_server_configs(self) -> dict[str, dict[str, Any]]:
        if not self.config_path.exists():
            self._log(f"[MCP] Config file not found: {self.config_path}")
            return {}

        raw_text = self.config_path.read_text(encoding="utf-8")
        data = json.loads(raw_text)
        servers = data.get("mcpServers", {})
        if not isinstance(servers, dict):
            return {}
        return servers

    def _ensure_loop_thread(self) -> asyncio.AbstractEventLoop:
        if self._loop is not None and self._thread is not None and self._thread.is_alive():
            return self._loop

        ready = threading.Event()
        loop_holder: list[asyncio.AbstractEventLoop] = []

        def _thread_main() -> None:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            loop_holder.append(loop)
            ready.set()
            loop.run_forever()
            loop.close()

        thread = threading.Thread(target=_thread_main, name="mcp-asyncio-loop", daemon=True)
        thread.start()
        ready.wait(timeout=5.0)
        self._loop = loop_holder[0]
        self._thread = thread
        return self._loop

    def start(self, reserved_names: set[str] | None = None) -> list[types.FunctionDeclaration]:
        """Serialize startup with any in-flight call or prior shutdown."""
        with self._lifecycle_lock:
            return self._start_locked(reserved_names)

    def _start_locked(
        self,
        reserved_names: set[str] | None = None,
    ) -> list[types.FunctionDeclaration]:
        """Connect to all enabled MCP servers in mcp_servers.json and return tool declarations."""
        self.close()
        loop = self._ensure_loop_thread()

        ready_event = threading.Event()
        result_holder: dict[str, Any] = {"declarations": [], "error": None}
        reserved = set(reserved_names or set())

        async def _session_runner() -> None:
            self._stop_async_event = asyncio.Event()
            server_stacks: list[AsyncExitStack] = []
            declarations: list[types.FunctionDeclaration] = []

            try:
                configs = self._load_server_configs()
                for server_name, cfg in configs.items():
                    if not isinstance(cfg, dict):
                        continue
                    if cfg.get("enabled", True) is False:
                        self._log(f"[MCP] Skipping disabled server '{server_name}'.")
                        continue

                    command = cfg.get("command")
                    if not command:
                        self._log(f"[MCP] Server '{server_name}' missing 'command', skipped.")
                        continue

                    args = [_expand_path_value(str(a)) for a in cfg.get("args", [])]
                    env = _build_server_env(cfg.get("env"))
                    expanded_cmd = _expand_path_value(str(command))
                    resolved_cmd = shutil.which(expanded_cmd, path=env.get("PATH")) or expanded_cmd
                    params = StdioServerParameters(
                        command=resolved_cmd,
                        args=args,
                        env=env,
                    )

                    stack = AsyncExitStack()
                    try:
                        self._log(f"[MCP] Connecting to '{server_name}' ({command})...")
                        read_stream, write_stream = await stack.enter_async_context(
                            stdio_client(params)
                        )
                        session = await stack.enter_async_context(
                            ClientSession(read_stream, write_stream)
                        )
                        await asyncio.wait_for(session.initialize(), timeout=20.0)
                        tools_resp = await asyncio.wait_for(session.list_tools(), timeout=15.0)

                        server_stacks.append(stack)
                        self._sessions[server_name] = session

                        loaded_count = 0
                        skipped_count = 0
                        for mcp_tool in tools_resp.tools:
                            if not _is_mcp_tool_enabled(mcp_tool.name, cfg):
                                skipped_count += 1
                                continue
                            candidate = _sanitize_tool_name(mcp_tool.name)
                            if candidate in reserved or candidate in self._tool_bindings:
                                candidate = _sanitize_tool_name(f"{server_name}_{mcp_tool.name}")
                            suffix = 2
                            base_candidate = candidate
                            while candidate in reserved or candidate in self._tool_bindings:
                                candidate = _sanitize_tool_name(f"{base_candidate}_{suffix}")
                                suffix += 1

                            declaration = mcp_tool_to_function_declaration(candidate, mcp_tool)
                            binding = MCPToolBinding(
                                gemini_name=candidate,
                                server_name=server_name,
                                original_name=mcp_tool.name,
                                declaration=declaration,
                            )
                            self._tool_bindings[candidate] = binding
                            declarations.append(declaration)
                            loaded_count += 1

                        filter_note = (
                            f" (đã lọc bỏ {skipped_count} tool thừa)"
                            if skipped_count
                            else ""
                        )
                        self._log(
                            f"[MCP] Connected '{server_name}' with {loaded_count} tool(s){filter_note}."
                        )
                    except Exception as exc:
                        self._log(f"[MCP] Failed to connect '{server_name}': {exc}")
                        try:
                            await stack.aclose()
                        except Exception as close_exc:
                            self._log(
                                f"[MCP] Error closing failed server '{server_name}': "
                                f"{close_exc}"
                            )

                result_holder["declarations"] = declarations
            except Exception as exc:
                result_holder["error"] = exc
            finally:
                ready_event.set()

            await self._stop_async_event.wait()

            # Unwind each server stack in the exact same task that entered it.
            for stack in reversed(server_stacks):
                try:
                    await stack.aclose()
                except Exception as exc:
                    self._log(f"[MCP] Error closing server connection: {exc}")

            self._sessions.clear()
            self._tool_bindings.clear()

        with self._lock:
            self._lifecycle_future = asyncio.run_coroutine_threadsafe(_session_runner(), loop)

        ready_event.wait(timeout=45.0)
        if result_holder["error"] is not None:
            raise result_holder["error"]
        return result_holder["declarations"]

    def has_tool(self, gemini_tool_name: str) -> bool:
        """Check whether a Gemini function name belongs to a connected MCP server."""
        return gemini_tool_name in self._tool_bindings

    def get_tool_names(self) -> list[str]:
        """Return all registered MCP Gemini tool names."""
        return list(self._tool_bindings.keys())

    def get_server_count(self) -> int:
        """Return the number of active MCP server sessions."""
        return len(self._sessions)

    def call_tool(self, gemini_tool_name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        """Keep a tool call from racing a server restart or shutdown."""
        with self._lifecycle_lock:
            return self._call_tool_locked(gemini_tool_name, arguments)

    def _call_tool_locked(
        self,
        gemini_tool_name: str,
        arguments: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Invoke an MCP tool synchronously from the agent worker thread."""
        binding = self._tool_bindings.get(gemini_tool_name)
        if binding is None:
            return {"status": "error", "error": f"Unknown MCP tool: {gemini_tool_name}"}

        session = self._sessions.get(binding.server_name)
        if session is None or self._loop is None:
            return {
                "status": "error",
                "error": f"MCP server '{binding.server_name}' is not connected.",
            }

        async def _invoke() -> dict[str, Any]:
            result = await asyncio.wait_for(
                session.call_tool(binding.original_name, arguments=arguments or {}),
                timeout=30.0,
            )
            content_blocks: list[str] = []
            for item in getattr(result, "content", []) or []:
                text_val = getattr(item, "text", None)
                if text_val is not None:
                    content_blocks.append(str(text_val))
                else:
                    mime = getattr(item, "mimeType", "binary")
                    content_blocks.append(f"[{type(item).__name__}: {mime}]")

            combined_text = "\n".join(content_blocks).strip()
            is_error = bool(getattr(result, "isError", False))
            return {
                "status": "error" if is_error else "success",
                "server": binding.server_name,
                "tool": binding.original_name,
                "output": combined_text or "(empty response)",
            }

        try:
            future = asyncio.run_coroutine_threadsafe(_invoke(), self._loop)
            return future.result(timeout=35.0)
        except Exception as exc:
            return {
                "status": "error",
                "server": binding.server_name,
                "tool": binding.original_name,
                "error": str(exc),
            }

    def close(self) -> None:
        """Gracefully close all active MCP sessions and stop the background event loop."""
        with self._lifecycle_lock:
            self._close_locked()

    def _close_locked(self) -> None:
        """Finish the MCP lifecycle task before stopping its event loop."""
        with self._lock:
            if self._loop is not None and self._stop_async_event is not None:
                try:
                    self._loop.call_soon_threadsafe(self._stop_async_event.set)
                except RuntimeError as exc:
                    self._log(f"[MCP] Could not signal shutdown: {exc}")

            if self._lifecycle_future is not None:
                try:
                    self._lifecycle_future.result(timeout=10.0)
                except TimeoutError:
                    self._log(
                        "[MCP] Graceful shutdown is taking longer than 10 seconds; "
                        "waiting for server transports to finish before stopping the event loop."
                    )
                    try:
                        self._lifecycle_future.result()
                    except Exception as exc:
                        self._log(f"[MCP] Error during graceful shutdown: {exc}")
                except Exception as exc:
                    self._log(f"[MCP] Error during graceful shutdown: {exc}")
                self._lifecycle_future = None

            if self._loop is not None:
                try:
                    self._loop.call_soon_threadsafe(self._loop.stop)
                except RuntimeError as exc:
                    self._log(f"[MCP] Could not stop the event loop: {exc}")
                self._loop = None

            if self._thread is not None:
                self._thread.join()
                self._thread = None

            self._stop_async_event = None
            self._sessions.clear()
            self._tool_bindings.clear()
