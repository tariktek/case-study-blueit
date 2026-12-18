"""Subscription backend tests with a stand-in for the Claude Code CLI."""

import json
import sys
import urllib.error
import urllib.request

import pytest

from aquatwin import agent, subscription_agent
from aquatwin.agent import AgentError, ApiAgent, create_agent, setup_problem
from aquatwin.simulate import simulate
from aquatwin.subscription_agent import MAX_TOOL_CALLS, SubscriptionAgent, _cli_env, _ToolServer
from aquatwin.tools import Toolbox

# Behaves like `claude -p`: reads the question, calls one tool over MCP, prints JSON events.
FAKE_CLI = """
import json, sys, urllib.request
args = sys.argv[1:]
question = sys.stdin.buffer.read().decode("utf-8")
server = json.load(open(args[args.index("--mcp-config") + 1], encoding="utf-8"))["mcpServers"]["aquatwin"]
def rpc(method, params):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    request = urllib.request.Request(server["url"], body, server["headers"])
    return json.load(urllib.request.urlopen(request))["result"]
if question == "sessiz":
    sys.exit(1)
result = {"type": "result", "subtype": "success", "session_id": "s-" + question, "is_error": question == "hata"}
if question == "hata":
    result["result"] = "Not logged in"
else:
    rpc("tools/call", {"name": "get_facility_graph", "arguments": {}})
    resumed = args[args.index("--resume") + 1] if "--resume" in args else "yok"
    result["result"] = f"{question}|{resumed}|{len(rpc('tools/list', {})['tools'])}"
sys.stdout.buffer.write((json.dumps(result) + "\\n").encode())
"""


@pytest.fixture(scope="module")
def toolbox(facility):
    return Toolbox(simulate(facility), facility)


@pytest.fixture
def cli_agent(toolbox, tmp_path, monkeypatch):
    script = tmp_path / "fake_claude.py"
    script.write_text(FAKE_CLI, encoding="utf-8")
    monkeypatch.setattr(subscription_agent, "find_cli", lambda: "claude")
    built = SubscriptionAgent(toolbox)
    command = built._command
    built._command = lambda folder: [sys.executable, str(script), *command(folder)[1:]]
    return built


def test_tools_run_here_and_the_conversation_continues(cli_agent):
    seen = []
    first = cli_agent.ask("kaçak", on_tool=seen.append)
    assert first.text == "kaçak|yok|6"
    assert [c.name for c in first.tool_calls] == ["get_facility_graph"] == [c.name for c in seen]
    assert cli_agent.ask("devam").text == "devam|s-kaçak|6"


def test_failed_turn_is_reported_and_not_resumed(cli_agent):
    cli_agent.ask("ilk")
    with pytest.raises(AgentError, match="Not logged in"):
        cli_agent.ask("hata")
    with pytest.raises(AgentError, match="yanıt üretmeden"):
        cli_agent.ask("sessiz")
    assert cli_agent.ask("sonra").text.split("|")[1] == "s-ilk"


def test_cli_gets_no_api_key_and_no_builtin_tools(cli_agent, monkeypatch, tmp_path):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "must-not-leak")
    monkeypatch.setenv("CLAUDECODE", "1")
    assert not {"ANTHROPIC_API_KEY", "CLAUDECODE"} & set(_cli_env())
    command = SubscriptionAgent._command(cli_agent, tmp_path)
    assert command[command.index("--tools") + 1] == ""
    assert "--strict-mcp-config" in command


def test_tool_server_rejects_strangers(toolbox):
    with _ToolServer(toolbox).listen() as config:
        url = config["mcpServers"]["aquatwin"]["url"]
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).encode()
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(urllib.request.Request(url, body))
        assert error.value.code == 401


def test_tool_budget_and_bad_arguments(toolbox):
    server = _ToolServer(toolbox)

    def call(name, arguments):
        return server.handle({"id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}})["result"]

    assert call("get_timeseries", {"meter": "M99"})["isError"]
    for _ in range(MAX_TOOL_CALLS - 1):
        assert not call("get_facility_graph", {})["isError"]
    assert "sınırı" in call("get_facility_graph", {})["content"][0]["text"]


def test_backend_choice(toolbox, monkeypatch):
    monkeypatch.setattr(agent, "load_dotenv", lambda path: None)  # ignore the developer's own .env
    monkeypatch.setattr(subscription_agent, "find_cli", lambda: "claude")
    monkeypatch.delenv("AGENT_BACKEND", raising=False)
    assert isinstance(create_agent(toolbox), SubscriptionAgent)
    monkeypatch.setenv("AGENT_BACKEND", "api")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    with pytest.raises(AgentError, match="ANTHROPIC_API_KEY"):
        create_agent(toolbox)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    assert isinstance(create_agent(toolbox), ApiAgent)
    monkeypatch.setenv("AGENT_BACKEND", "openai")
    assert "geçersiz" in setup_problem()
