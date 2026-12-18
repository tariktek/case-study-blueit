"""The assistant: shared prompt and types, backend choice, and the Claude API tool loop.

The model interprets; every number comes from a tool.

The anthropic SDK is imported on first use: it can take many seconds to load,
and the dashboard must not wait for it just to draw charts.
"""

import json
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol

from dotenv import load_dotenv
from pydantic import ValidationError

from aquatwin.facility import ROOT
from aquatwin.tools import Toolbox, ToolError

if TYPE_CHECKING:
    import anthropic

DEFAULT_MODEL = "claude-opus-5-5"
MAX_TOOL_STEPS = 6
MAX_TOKENS = 16000

SYSTEM_TEMPLATE = """Sen bir tekstil boyahanesinin su yönetimi asistanısın. Okuyucun tesis yöneticisi: kısa, sade Türkçe yaz.

Veri {start} ile {end} arasındaki saatlik sayaç verisidir ve sentetiktir. "Şu an" verinin son saatidir. "Bu hafta" ve "son 7 gün" {week_start} ile {week_end} arasıdır, "son 30 gün" verinin tamamıdır. Yılı söylenmeyen tarihler {year} yılındadır. "Bir günün gecesi" o gün 20:00 ile ertesi gün 08:00 arasıdır.

Sayılar
- Yazdığın her sayı bir araç çıktısında aynen bulunmalı. Toplama, çıkarma, yüzde veya birim dönüşümü yapma; gereken toplam yoksa uygun dönemle aracı yeniden çağır.
- Ondalık ayırıcı virgül, binlik ayırıcı nokta: 34.863,5.
- Araçların vermediği bir şey sorulursa verinin bunu göstermediğini söyle.
- Yönetmelik limitlerini yalnız get_discharge_limits çıktısından aktar.

Yorum
- Önce araçlarla veriye bak, sonra yorumla. En fazla {max_steps} araç turun var.
- Kaçak (su kayboldu), aşırı tüketim (su drenaja gitti) ve sayaç sapmasını (su kaybı yok, ölçüm yanlış) birbirinden ayır.
- Bir olayda could_also_be varsa bu belirsizliği söyle ve saha kontrolü öner.
- severity_z değeri 5'in altında ve hacmi birkaç m³ olan olaylar gürültü olabilir; bunları ana bulgunun önüne koyma. severity_z yüksekse olay kısa da olsa gerçektir.

Yanıt
- İlk cümlede sorunun cevabını ver: nerede, ne zaman, ne kadar.
- Ardından kısaca neye dayandığını, hangi aracın hangi sonucuna göre konuştuğunu yaz.
- Son satır "Öneri:" ile başlasın ve sahada yapılacak tek somut işi söylesin.
- Konumları Türkçe adıyla yaz, sayaç kodunu parantez içinde ver."""


class AgentError(RuntimeError):
    """The agent could not produce an answer; the message is safe to show to the user."""


@dataclass(frozen=True)
class ToolCall:
    """One executed tool call, kept for transparency in the UI and the evaluation."""

    name: str
    arguments: dict[str, Any]
    result: dict[str, Any]
    is_error: bool = False


@dataclass
class AgentReply:
    """Final answer and the tool calls behind it."""

    text: str
    tool_calls: list[ToolCall] = field(default_factory=list)


class Agent(Protocol):
    """What the dashboard and the evaluation need from a backend."""

    toolbox: Toolbox
    model: str
    system: str

    def ask(self, question: str, on_tool: Callable[[ToolCall], None] | None = None) -> AgentReply: ...


def _backend() -> str:
    """AGENT_BACKEND from the environment or .env: "subscription" (default) or "api"."""
    load_dotenv(ROOT / ".env")
    return (os.getenv("AGENT_BACKEND") or "subscription").strip().lower()


def setup_problem() -> str | None:
    """Turkish explanation of why the chat cannot run, or None if it is ready."""
    from aquatwin.subscription_agent import find_cli

    backend = _backend()
    if backend == "subscription":
        if find_cli() is None:
            return "Sohbet için Claude Code'u kurup terminalde `claude` ile giriş yapın."
    elif backend == "api":
        if not (os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN")):
            return "Sohbet için `.env` dosyasına `ANTHROPIC_API_KEY` ekleyin."
    else:
        return f"`AGENT_BACKEND` değeri geçersiz: `{backend}`. `subscription` veya `api` olmalı."
    return None


def create_agent(toolbox: Toolbox) -> Agent:
    """Agent for the configured backend. Raises AgentError if it is not set up."""
    from aquatwin.subscription_agent import SubscriptionAgent

    if problem := setup_problem():
        raise AgentError(problem)
    return SubscriptionAgent(toolbox) if _backend() == "subscription" else ApiAgent(toolbox)


def execute_tool(toolbox: Toolbox, name: str, arguments: dict[str, Any]) -> ToolCall:
    """Run one tool; bad input becomes an error result the model can react to."""
    try:
        return ToolCall(name, arguments, toolbox.call(name, arguments))
    except ValidationError as error:
        problems = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in error.errors())
        return ToolCall(name, arguments, {"error": f"Geçersiz girdi. {problems}"}, is_error=True)
    except ToolError as error:
        return ToolCall(name, arguments, {"error": str(error)}, is_error=True)


