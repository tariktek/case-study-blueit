import pandas as pd

from aquatwin.simulate import fault_labels, simulate


def test_same_seed_same_data(facility):
    pd.testing.assert_frame_equal(simulate(facility, 7), simulate(facility, 7))
    assert not simulate(facility, 7).equals(simulate(facility, 8))


def test_shape_and_missing_rate(facility):
    readings = simulate(facility)
    assert len(readings) == 720
    assert str(readings.index.tz) == "Europe/Istanbul"
    missing = readings[facility.meters].isna().to_numpy().mean()
    assert 0.005 < missing < 0.02


def test_each_fault_type_at_least_twice(facility):
    labels = fault_labels(facility)
    assert (labels["type"].value_counts() >= 2).all()
    assert 6 <= len(labels) <= 8


def test_leak_is_drawn_upstream_but_never_reaches_the_drain(facility):
    faulty = simulate(facility, with_noise=False)
    clean = simulate(facility, with_noise=False, with_faults=False)
    delta = (faulty - clean).loc["2026-11-26 12:00"]  # 4.5 m3/h leak after the washing meter
    assert abs(delta["M05"] - 4.5) < 1e-9
    assert abs(delta["M03"] - 4.5) < 1e-9
    assert abs(delta["M08"]) < 1e-9
