"""Agent backend that talks to the local Claude Code CLI instead of the API.

`claude -p` runs under the user's own Claude login, so no API key is needed. This
module never reads that login: it only starts the official CLI. The tools stay in
this process and are offered to the CLI through a small MCP server on localhost.
"""

import json
import os
import queue
import secrets
import shutil
import subprocess
import tempfile
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from aquatwin.agent import (
    DEFAULT_MODEL,
    MAX_TOOL_STEPS,
    AgentError,
    AgentReply,
    ToolCall,
    build_system_prompt,
    execute_tool,
)
from aquatwin.facility import ROOT
from aquatwin.tools import Toolbox

SERVER_NAME = "aquatwin"
TIMEOUT_S = 240
# The CLI does not expose rounds, so the step limit is a call budget: up to two calls per round.
MAX_TOOL_CALLS = 2 * MAX_TOOL_STEPS
_KEEP_ENV = {"CLAUDE_CONFIG_DIR", "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CODE_GIT_BASH_PATH"}


def find_cli() -> str | None:
    """Path of the Claude Code executable, if installed."""
    return shutil.which("claude")


def _cli_env() -> dict[str, str]:
    """Environment without API keys (they would silently switch billing to the API) or parent-session markers."""
    return {
        key: value
        for key, value in os.environ.items()
        if key in _KEEP_ENV or not key.upper().startswith(("ANTHROPIC_", "CLAUDE"))
    }


class _ToolServer:
    """Minimal MCP server (streamable HTTP, JSON responses) for one question."""

    def __init__(self, toolbox: Toolbox) -> None:
        self.toolbox = toolbox
        self.calls: queue.Queue[ToolCall] = queue.Queue()
        self._used = 0
        self._lock = threading.Lock()

    def handle(self, request: dict[str, Any]) -> dict[str, Any] | None:
        """JSON-RPC dispatch. Returns None for notifications."""
        if "id" not in request:
            return None
        method, params = request.get("method"), request.get("params") or {}
        reply: dict[str, Any] = {"jsonrpc": "2.0", "id": request["id"]}
        if method == "initialize":
            return reply | {
                "result": {
                    "protocolVersion": params.get("protocolVersion", "2025-06-18"),
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": SERVER_NAME, "version": "0.1.0"},
                }
            }
        if method == "ping":
            return reply | {"result": {}}
        if method == "tools/list":
            tools = [
                {"name": s["name"], "description": s["description"], "inputSchema": s["input_schema"]}
                for s in (spec.schema() for spec in self.toolbox.specs.values())
            ]
            return reply | {"result": {"tools": tools}}
        if method == "tools/call":
            call = self._call(params.get("name", ""), params.get("arguments") or {})
            text = json.dumps(call.result, ensure_ascii=False)
            return reply | {"result": {"content": [{"type": "text", "text": text}], "isError": call.is_error}}
        return reply | {"error": {"code": -32601, "message": f"Method not found: {method}"}}

    def _call(self, name: str, arguments: dict[str, Any]) -> ToolCall:
        with self._lock:
            self._used += 1
            exhausted = self._used > MAX_TOOL_CALLS
        if exhausted:
            error = {"error": "Araç sınırı doldu. Yeni araç çağırma, eldeki sonuçlarla yanıtla."}
            return ToolCall(name, arguments, error, is_error=True)
        call = execute_tool(self.toolbox, name, arguments)
        self.calls.put(call)
        return call

    @contextmanager
    def listen(self) -> Iterator[dict[str, Any]]:
        """Serve on a random localhost port and yield the MCP config that reaches it."""
        # Other local processes and web pages must not be able to use the port.
        token = secrets.token_urlsafe(24)
        handle = self.handle

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                if not secrets.compare_digest(self.headers.get("Authorization", ""), f"Bearer {token}"):
                    self._send(401)
                    return
                try:
                    request = json.loads(body)
                except ValueError:
                    self._send(400)
                    return
                reply = handle(request)
                self._send(202 if reply is None else 200, reply)

            def do_GET(self) -> None:
                self._send(405)  # no server-initiated stream

            def _send(self, status: int, payload: dict[str, Any] | None = None) -> None:
                data = b"" if payload is None else json.dumps(payload, ensure_ascii=False).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args: object) -> None:
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            yield {
                "mcpServers": {
                    SERVER_NAME: {
                        "type": "http",
                        "url": f"http://127.0.0.1:{server.server_port}/mcp",
                        "headers": {"Authorization": f"Bearer {token}"},
                    }
                }
            }
        finally:
            server.shutdown()
            server.server_close()


