"""Newline-delimited JSON-RPC 2.0 MCP server over stdio."""

from __future__ import annotations

import copy
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable

from . import __version__, service

PROTOCOL_VERSION = "2024-11-05"
SERVER_NAME = "notify-mcp"

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603

_STRING = {"type": "string"}
_STRING_ARRAY = {"type": "array", "items": {"type": "string"}}
_STRING_MAP = {"type": "object", "additionalProperties": {"type": "string"}}

_CONTENT_PROPERTIES = {
    "text": dict(_STRING),
    "subject": dict(_STRING),
    "url": dict(_STRING),
    "format": {
        "type": "string",
        "description": "Content format: plain (default), markdown or html where the channel supports it",
    },
    "template": dict(_STRING),
    "variables": dict(_STRING_MAP),
    "attachments": {
        "type": "array",
        "items": {"type": "string", "description": "Absolute path to a regular file"},
    },
}

_TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "list_channels",
        "description": (
            "List built-in notification channels with configured state, "
            "capabilities and limits."
        ),
        "properties": {},
        "required": [],
        "handler": "list_channels",
    },
    {
        "name": "list_directory",
        "description": "List address book recipients, targets and lists without raw addresses.",
        "properties": {},
        "required": [],
        "handler": "list_directory",
    },
    {
        "name": "send",
        "description": (
            "Send a notification to an address book recipient or target id. "
            "Raw email addresses or chat ids are rejected."
        ),
        "properties": {
            "to": {
                "type": "string",
                "description": "Recipient or target id from the address book",
            },
            "text": dict(_STRING),
            "subject": dict(_STRING),
            "url": dict(_STRING),
            "format": {
                "type": "string",
                "description": "Content format: plain (default), markdown or html where the channel supports it",
            },
            "template": dict(_STRING),
            "variables": dict(_STRING_MAP),
            "channels": dict(_STRING_ARRAY),
            "attachments": {
                "type": "array",
                "items": {
                    "type": "string",
                    "description": "Absolute path to a regular file",
                },
            },
        },
        "required": ["to"],
        "handler": "send",
    },
    {
        "name": "preview_broadcast",
        "description": (
            "Expand a list, validate destinations and attachments, and return "
            "a broadcast_id for send_broadcast."
        ),
        "properties": {
            "list": {
                "type": "string",
                "description": "Address book list id",
            },
            "text": dict(_STRING),
            "subject": dict(_STRING),
            "url": dict(_STRING),
            "format": {
                "type": "string",
                "description": "Content format: plain (default), markdown or html where the channel supports it",
            },
            "template": dict(_STRING),
            "variables": dict(_STRING_MAP),
            "attachments": {
                "type": "array",
                "items": {
                    "type": "string",
                    "description": "Absolute path to a regular file",
                },
            },
        },
        "required": ["list"],
        "handler": "preview_broadcast",
    },
    {
        "name": "send_broadcast",
        "description": (
            "Send a stored broadcast preview by id. Destinations already marked "
            "ok or skipped are not resent."
        ),
        "properties": {
            "broadcast_id": {
                "type": "string",
                "description": "Broadcast preview id returned by preview_broadcast",
            },
        },
        "required": ["broadcast_id"],
        "handler": "send_broadcast",
    },
]

_TOOLS_BY_NAME = {definition["name"]: definition for definition in _TOOL_DEFINITIONS}
_TOOL_NAMES = tuple(definition["name"] for definition in _TOOL_DEFINITIONS)

_BOT_URL_PATTERN = re.compile(r"(https?://api\.telegram\.org/bot)[^/\s\"']+")
_WEBHOOK_URL_PATTERN = re.compile(r"(https?://[^\s\"']+/rest/)[^\s\"']+")
_ASSIGNMENT_SECRET_PATTERN = re.compile(
    r"(?i)\b(password|token|secret|webhook)(\s*[=:]\s*)\S+"
)


