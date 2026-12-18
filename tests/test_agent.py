"""Agent loop tests with a scripted client: no network, no API key."""

import inspect
import json
from types import SimpleNamespace as NS

import anthropic
import pytest

from aquatwin.agent import MAX_TOOL_STEPS, AgentError, ApiAgent
from aquatwin.agent_eval import unsupported_numbers
from aquatwin.simulate import simulate
from aquatwin.tools import Toolbox


class ScriptedClient:
    """Returns prepared responses and records a snapshot of every request."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests = []
        self.messages = self

    def create(self, **kwargs):
        self.requests.append({**kwargs, "messages": list(kwargs["messages"])})
        response = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        if isinstance(response, Exception):
            raise response
        return response


def tool_use(name, arguments, call_id="t1"):
    return NS(stop_reason="tool_use", content=[NS(type="tool_use", id=call_id, name=name, input=arguments)])


def answer(text):
    return NS(stop_reason="end_turn", content=[NS(type="text", text=text)])


@pytest.fixture(scope="module")
def toolbox(facility):
    return Toolbox(simulate(facility), facility)


def test_tool_result_is_returned_to_the_model(toolbox):
    client = ScriptedClient(tool_use("detect_anomalies", {"start": "2026-11-24", "end": "2026-11-30"}), answer("Yıkama."))
    reply = ApiAgent(toolbox, client).ask("Bu hafta en çok su nerede kaybedildi?")
    assert reply.text == "Yıkama."
    assert [c.name for c in reply.tool_calls] == ["detect_anomalies"]
    result = client.requests[1]["messages"][-1]["content"][0]
    assert result["tool_use_id"] == "t1" and not result["is_error"]
    assert "WASHING" in json.loads(result["content"])["leak_by_location_m3"]


def test_bad_arguments_come_back_as_an_error_result(toolbox):
    client = ScriptedClient(tool_use("get_timeseries", {"meter": "M99"}), answer("Böyle bir sayaç yok."))
    reply = ApiAgent(toolbox, client).ask("M99?")
    assert reply.tool_calls[0].is_error
    assert client.requests[1]["messages"][-1]["content"][0]["is_error"]


def test_step_limit_forces_an_answer(toolbox):
    client = ScriptedClient(tool_use("get_facility_graph", {}))
    with pytest.raises(AgentError, match="sınırına"):
        ApiAgent(toolbox, client).ask("?")
    assert len(client.requests) == MAX_TOOL_STEPS + 1
    assert [r["tool_choice"]["type"] for r in client.requests] == ["auto"] * MAX_TOOL_STEPS + ["none"]


def test_failed_turn_leaves_history_clean(toolbox):
    client = ScriptedClient(answer("Merhaba."), anthropic.APIConnectionError(request=NS()), answer("Tamam."))
    agent = ApiAgent(toolbox, client)
    agent.ask("Selam")
    before = list(agent.messages)
    with pytest.raises(AgentError, match="ulaşılamadı"):
        agent.ask("Yeni soru")
    assert agent.messages == before
    assert agent.ask("Tekrar").text == "Tamam."


def test_refusal_is_not_shown_as_an_answer(toolbox):
    with pytest.raises(AgentError, match="yanıtlamadı"):
        ApiAgent(toolbox, ScriptedClient(NS(stop_reason="refusal", content=[]))).ask("?")


def test_request_uses_parameters_the_sdk_accepts(toolbox):
    client = ScriptedClient(answer("ok"))
    ApiAgent(toolbox, client).ask("?")
    accepted = inspect.signature(anthropic.Anthropic(api_key="test").messages.create).parameters
    assert set(client.requests[0]) <= set(accepted)


def test_unsupported_numbers_catches_computed_figures():
    sources = ['{"total_leak_m3": 468.4, "inflow_m3": 34863.0, "start": "2026-11-25T06:00"}']
    assert unsupported_numbers("25 Kasım 06:00: 468,4 m³ kaçak, giriş 34.863 m³, yaklaşık 468 m³.", sources) == []
    assert unsupported_numbers("25.11.2026 tarihinde", sources) == []
    assert unsupported_numbers("Mevzuat 7.5.7221", ["7.5.7221-EK.docx"]) == []
    assert unsupported_numbers("Günde 15,6 m³ kaybettik.", sources) == ["15,6"]