class SubscriptionAgent:
    """Same interface as ApiAgent, answered by `claude -p` under the user's Claude login."""

    def __init__(self, toolbox: Toolbox, model: str | None = None) -> None:
        load_dotenv(ROOT / ".env")
        cli = find_cli()
        if cli is None:
            raise AgentError("`claude` komutu bulunamadı. Claude Code'u kurup `claude` ile giriş yapın.")
        self._cli = cli
        self.toolbox = toolbox
        self.model = model or os.getenv("ANTHROPIC_MODEL") or DEFAULT_MODEL
        self.system = build_system_prompt(toolbox)
        self._session: str | None = None
        # An empty folder of its own: no project CLAUDE.md or files reach the assistant.
        self._folder = tempfile.TemporaryDirectory(prefix="aquatwin-", ignore_cleanup_errors=True)

    def ask(self, question: str, on_tool: Callable[[ToolCall], None] | None = None) -> AgentReply:
        """Answer one question. Raises AgentError."""
        server = _ToolServer(self.toolbox)
        calls: list[ToolCall] = []

        def collect() -> None:
            # Tools run on server threads; report them from the caller's thread, which Streamlit requires.
            while not server.calls.empty():
                calls.append(server.calls.get())
                if on_tool:
                    on_tool(calls[-1])

        result: dict[str, Any] | None = None
        with server.listen() as mcp_config:
            for event in self._stream(question, mcp_config):
                collect()
                if event.get("type") == "result":
                    result = event
        collect()
        if result is None:
            raise AgentError("Claude Code yanıt üretmeden kapandı. Terminalde `claude` çalışıyor mu, kontrol edin.")
        text = (result.get("result") or "").strip()
        if result.get("is_error") or not text:
            raise AgentError(f"Claude Code hatası: {text or result.get('subtype', 'bilinmiyor')}")
        self._session = result["session_id"]
        return AgentReply(text, calls)

    def _command(self, folder: Path) -> list[str]:
        command = [
            self._cli,
            "--print",
            *("--output-format", "stream-json", "--verbose"),
            *("--model", self.model),
            *("--system-prompt-file", str(folder / "system.txt")),
            # Only our tools: no shell, no files, no web, no user settings or other MCP servers.
            *("--tools", ""),
            *("--setting-sources", ""),
            "--strict-mcp-config",
            *("--mcp-config", str(folder / "mcp.json")),
            *("--allowedTools", f"mcp__{SERVER_NAME}"),
        ]
        if self._session:
            # Fork, so a failed turn never becomes part of the conversation.
            command += ["--resume", self._session, "--fork-session"]
        return command

    def _stream(self, question: str, mcp_config: dict[str, Any]) -> Iterator[dict[str, Any]]:
        """Run the CLI once and yield its JSON events."""
        folder = Path(self._folder.name)
        (folder / "system.txt").write_text(self.system, encoding="utf-8")
        (folder / "mcp.json").write_text(json.dumps(mcp_config), encoding="utf-8")
        process = subprocess.Popen(
            self._command(folder),
            cwd=folder,
            env=_cli_env(),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
        )
        assert process.stdin and process.stdout
        timed_out = threading.Event()

        def stop() -> None:
            timed_out.set()
            process.kill()

        timer = threading.Timer(TIMEOUT_S, stop)
        timer.start()
        try:
            process.stdin.write(question)
            process.stdin.close()
            for line in process.stdout:
                if line.startswith("{"):
                    yield json.loads(line)
        except OSError as error:
            raise AgentError("Claude Code başlatılamadı. Terminalde `claude` çalışıyor mu, kontrol edin.") from error
        finally:
            timer.cancel()
            if process.poll() is None:
                process.kill()
            process.stdout.close()
            process.wait()
        if timed_out.is_set():
            raise AgentError(f"Claude Code {TIMEOUT_S} saniyede yanıt vermedi. Yeniden deneyin.")
