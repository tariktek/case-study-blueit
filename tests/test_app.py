"""Dashboard smoke tests: the page renders and the chat shows answers and tool calls."""

import pytest
from streamlit.testing.v1 import AppTest

from aquatwin import agent
from aquatwin.facility import DATA_DIR, ROOT
from aquatwin.simulate import READINGS_FILE

pytestmark = pytest.mark.skipif(not (DATA_DIR / READINGS_FILE).exists(), reason="run `make data` first")


class FakeAgent:
    def __init__(self, toolbox):
        self.toolbox = toolbox

    def ask(self, question, on_tool=None):
        if "hata" in question:
            raise agent.AgentError("API istek sınırına ulaşıldı.")
        call = agent.ToolCall("get_facility_graph", {}, self.toolbox.call("get_facility_graph", {}))
        on_tool(call)
        return agent.AgentReply(f"Yanıt: {question}", [call])


def open_app(monkeypatch, ready):
    monkeypatch.setattr(agent, "create_agent", FakeAgent)
    monkeypatch.setattr(agent, "setup_problem", lambda: None if ready else "Kurulum eksik.")
    return AppTest.from_file(str(ROOT / "app" / "streamlit_app.py"), default_timeout=60).run()


def test_page_renders_without_a_backend(monkeypatch):
    app = open_app(monkeypatch, ready=False)
    assert not app.exception
    assert len(app.metric) == 4
    assert "sentetiktir" in app.caption[0].value
    assert app.chat_input[0].disabled


def test_chat_shows_answer_tools_and_errors(monkeypatch):
    app = open_app(monkeypatch, ready=True)
    app.chat_input[0].set_value("Merhaba").run()
    assert not app.exception
    assert any("Yanıt: Merhaba" in m.value for m in app.markdown)
    assert any("get_facility_graph" in e.label for e in app.expander)
    app.chat_input[0].set_value("hata ver").run()
    assert any("istek sınırına" in m.value for m in app.markdown)
