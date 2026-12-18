from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from aquatwin.balance import balance_residuals, volume_m3
from aquatwin.detect import Event, compute_signals, detect_mass_balance
from aquatwin.evaluate import score_events
from aquatwin.simulate import fault_labels, simulate


def test_mass_is_conserved_without_noise(facility):
    flows = simulate(facility, with_faults=False, with_noise=False)
    assert balance_residuals(flows, facility).abs().to_numpy().max() < 1e-9


def test_noisy_residual_is_centered_on_zero(facility):
    residual = balance_residuals(simulate(facility, with_faults=False), facility)
    assert (residual.mean().abs() < 0.25).all()


def test_leak_shows_up_only_in_its_own_balance(facility):
    flows = simulate(facility, with_noise=False)
    row = balance_residuals(flows, facility).loc["2026-11-05 12:00"]
    assert row["DISTRIBUTION"] == pytest.approx(4.0)
    assert row.drop("DISTRIBUTION").abs().max() < 1e-9


def test_missing_hours_count_at_the_measured_mean():
    assert volume_m3(pd.Series([2.0, np.nan, 4.0, np.nan])) == pytest.approx(12.0)
    assert volume_m3(pd.Series([np.nan, np.nan])) == 0.0


def test_demo_faults_are_found(facility, signals):
    score = score_events(detect_mass_balance(signals, facility), fault_labels(facility), signals.flows.index, facility)
    by_type = pd.DataFrame(score.labels).groupby("type")["diagnosed"].all()
    assert by_type["leak"] and by_type["spike"]


def test_unrelated_alarm_during_a_drift_is_not_a_detection(facility, signals):
    labels = fault_labels(facility).query("id == 'A4'")  # M05 drift
    when = signals.flows.index[signals.flows.index.get_loc("2026-11-18 14:00")]
    boiler_noise = Event("excess_use", "BOILER", "M07", when, when, when, 4.0)
    score = score_events([boiler_noise], labels, signals.flows.index, facility)
    assert not score.labels[0].detected
    assert score.false_alarms_per_day > 0


def test_fault_free_data_is_quiet(facility):
    """The criterion slow_k was chosen by: at most 2 false alarms per month on average (dev seeds)."""
    seeds = range(1, 6)
    alarms = sum(
        len(detect_mass_balance(compute_signals(simulate(facility, seed, with_faults=False), facility), facility))
        for seed in seeds
    )
    assert alarms / len(seeds) <= 2


def test_gap_at_shift_change_does_not_fabricate_a_balance_error(facility):
    readings = simulate(facility, with_faults=False)
    readings.loc["2026-11-15 23:00", facility.meters] = np.nan  # last quiet hour before Monday's start
    signals = compute_signals(readings, facility)
    around = signals.balance.loc["2026-11-15 22:00":"2026-11-16 00:00"]
    assert around.iloc[1].isna().all()
    assert not [e for e in detect_mass_balance(signals, facility) if str(e.start).startswith("2026-11-15 23")]


@pytest.mark.parametrize("module", ["balance", "detect", "tools", "agent"])
def test_detection_side_never_touches_labels(module):
    source = Path(__file__).parents[1].joinpath("src", "aquatwin", f"{module}.py").read_text(encoding="utf-8")
    for forbidden in ("anomalies.csv", "ANOMALIES_FILE", "fault_labels", ".faults"):
        assert forbidden not in source
