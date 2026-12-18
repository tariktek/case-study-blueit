"""The 3D view payload: JSON-safe, aligned with the period, and faithful to the readings."""

import json

import pandas as pd

from aquatwin.detect import Event
from aquatwin.plant_view import plant_payload


def frame(facility, hours=48):
    index = pd.date_range("2026-11-01", periods=hours, freq="h", tz=facility.timezone)
    return pd.DataFrame({meter: 10.04 for meter in facility.meters}, index=index)


def event(facility, start, end):
    start, end = (pd.Timestamp(t, tz=facility.timezone) for t in (start, end))
    return Event("leak", "SUPPLY", None, start, end, start, 5.0)


def test_missing_readings_stay_null_and_payload_is_strict_json(facility):
    flows = frame(facility)
    flows.iloc[3, flows.columns.get_loc("M05")] = float("nan")
    payload = plant_payload(facility, flows, [])
    json.dumps(payload, allow_nan=False)
    assert payload["flows"]["M05"][2:5] == [10.0, None, 10.0]
    assert payload["hours"] == 48 and payload["kinds"] == {}
    assert pd.Timestamp(payload["start_ms"], unit="ms", tz="UTC") == flows.index[0]


def test_events_are_clipped_to_the_period(facility):
    events = [event(facility, "2026-11-02 20:00", "2026-11-05 00:00"), event(facility, "2026-11-09", "2026-11-10")]
    shown = plant_payload(facility, frame(facility), events)["events"]
    assert [(e["start"], e["end"]) for e in shown] == [(44, 47)]


def test_every_event_location_exists_in_the_scene(facility):
    payload = plant_payload(facility, frame(facility), [])
    assert {n["id"] for n in payload["nodes"]} == set(facility.nodes)
    assert {z["id"] for z in payload["zones"]} == set(facility.subsystems)