def build_system_prompt(toolbox: Toolbox) -> str:
    """System prompt with the data period filled in."""
    first, last = toolbox.index[0], toolbox.index[-1]
    return SYSTEM_TEMPLATE.format(
        start=f"{first:%Y-%m-%d %H:%M}",
        end=f"{last:%Y-%m-%d %H:%M}",
        week_start=f"{toolbox.index[-7 * 24]:%Y-%m-%d}",
        week_end=f"{last:%Y-%m-%d}",
        year=last.year,
        max_steps=MAX_TOOL_STEPS,
    )


class ApiAgent:
    """Multi-turn conversation through the Claude API. History is append-only."""

    def __init__(self, toolbox: Toolbox, client: "anthropic.Anthropic | None" = None, model: str | None = None) -> None:
        import anthropic

        load_dotenv(ROOT / ".env")
        self.toolbox = toolbox
        self.client = client or anthropic.Anthropic()
        self.model = model or os.getenv("ANTHROPIC_MODEL") or DEFAULT_MODEL
        self.system = build_system_prompt(toolbox)
        self.tools = [spec.schema() for spec in toolbox.specs.values()]
        self.messages: list[dict[str, Any]] = []

    def ask(self, question: str, on_tool: Callable[[ToolCall], None] | None = None) -> AgentReply:
        """Answer one question, running tools as the model requests them. Raises AgentError."""
        import anthropic

        checkpoint = len(self.messages)
        self.messages.append({"role": "user", "content": question})
        try:
            return self._run(on_tool)
        except (AgentError, anthropic.APIError) as error:
            # Drop the failed turn so the next question starts from a valid history.
            del self.messages[checkpoint:]
            if isinstance(error, AgentError):
                raise
            raise AgentError(_api_message(error)) from error

    def _run(self, on_tool: Callable[[ToolCall], None] | None) -> AgentReply:
        calls: list[ToolCall] = []
        for step in range(MAX_TOOL_STEPS + 1):
            response = self.client.messages.create(
                model=self.model,
                max_tokens=MAX_TOKENS,
                system=self.system,
                tools=self.tools,
                # After the last allowed step the model must answer with what it has.
                tool_choice={"type": "auto" if step < MAX_TOOL_STEPS else "none"},
                cache_control={"type": "ephemeral"},
                messages=self.messages,
            )
            if response.stop_reason == "refusal":
                raise AgentError("Model bu soruyu yanıtlamadı. Soruyu farklı biçimde sorun.")
            if response.stop_reason == "max_tokens":
                raise AgentError("Yanıt uzunluk sınırına takıldı. Daha dar bir dönem sorun.")
            # Thinking blocks must be replayed unchanged, so keep the whole content list.
            self.messages.append({"role": "assistant", "content": response.content})
            if response.stop_reason != "tool_use":
                text = "\n".join(b.text for b in response.content if b.type == "text").strip()
                if not text:
                    raise AgentError("Model boş yanıt döndürdü. Yeniden deneyin.")
                return AgentReply(text, calls)
            results = []
            for block in response.content:
                if block.type != "tool_use":
                    continue
                call = execute_tool(self.toolbox, block.name, block.input)
                calls.append(call)
                if on_tool:
                    on_tool(call)
                results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": json.dumps(call.result, ensure_ascii=False),
                        "is_error": call.is_error,
                    }
                )
            self.messages.append({"role": "user", "content": results})
        raise AgentError("Araç adımı sınırına ulaşıldı.")


def _api_message(error: "anthropic.APIError") -> str:
    """User-facing Turkish text for an API failure, most specific case first."""
    import anthropic

    if isinstance(error, anthropic.AuthenticationError):
        return "API anahtarı geçersiz. .env dosyasındaki ANTHROPIC_API_KEY değerini kontrol edin."
    if isinstance(error, anthropic.NotFoundError):
        return "Model bulunamadı. .env dosyasındaki ANTHROPIC_MODEL değerini kontrol edin."
    if isinstance(error, anthropic.RateLimitError):
        return "API istek sınırına ulaşıldı. Biraz sonra yeniden deneyin."
    if isinstance(error, anthropic.APIStatusError):
        return f"API hatası ({error.status_code}): {error.message}"
    return "Claude API'ye ulaşılamadı. Bağlantıyı kontrol edin."
