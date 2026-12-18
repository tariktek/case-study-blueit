"""Fault detection: explainable mass balance rules and an IsolationForest baseline.

This module never sees the injected fault labels.
"""

from dataclasses import dataclass, replace
from typing import Literal

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest

from aquatwin.balance import balance_residuals, demand_residuals, robust_z, volume_m3
from aquatwin.facility import DetectionConfig, Facility

Method = Literal["mass_balance", "isolation_forest"]
EventKind = Literal["leak", "meter_drift", "excess_use", "unclassified"]


@dataclass(frozen=True)
class Signals:
    """Everything the detectors derive from the raw readings."""

    flows: pd.DataFrame
    balance: pd.DataFrame
    demand: pd.DataFrame
    slow_z: pd.DataFrame  # balances and unit meters, trailing rolling median
    drift_z: pd.DataFrame  # same signals over a longer window, for meter faults only
    fast_z: pd.DataFrame  # unit meters, raw hourly


@dataclass(frozen=True)
class Event:
    """One detected fault. Hours start..end are inclusive; the alarm fires at alarm_time."""

    kind: EventKind
    location: str
    meter: str | None
    start: pd.Timestamp
    end: pd.Timestamp
    alarm_time: pd.Timestamp
    peak_z: float
    ambiguous_with: str | None = None

    def mask(self, index: pd.DatetimeIndex) -> np.ndarray:
        return np.asarray((index >= self.start) & (index <= self.end))


@dataclass(frozen=True)
class _Run:
    signal: str
    sign: int
    start: int
    end: int
    alarm: int
    peak: float


