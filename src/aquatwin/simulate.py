"""Synthetic meter data with controlled fault injection."""

from pathlib import Path

import numpy as np
import pandas as pd

from aquatwin.facility import DATA_DIR, Facility, Fault, NoiseSpec, load_facility

READINGS_FILE = "readings.csv"
ANOMALIES_FILE = "anomalies.csv"


def _ar1(rng: np.random.Generator, n: int, spec: NoiseSpec) -> np.ndarray:
    """Zero-mean AR(1) noise with stationary standard deviation spec.std."""
    shocks = rng.normal(0, spec.std * np.sqrt(1 - spec.ar1**2), n)
    out = np.empty(n)
    out[0] = rng.normal(0, spec.std)
    for i in range(1, n):
        out[i] = spec.ar1 * out[i - 1] + shocks[i]
    return out


def _fault_window(index: pd.DatetimeIndex, fault: Fault) -> np.ndarray:
    start = pd.Timestamp(fault.start, tz=index.tz)
    return np.asarray((index >= start) & (index < start + pd.Timedelta(hours=fault.hours)))


def _production(facility: Facility, index: pd.DatetimeIndex, rng: np.random.Generator) -> np.ndarray:
    sim = facility.simulation
    load = np.empty(len(index))
    for i, ts in enumerate(index):
        day = {5: sim.shift_load.saturday, 6: sim.shift_load.sunday}.get(ts.weekday(), sim.shift_load.weekday)
        load[i] = day.day if 6 <= ts.hour < 14 else day.evening if 14 <= ts.hour < 22 else day.night
    return np.clip(sim.capacity_kgph * load * (1 + _ar1(rng, len(index), sim.production_noise)), 0, None)


def simulate(
    facility: Facility, seed: int | None = None, with_faults: bool = True, with_noise: bool = True
) -> pd.DataFrame:
    """Hourly production (kg/h) and one column per meter (m3/h).

    with_noise=False also freezes loss variability, so the balance closes exactly.
    """
    sim = facility.simulation
    rng = np.random.default_rng(facility.seed if seed is None else seed)
    index = pd.date_range(sim.start, periods=sim.days * 24, freq="h", tz=facility.timezone, name="timestamp")
    n = len(index)
    faults = facility.faults if with_faults else []

    production_kgph = _production(facility, index, rng)

    # Water each unit needs, plus open-valve spikes: both pass the unit and reach the drain.
    drained = {}
    for unit, demand in sim.demand.items():
        variability = _ar1(rng, n, sim.demand_noise)
        drained[unit] = demand.base_m3h + demand.specific_l_per_kg / 1000 * production_kgph * (1 + variability)
    normal_use = {unit: flow.copy() for unit, flow in drained.items()}
    leaks = {loc: np.zeros(n) for loc in [*facility.nodes, *facility.subsystems]}
    for fault in faults:
        window = _fault_window(index, fault)
        if fault.type == "spike":
            drained[fault.node] = drained[fault.node] + fault.magnitude * window
        elif fault.type == "leak":
            leaks[fault.node] += fault.magnitude * window

    # A leak downstream of a unit meter is drawn through that meter but never reaches the drain.
    unit_in = {unit: drained[unit] + leaks[unit] for unit in drained}
    header = sum(unit_in.values()) + leaks["DISTRIBUTION"]
    intake = header + leaks["SUPPLY"]

    loss_noise = rng.normal(0, sim.loss_variability_std, (3, n)) if with_noise else np.zeros((3, n))
    swing = sim.evaporation_daily_swing * np.sin(2 * np.pi * (index.hour.to_numpy() - 9) / 24) if with_noise else 0.0
    losses = facility.expected_losses
    evaporation = losses.cooling_evaporation_drift_ratio * normal_use["COOLING_TOWER"] * (1 + swing + 0.5 * loss_noise[0])
    steam = losses.boiler_steam_ratio * normal_use["BOILER"] * (1 + loss_noise[1])
    moisture = losses.product_moisture_m3_per_kg * production_kgph * (1 + loss_noise[2])
    wwtp_in = sum(drained.values()) - evaporation - steam - moisture - leaks["PROCESS"]
    discharge = wwtp_in * (1 - losses.sludge_ratio) - leaks["TREATMENT"]

    true_flow = {
        "MAINS": intake * (1 - sim.well_share),
        "WELL": intake * sim.well_share,
        "SOFTENING": header,
        **unit_in,
        "WWTP": wwtp_in,
        "DISCHARGE": discharge,
    }

    readings = pd.DataFrame({"production_kgph": production_kgph}, index=index)
    for node, spec in facility.nodes.items():
        noise = rng.normal(0, sim.meter_noise_std[spec.meter], n)
        gaps = rng.random(n) < sim.missing_rate
        reading = true_flow[node] * (1 + noise if with_noise else 1)
        for fault in faults:
            if fault.type == "drift" and fault.meter == spec.meter:
                window = _fault_window(index, fault)
                ramp = np.zeros(n)
                ramp[window] = np.linspace(0, fault.magnitude, window.sum())
                reading = reading * (1 + ramp)
        readings[spec.meter] = np.where(gaps & with_noise, np.nan, np.clip(reading, 0, None))
    return readings


def fault_labels(facility: Facility) -> pd.DataFrame:
    """Ground-truth fault table (end is exclusive)."""
    rows = []
    for fault in facility.faults:
        start = pd.Timestamp(fault.start, tz=facility.timezone)
        rows.append(
            {
                "id": fault.id,
                "type": fault.type,
                "node": fault.node,
                "meter": fault.meter,
                "start": start,
                "end": start + pd.Timedelta(hours=fault.hours),
                "magnitude": fault.magnitude,
            }
        )
    return pd.DataFrame(rows)


def load_readings(facility: Facility, data_dir: Path = DATA_DIR) -> pd.DataFrame:
    """Read data/readings.csv back into the frame simulate() returns."""
    path = data_dir / READINGS_FILE
    if not path.exists():
        raise FileNotFoundError(f"{path} not found. Run `make data` first.")
    frame = pd.read_csv(path, index_col="timestamp")
    frame.index = pd.DatetimeIndex(pd.to_datetime(frame.index, utc=True)).tz_convert(facility.timezone)
    frame.index.freq = "h"
    return frame.rename(columns=lambda c: c.removesuffix("_flow_m3h"))


def main() -> None:
    facility = load_facility()
    DATA_DIR.mkdir(exist_ok=True)
    readings = simulate(facility)
    readings.rename(columns={m: f"{m}_flow_m3h" for m in facility.meters}).round(4).to_csv(DATA_DIR / READINGS_FILE)
    fault_labels(facility).to_csv(DATA_DIR / ANOMALIES_FILE, index=False)
    print(f"{len(readings)} hours, {len(facility.faults)} injected faults -> {DATA_DIR}")


if __name__ == "__main__":
    main()
