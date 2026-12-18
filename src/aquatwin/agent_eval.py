"""Run tests/agent_eval.yaml against the live agent -> reports/agent_eval.md."""

import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any

import yaml

from aquatwin.agent import AgentError, AgentReply, create_agent, setup_problem
from aquatwin.facility import REPORTS_DIR, ROOT, load_facility
from aquatwin.simulate import load_readings
from aquatwin.tools import Toolbox, _fold

QUESTIONS_PATH = ROOT / "tests" / "agent_eval.yaml"
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
_DATE = re.compile(r"\b(\d{1,2})\.(\d{1,2})\.(20\d{2})\b")


@dataclass(frozen=True)
class CaseResult:
    """Scores and evidence for one question."""

    id: int
    question: str
    answer: str
    tools_called: list[str]
    tool_ok: bool
    missing: list[list[str]]
    unsupported: list[str]

    @property
    def passed(self) -> bool:
        return self.tool_ok and not self.missing


def load_cases() -> list[dict[str, Any]]:
    """Questions and expectations from tests/agent_eval.yaml."""
    return yaml.safe_load(QUESTIONS_PATH.read_text(encoding="utf-8"))


def _readings_of(token: str) -> set[float]:
    """Possible values of a number token: Turkish (1.234,5) and plain (1234.5) notation."""
    values = set()
    for text in (token.replace(".", "").replace(",", "."), token.replace(",", "")):
        try:
            values.add(float(text))
        except ValueError:
            continue
    return values


def unsupported_numbers(answer: str, sources: list[str]) -> list[str]:
    """Numbers in the answer that appear in none of the sources.

    Rounding to fewer decimals is accepted. Dates and meter codes pass because
    their digits occur in the tool results too, so this catches invented or
    computed figures, not every possible mix-up.
    """
    known = {v for source in sources for token in _NUMBER.findall(source) for v in _readings_of(token)}
    missing = []
    for token in _NUMBER.findall(_DATE.sub(r"\1 \2 \3", answer)):  # 18.12.2026 is a date, not a figure
        ok = any(value == k or round(k, digits) == value for value in _readings_of(token) for k in known for digits in (0, 1))
        if not ok:
            missing.append(token)
    return missing


def score(case: dict[str, Any], reply: AgentReply, system_prompt: str) -> CaseResult:
    """Tool choice, expected content and number grounding for one answer."""
    called = [c.name for c in reply.tool_calls]
    answer = _fold(reply.text)
    sources = [json.dumps(c.result, ensure_ascii=False) for c in reply.tool_calls]
    return CaseResult(
        case["id"],
        case["question"],
        reply.text,
        called,
        any(tool in called for tool in case["tools"]),
        [group for group in case["mentions"] if not any(_fold(option) in answer for option in group)],
        unsupported_numbers(reply.text, [*sources, case["question"], system_prompt]),
    )


def _report(results: list[CaseResult], model: str) -> str:
    yes_no = {True: "evet", False: "**hayır**"}

    def content(result: CaseResult) -> str:
        return "evet" if not result.missing else "**eksik:** " + "; ".join(" / ".join(g) for g in result.missing)

    rows = [
        f"| {r.id} | {r.question} | {', '.join(r.tools_called) or '–'} | {yes_no[r.tool_ok]} | {content(r)} "
        f"| {', '.join(r.unsupported) or 'yok'} |"
        for r in results
    ]
    answers = "\n\n".join(f"### {r.id}. {r.question}\n\n{r.answer}" for r in results)
    return f"""# Agent değerlendirmesi

> `make agent-eval` ile üretilir. Model: `{model}`. Veri sentetiktir. LLM çıktısı koşudan koşuya değişebilir.

**Sonuç: {sum(r.passed for r in results)}/{len(results)}** (doğru araç ve beklenen içerik birlikte)

| # | Soru | Çağrılan araçlar | Doğru araç | Beklenen içerik | Araçlarda bulunmayan sayı |
|---|---|---|---|---|---|
{chr(10).join(rows)}

## Yanıtlar

{answers}
"""


def main() -> int:
    if problem := setup_problem():
        print(problem, file=sys.stderr)
        return 1
    facility = load_facility()
    toolbox = Toolbox(load_readings(facility), facility)
    # Fill the cached detections before threads share the toolbox.
    _ = toolbox.balance_events, toolbox.forest_events, toolbox.specs

    def run(case: dict[str, Any]) -> CaseResult:
        agent = create_agent(toolbox)
        try:
            return score(case, agent.ask(case["question"]), agent.system)
        except AgentError as error:
            return score(case, AgentReply(f"(yanıt alınamadı: {error})"), agent.system)

    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(run, load_cases()))
    path = REPORTS_DIR / "agent_eval.md"
    path.write_text(_report(results, create_agent(toolbox).model), encoding="utf-8", newline="\n")
    print(f"{sum(r.passed for r in results)}/{len(results)} -> {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