def compute_signals(readings: pd.DataFrame, facility: Facility) -> Signals:
    """Residuals and their robust z-scores. Missing hours stay NaN; the medians tolerate them."""
    cfg = facility.detection
    flows = readings
    balance = balance_residuals(flows, facility)
    demand = demand_residuals(flows, facility)
    # Meter error and process variability grow with flow, so thresholds apply to the
    # residual as a share of throughput. Otherwise quiet Sundays shrink the MAD and
    # ordinary weekday noise raises alarms.
    throughput = pd.DataFrame({name: flows[s.inputs].sum(axis=1, skipna=False) for name, s in facility.subsystems.items()})
    relative_demand = demand / (flows[demand.columns] - demand)
    relative = pd.concat([balance / throughput, relative_demand], axis=1)
    # Trailing (causal) window: a centered one would look into the future and flatter the delay metric.
    slow, drift = (
        relative.rolling(hours, min_periods=hours // 2 + 1).median() for hours in (cfg.slow_window_h, cfg.drift_window_h)
    )
    return Signals(flows, balance, demand, robust_z(slow), robust_z(drift), robust_z(relative_demand))


def _runs(z: pd.Series, sign: int, k: float, min_len: int, merge_gap: int) -> list[_Run]:
    """Stretches where sign*z > k for at least min_len hours; close neighbours are merged."""
    over = (sign * z > k).to_numpy()
    edges = np.flatnonzero(np.diff(np.concatenate([[False], over, [False]]).astype(int)))
    stretches = [(a, b - 1) for a, b in zip(edges[::2], edges[1::2], strict=True) if b - a >= min_len]
    runs: list[_Run] = []
    for start, end in stretches:
        peak = float(np.nanmax(np.abs(z.to_numpy()[start : end + 1])))
        if runs and start - runs[-1].end - 1 <= merge_gap:
            last = runs.pop()
            runs.append(_Run(last.signal, sign, last.start, end, last.alarm, max(last.peak, peak)))
        else:
            runs.append(_Run(str(z.name), sign, start, end, start + min_len - 1, peak))
    return runs


def _overlap(a: _Run, b: _Run) -> int:
    return max(0, min(a.end, b.end) - max(a.start, b.start) + 1)


def _length(run: _Run) -> int:
    return run.end - run.start + 1


def detect_mass_balance(signals: Signals, facility: Facility, cfg: DetectionConfig | None = None) -> list[Event]:
    """Diagnose faults from which balances break, in which direction.

    - Water vanishes from one zone only                      -> leak in that zone
    - Two neighbouring zones break with opposite signs       -> the meter they share is wrong
    - A unit draws more than production explains, balances
      stay closed                                            -> excess use (water reached the drain)
    """
    cfg = cfg or facility.detection
    index = signals.flows.index

    def all_runs(z: pd.DataFrame) -> dict[str, list[_Run]]:
        return {
            name: [
                run
                for sign in (1, -1)
                for run in _runs(z[name], sign, cfg.slow_k, cfg.slow_min_consecutive_h, cfg.merge_gap_h)
            ]
            for name in z
        }

    slow = all_runs(signals.slow_z)
    # Meter faults creep in, so they may also show up only on the longer window. Leaks do
    # not use it: its long tail would smear their end time.
    either = all_runs(signals.slow_z.where(signals.slow_z.abs() >= signals.drift_z.abs(), signals.drift_z))
    events: list[Event] = []
    used_demand: set[_Run] = set()

    def add(kind: EventKind, location: str, meter: str | None, runs: list[_Run], ambiguous: str | None = None) -> None:
        events.append(
            Event(
                kind,
                location,
                meter,
                index[min(r.start for r in runs)],
                index[max(r.end for r in runs)],
                index[min(r.alarm for r in runs)],
                round(max(r.peak for r in runs), 1),
                ambiguous,
            )
        )

    def unit_evidence(meter: str, sign: int, runs: list[_Run]) -> list[_Run]:
        found = [d for d in slow[meter] if d.sign == sign and any(_overlap(d, r) for r in runs)]
        used_demand.update(found)
        return found

    def strongest_unit(meters: list[str], sign: int, runs: list[_Run]) -> tuple[str, float]:
        lo, hi = min(r.start for r in runs), max(r.end for r in runs)
        means = sign * signals.slow_z[meters].iloc[lo : hi + 1].mean()
        return str(means.idxmax()), float(means.max())

    # 1. Meter faults: opposite signs on both sides of a shared meter.
    zones = list(facility.subsystems.items())
    paired: set[_Run] = set()
    for (up_name, up), (down_name, down) in zip(zones, zones[1:], strict=False):
        shared = [m for m in up.outputs if m in down.inputs]
        for a in either[up_name]:
            for b in either[down_name]:
                # One broken balance backs one diagnosis only.
                if a in paired or b in paired or a.sign == b.sign:
                    continue
                if _overlap(a, b) < cfg.pair_overlap_min * min(_length(a), _length(b)):
                    continue
                # An under-reading meter hides outflow upstream (+) and inflow downstream (-).
                reading_sign = -a.sign
                units = [m for m in shared if m in signals.demand]
                meter = strongest_unit(units, reading_sign, [a, b])[0] if units else shared[0]
                extra = unit_evidence(meter, reading_sign, [a, b]) if units else []
                add("meter_drift", facility.node_of(meter), meter, [a, b, *extra])
                paired.update((a, b))

    # 2. Single broken balances.
    for name, zone in zones:
        for run in slow[name]:
            if any(p.signal == run.signal and p.sign == run.sign and _overlap(p, run) for p in paired):
                continue
            # First and last meters have no second balance to confirm them.
            boundary = {"SUPPLY": zone.inputs, "TREATMENT": zone.outputs}.get(name)
            if run.sign < 0:
                # Water cannot appear from nowhere, so only a meter can explain a negative residual.
                meter = boundary[0] if boundary else None
                add("meter_drift", facility.node_of(meter) if meter else name, meter, [run])
                continue
            location, extra = name, []
            if name == "PROCESS":
                meter, strength = strongest_unit(zone.inputs, 1, [run])
                if strength >= cfg.unit_localise_z:
                    location, extra = facility.node_of(meter), unit_evidence(meter, 1, [run])
            add("leak", location, None, [run, *extra], "/".join(boundary) if boundary else None)

    # 3. Unit demand that the balances do not explain.
    covered = [(e.mask(index), e) for e in events]
    for meter, node in facility.unit_meters.items():
        fast = _runs(signals.fast_z[meter], 1, cfg.fast_k, cfg.fast_min_consecutive_h, cfg.merge_gap_h)
        leftovers = [r for r in slow[meter] if r not in used_demand]
        for run in fast + [r for r in leftovers if r.sign > 0 and not any(_overlap(r, f) for f in fast)]:
            if not any(mask[run.start : run.end + 1].any() and e.location == node for mask, e in covered):
                add("excess_use", node, meter, [run])
        for run in (r for r in leftovers if r.sign < 0):
            # Reads low but the balances cannot confirm it yet: early or small meter drift.
            if not any(mask[run.start : run.end + 1].any() and e.location == node for mask, e in covered):
                add("meter_drift", node, meter, [run], "gerçek tüketim düşüşü")
    return _merge_events(events, pd.Timedelta(hours=cfg.merge_gap_h + 1))


def _merge_events(events: list[Event], max_step: pd.Timedelta) -> list[Event]:
    """Join events with the same diagnosis that overlap or nearly touch."""
    merged: list[Event] = []
    for event in sorted(events, key=lambda e: (e.kind, e.location, e.start)):
        last = merged[-1] if merged else None
        if last and (last.kind, last.location) == (event.kind, event.location) and event.start - last.end <= max_step:
            merged[-1] = replace(
                last,
                end=max(last.end, event.end),
                alarm_time=min(last.alarm_time, event.alarm_time),
                peak_z=max(last.peak_z, event.peak_z),
                # Stays ambiguous only if no merged part was confirmed.
                ambiguous_with=last.ambiguous_with and event.ambiguous_with,
            )
        else:
            merged.append(event)
    return sorted(merged, key=lambda e: (e.start, e.location))


def isolation_forest_scores(signals: Signals, facility: Facility) -> pd.Series:
    """Unsupervised anomaly score per hour (higher = more abnormal)."""
    cfg = facility.detection.isolation_forest
    index = signals.flows.index
    residuals = pd.concat([signals.balance, signals.demand.add_suffix("_demand")], axis=1)
    rolling = residuals.rolling(cfg.rolling_window_h, min_periods=1)
    features = pd.concat(
        [
            signals.flows,
            residuals,
            rolling.mean().add_suffix("_mean"),
            rolling.std().fillna(0).add_suffix("_std"),
        ],
        axis=1,
    ).assign(hour=index.hour, weekday=index.day_of_week)
    features = features.fillna(features.median())
    model = IsolationForest(n_estimators=cfg.n_estimators, random_state=facility.seed).fit(features.to_numpy())
    return pd.Series(-model.score_samples(features.to_numpy()), index=index, name="score")


def detect_isolation_forest(
    signals: Signals, facility: Facility, scores: pd.Series | None = None, contamination: float | None = None
) -> list[Event]:
    """Flag the top `contamination` share of hours and group them into events.

    The forest has no notion of fault type; the location is only a hint (largest residual).
    """
    cfg = facility.detection
    scores = isolation_forest_scores(signals, facility) if scores is None else scores
    share = cfg.isolation_forest.contamination if contamination is None else contamination
    flagged = (scores > scores.quantile(1 - share)).astype(float)
    index = signals.flows.index
    events = []
    for run in _runs(flagged, 1, 0.5, 1, cfg.merge_gap_h):
        window = signals.slow_z.iloc[run.start : run.end + 1].abs().mean().fillna(0)  # NaN while the window fills
        hint = str(window.idxmax())
        is_unit = hint in facility.unit_meters
        events.append(
            Event(
                "unclassified",
                facility.node_of(hint) if is_unit else hint,
                hint if is_unit else None,
                index[run.start],
                index[run.end],
                index[run.alarm],
                round(float(window.max()), 1),
            )
        )
    return events


def event_volume_m3(event: Event, signals: Signals, window: np.ndarray | None = None) -> float:
    """Water attributed to an event (m3), optionally restricted to a boolean window.

    Leaks use the balance residual, excess use the demand residual. Meter drift
    moves numbers, not water, so it is 0.
    """
    mask = event.mask(signals.flows.index)
    if window is not None:
        mask = mask & window
    if event.kind == "leak":
        zone = event.location if event.location in signals.balance else "PROCESS"
        series = signals.balance[zone]
    elif event.kind == "excess_use":
        series = signals.demand[event.meter]
    else:
        return 0.0
    return max(volume_m3(series[mask]), 0.0)
