import json

import pytest
from pydantic import ValidationError

from aquatwin.agent_eval import load_cases
from aquatwin.facility import LIMITS_PATH, Facility
from aquatwin.simulate import simulate
from aquatwin.tools import Toolbox, ToolError

MONTH = {"start": "2026-11-01", "end": "2026-11-30"}


@pytest.fixture(scope="module")
def toolbox(facility: Facility) -> Toolbox:
    return Toolbox(simulate(facility), facility)


@pytest.mark.parametrize("case", load_cases(), ids=lambda c: f"q{c['id']}")
def test_reference_call_contains_the_expected_answer(toolbox, case):
    reference = case["reference"]
    result = toolbox.call(reference["tool"], reference["arguments"])
    for key, value in reference.get("fields", {}).items():
        assert result[key] == (pytest.approx(value, abs=0.2) if isinstance(value, float) else value)
    if "event" in reference:
        assert any(reference["event"].items() <= event.items() for event in result["events"])


@pytest.mark.parametrize(
    ("name", "arguments"),
    [
        ("get_facility_graph", {}),
        ("get_timeseries", {"meter": "M05", **MONTH}),
        ("get_timeseries", {"meter": "M05", "agg": "daily", **MONTH}),
        ("mass_balance", {"location": "FACILITY", **MONTH}),
        ("detect_anomalies", MONTH),
        ("detect_anomalies", {"method": "isolation_forest", **MONTH}),
        ("get_discharge_limits", {}),
        ("simulate_recovery", {"source_node": "WASHING", "ratio": 0.3}),
    ],
)
def test_results_are_small_json(toolbox, name, arguments):
    text = json.dumps(toolbox.call(name, arguments), ensure_ascii=False, allow_nan=False)
    assert len(text) < 4000


@pytest.mark.parametrize("zone", ["FACILITY", "SUPPLY", "DISTRIBUTION", "PROCESS", "TREATMENT"])
def test_balance_volumes_add_up(toolbox, zone):
    r = toolbox.call("mass_balance", {"location": zone, **MONTH})
    assert r["inflow_m3"] - r["outflow_m3"] - r["expected_loss_m3"] == pytest.approx(r["unexplained_m3"], abs=0.3)


def test_event_volume_is_limited_to_the_requested_period(toolbox):
    whole = toolbox.call("detect_anomalies", {"start": "2026-11-25", "end": "2026-11-27"})
    day = toolbox.call("detect_anomalies", {"start": "2026-11-26", "end": "2026-11-26"})
    assert 0 < day["total_leak_m3"] < whole["total_leak_m3"]


def test_weekly_deviation_exposes_the_drifting_meter(toolbox):
    def weekly(meter):
        return dict(toolbox.call("get_timeseries", {"meter": meter, **MONTH})["weekly_deviation_pct"])

    week = "2026-11-15/2026-11-21"
    assert weekly("M05")[week] < -4
    assert all(abs(weekly(meter)[week]) < 2 for meter in ("M04", "M06", "M07"))


def test_bare_end_date_covers_the_whole_day(toolbox):
    assert toolbox.call("get_timeseries", {"meter": "M01", "start": "2026-11-12", "end": "2026-11-12"})["period"]["hours"] == 24


def test_bad_input_is_reported_not_swallowed(toolbox):
    with pytest.raises(ToolError, match="veri yok"):
        toolbox.call("detect_anomalies", {"start": "2027-01-01", "end": "2027-01-02"})
    with pytest.raises(ToolError, match="Tarih okunamadı"):
        toolbox.call("detect_anomalies", {"start": "dün", "end": "bugün"})
    with pytest.raises(ValidationError):
        toolbox.call("get_timeseries", {"meter": "M10", **MONTH})
    with pytest.raises(ToolError, match="ratio"):
        toolbox.call("simulate_recovery", {"source_node": "WASHING", "ratio": 30})


def test_limits_lookup_handles_turkish_case(toolbox):
    for spelling in ("KOİ", "koi", "Koı", "kimyasal oksijen ihtiyacı"):
        assert toolbox.call("get_discharge_limits", {"parameter": spelling})["limits"][0]["max"] == 300
    with pytest.raises(ToolError, match="bu tabloda yok"):
        toolbox.call("get_discharge_limits", {"parameter": "nikel"})


def test_every_limit_has_a_value_and_the_file_names_its_source(facility):
    data = json.loads(LIMITS_PATH.read_text(encoding="utf-8"))
    assert data["source"]["annex_url"].startswith("https://www.mevzuat.gov.tr/")
    assert facility.discharge_table in data["tables"]
    for table in data["tables"].values():
        assert all(row["max"] is not None for row in table["limits"])


def test_recovery_scales_with_ratio(toolbox):
    low, high = (toolbox.call("simulate_recovery", {"source_node": "WASHING", "ratio": r}) for r in (0.2, 0.4))
    assert high["saving_m3_per_month"] == pytest.approx(2 * low["saving_m3_per_month"], abs=1)