def tool_definitions() -> list[dict[str, Any]]:
    """Return MCP tools/list entries with input schemas."""
    tools: list[dict[str, Any]] = []
    for definition in _TOOL_DEFINITIONS:
        schema: dict[str, Any] = {
            "type": "object",
            "properties": copy.deepcopy(definition["properties"]),
            "additionalProperties": False,
        }
        if definition["required"]:
            schema["required"] = list(definition["required"])
        tools.append(
            {
                "name": definition["name"],
                "description": definition["description"],
                "inputSchema": schema,
            }
        )
    return tools


def sanitize_text(text: str) -> str:
    sanitized = _BOT_URL_PATTERN.sub(r"\1***", text)
    sanitized = _WEBHOOK_URL_PATTERN.sub(r"\1***", sanitized)
    sanitized = _ASSIGNMENT_SECRET_PATTERN.sub(r"\1\2***", sanitized)
    return sanitized


def _exception_text(exc: Exception) -> str:
    message = str(exc).strip()
    if not message:
        message = type(exc).__name__
    return sanitize_text(message)


def _rpc_result(request_id: Any, result: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _rpc_error(
    request_id: Any, code: int, message: str, data: Any | None = None
) -> dict[str, Any]:
    error: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        error["data"] = data
    return {"jsonrpc": "2.0", "id": request_id, "error": error}


def _tool_success(payload: Any) -> dict[str, Any]:
    text = json.dumps(payload, ensure_ascii=False)
    return {"content": [{"type": "text", "text": text}]}


def _tool_error(message: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": message}], "isError": True}


def _validate_argument(
    name: str, value: Any, schema: dict[str, Any]
) -> str | None:
    kind = schema.get("type")
    if kind == "string":
        if not isinstance(value, str):
            return f"argument '{name}' must be a string"
        return None
    if kind == "array":
        if not isinstance(value, list):
            return f"argument '{name}' must be an array of strings"
        for item in value:
            if not isinstance(item, str):
                return f"argument '{name}' must be an array of strings"
        return None
    if kind == "object":
        if not isinstance(value, dict):
            return f"argument '{name}' must be an object of strings"
        for key, item in value.items():
            if not isinstance(key, str) or not isinstance(item, str):
                return f"argument '{name}' must be an object of strings"
        return None
    return None


def _validate_tool_arguments(
    definition: dict[str, Any], arguments: dict[str, Any]
) -> str | None:
    properties = definition["properties"]
    unknown = sorted(key for key in arguments if key not in properties)
    if unknown:
        joined = ", ".join(str(key) for key in unknown)
        return f"unknown argument(s) for {definition['name']}: {joined}"
    missing = [
        key
        for key in definition["required"]
        if key not in arguments
    ]
    if missing:
        joined = ", ".join(missing)
        return f"missing required argument(s) for {definition['name']}: {joined}"
    for key, value in arguments.items():
        problem = _validate_argument(key, value, properties[key])
        if problem is not None:
            return problem
    return None


def _call_tool(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    definition = _TOOLS_BY_NAME.get(name)
    if definition is None:
        available = ", ".join(_TOOL_NAMES)
        return _tool_error(f"unknown tool: {name}; available tools: {available}")
    problem = _validate_tool_arguments(definition, arguments)
    if problem is not None:
        return _tool_error(problem)

    handlers: dict[str, Callable[[dict[str, Any]], Any]] = {
        "list_channels": lambda args: service.list_channels_data(),
        "list_directory": lambda args: service.list_directory_data(),
        "send": lambda args: service.send_message(
            args["to"],
            text=args.get("text", ""),
            subject=args.get("subject", ""),
            url=args.get("url", ""),
            template=args.get("template"),
            variables=args.get("variables"),
            channels=args.get("channels"),
            attachments=args.get("attachments"),
            format=args.get("format", ""),
        ),
        "preview_broadcast": lambda args: service.preview_broadcast(
            args["list"],
            text=args.get("text", ""),
            subject=args.get("subject", ""),
            url=args.get("url", ""),
            template=args.get("template"),
            variables=args.get("variables"),
            attachments=args.get("attachments"),
            format=args.get("format", ""),
        ),
        "send_broadcast": lambda args: service.send_broadcast(args["broadcast_id"]),
    }
    handler = handlers[definition["handler"]]
    try:
        payload = handler(arguments)
    except Exception as exc:  # noqa: BLE001 - tool errors are returned as results
        return _tool_error(_exception_text(exc))
    return _tool_success(payload)


def _handle_request(method: str, params: dict[str, Any], request_id: Any) -> dict[str, Any] | None:
    if method == "notifications/initialized":
        return None
    if method == "initialize":
        return _rpc_result(
            request_id,
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": SERVER_NAME, "version": __version__},
            },
        )
    if method == "ping":
        return _rpc_result(request_id, {})
    if method == "tools/list":
        return _rpc_result(request_id, {"tools": tool_definitions()})
    if method == "tools/call":
        name = params.get("name")
        if not isinstance(name, str) or not name.strip():
            return _rpc_error(
                request_id,
                INVALID_PARAMS,
                "Invalid params: tools/call requires a string name",
            )
        arguments = params.get("arguments", {})
        if arguments is None:
            arguments = {}
        if not isinstance(arguments, dict):
            return _rpc_error(
                request_id,
                INVALID_PARAMS,
                "Invalid params: tools/call arguments must be an object",
            )
        return _rpc_result(request_id, _call_tool(name, arguments))
    return _rpc_error(request_id, METHOD_NOT_FOUND, f"Method not found: {method}")


def handle_message(message: Any) -> dict[str, Any] | None:
    """Handle one decoded JSON-RPC message and return a response or None."""
    if not isinstance(message, dict):
        return _rpc_error(None, INVALID_REQUEST, "Invalid Request")
    has_id = "id" in message
    request_id = message.get("id")
    if has_id and isinstance(request_id, (dict, list, bool)):
        return _rpc_error(None, INVALID_REQUEST, "Invalid Request")
    if message.get("jsonrpc") != "2.0":
        return _rpc_error(
            request_id if has_id else None,
            INVALID_REQUEST,
            "Invalid Request: jsonrpc must be '2.0'",
        )
    method = message.get("method")
    if not isinstance(method, str) or not method:
        return _rpc_error(
            request_id if has_id else None,
            INVALID_REQUEST,
            "Invalid Request: method must be a string",
        )
    if not has_id:
        return None
    if method not in (
        "initialize",
        "notifications/initialized",
        "ping",
        "tools/list",
        "tools/call",
    ):
        return _rpc_error(request_id, METHOD_NOT_FOUND, f"Method not found: {method}")
    params = message.get("params")
    if params is None:
        params = {}
    if not isinstance(params, dict):
        return _rpc_error(
            request_id, INVALID_PARAMS, "Invalid params: params must be an object"
        )
    try:
        return _handle_request(method, params, request_id)
    except Exception as exc:  # noqa: BLE001 - keep the server alive
        return _rpc_error(request_id, INTERNAL_ERROR, _exception_text(exc))


def _write_response(stream: Any, response: dict[str, Any]) -> None:
    line = json.dumps(response, ensure_ascii=False, separators=(",", ":")) + "\n"
    try:
        stream.write(line)
    except TypeError:
        stream.write(line.encode("utf-8"))
    flush = getattr(stream, "flush", None)
    if callable(flush):
        flush()


def _parse_line(line: Any) -> tuple[Any, str | None]:
    if isinstance(line, bytes):
        try:
            line = line.decode("utf-8")
        except UnicodeDecodeError:
            return None, "decode error"
    try:
        return json.loads(line), None
    except json.JSONDecodeError as exc:
        return None, f"parse error at line {exc.lineno} column {exc.colno}"


def _binary_stream(stream: Any) -> Any:
    return getattr(stream, "buffer", stream)


def verify_connection(
    command: list[str] | None = None, timeout: float = 30.0
) -> dict[str, Any]:
    """Connect to the stdio server and verify initialize, initialized and tools/list."""
    root = Path(__file__).resolve().parents[1]
    argv = list(command) if command is not None else [sys.executable, str(root / "main.py"), "mcp"]
    lines = [
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": {"name": "notify-mcp-check", "version": __version__},
                },
            },
            ensure_ascii=False,
        ),
        json.dumps(
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            ensure_ascii=False,
        ),
        json.dumps(
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            ensure_ascii=False,
        ),
    ]
    payload = "\n".join(lines) + "\n"
    try:
        completed = subprocess.run(
            argv,
            input=payload,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            cwd=str(root),
            check=False,
        )
    except subprocess.TimeoutExpired:
        return {
            "ok": False,
            "error": f"MCP connection check timed out after {timeout:g} seconds",
        }
    except OSError as exc:
        return {
            "ok": False,
            "error": sanitize_text(f"cannot start MCP server: {type(exc).__name__}: {exc}"),
        }
    if completed.returncode != 0:
        detail = (completed.stderr or "").strip().splitlines()
        message = detail[-1] if detail else f"exit code {completed.returncode}"
        return {
            "ok": False,
            "error": sanitize_text(
                f"MCP server exited with code {completed.returncode}: {message}"
            ),
        }
    responses: dict[Any, dict[str, Any]] = {}
    order: list[Any] = []
    for raw_line in completed.stdout.splitlines():
        if not raw_line.strip():
            continue
        try:
            message = json.loads(raw_line)
        except json.JSONDecodeError:
            return {"ok": False, "error": "MCP server returned a malformed response"}
        if not isinstance(message, dict) or "id" not in message:
            return {"ok": False, "error": "MCP server returned a response to a notification"}
        response_id = message.get("id")
        if response_id in responses:
            return {
                "ok": False,
                "error": f"MCP server returned duplicate response id {response_id!r}",
            }
        responses[response_id] = message
        order.append(response_id)
    if order != [1, 2]:
        return {
            "ok": False,
            "error": "MCP server did not answer initialize and tools/list in order",
        }
    init = responses[1]
    if "error" in init:
        return {"ok": False, "error": "initialize returned an error response"}
    init_result = init.get("result")
    if not isinstance(init_result, dict):
        return {"ok": False, "error": "initialize returned no result object"}
    if init_result.get("protocolVersion") != PROTOCOL_VERSION:
        return {"ok": False, "error": "initialize returned an unexpected protocol version"}
    server_info = init_result.get("serverInfo")
    if not isinstance(server_info, dict) or server_info.get("name") != SERVER_NAME:
        return {"ok": False, "error": "initialize returned an unexpected server name"}
    tools_response = responses[2]
    if "error" in tools_response:
        return {"ok": False, "error": "tools/list returned an error response"}
    tools_result = tools_response.get("result")
    tools = tools_result.get("tools") if isinstance(tools_result, dict) else None
    if not isinstance(tools, list):
        return {"ok": False, "error": "tools/list returned no tools array"}
    names = [tool.get("name") for tool in tools if isinstance(tool, dict)]
    if names != list(_TOOL_NAMES):
        return {"ok": False, "error": "tools/list returned unexpected tool names"}
    return {
        "ok": True,
        "protocol_version": PROTOCOL_VERSION,
        "server": {"name": SERVER_NAME, "version": server_info.get("version")},
        "tools": names,
    }


def serve(stdin=None, stdout=None, stderr=None) -> int:
    """Serve newline-delimited JSON-RPC 2.0 messages until stdin reaches EOF."""
    in_stream = _binary_stream(sys.stdin) if stdin is None else stdin
    out_stream = _binary_stream(sys.stdout) if stdout is None else stdout
    _ = stderr
    for raw_line in in_stream:
        if isinstance(raw_line, bytes):
            try:
                text_line = raw_line.decode("utf-8")
            except UnicodeDecodeError:
                _write_response(
                    out_stream,
                    _rpc_error(None, PARSE_ERROR, "Parse error: invalid UTF-8"),
                )
                continue
        else:
            text_line = raw_line
        stripped = text_line.strip()
        if not stripped:
            continue
        message, error = _parse_line(stripped)
        if error is not None:
            _write_response(
                out_stream,
                _rpc_error(None, PARSE_ERROR, f"Parse error: {error}"),
            )
            continue
        response = handle_message(message)
        if response is not None:
            _write_response(out_stream, response)
    return 0
