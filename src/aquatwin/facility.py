"""Facility model: config loading and the water flow graph."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

import networkx as nx
import yaml
from pydantic import BaseModel, ConfigDict

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "config" / "facility.yaml"
LIMITS_PATH = ROOT / "config" / "discharge_limits.json"
DATA_DIR = ROOT / "data"
REPORTS_DIR = ROOT / "reports"


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Node(_Model):
    label: str
    meter: str
    pos: tuple[float, float]


class Subsystem(_Model):
    label: str
    inputs: list[str]
    outputs: list[str]


class ExpectedLosses(_Model):
    cooling_evaporation_drift_ratio: float
    boiler_steam_ratio: float
    product_moisture_m3_per_kg: float
    sludge_ratio: float


class NoiseSpec(_Model):
    std: float
    ar1: float


class ShiftLoad(_Model):
    day: float
    evening: float
    night: float


class WeekLoad(_Model):
    weekday: ShiftLoad
    saturday: ShiftLoad
    sunday: ShiftLoad


class Demand(_Model):
    base_m3h: float
    specific_l_per_kg: float


class SimulationConfig(_Model):
    start: str
    days: int
    capacity_kgph: float
    well_share: float
    shift_load: WeekLoad
    production_noise: NoiseSpec
    demand: dict[str, Demand]
    demand_noise: NoiseSpec
    loss_variability_std: float
    evaporation_daily_swing: float
    meter_noise_std: dict[str, float]
    missing_rate: float


class Fault(_Model):
    id: str
    type: Literal["leak", "spike", "drift"]
    node: str
    meter: str | None
    start: str
    hours: int
    magnitude: float


class IsolationForestConfig(_Model):
    n_estimators: int
    contamination: float
    rolling_window_h: int


class DetectionConfig(_Model):
    slow_window_h: int
    slow_k: float
    slow_min_consecutive_h: int
    drift_window_h: int
    fast_k: float
    fast_min_consecutive_h: int
    merge_gap_h: int
    pair_overlap_min: float
    unit_localise_z: float
    isolation_forest: IsolationForestConfig


class EvaluationConfig(_Model):
    robustness_seeds: list[int]
    slow_k_grid: list[float]
    contamination_grid: list[float]


class Facility(_Model):
    """Validated contents of config/facility.yaml."""

    seed: int
    timezone: str
    nodes: dict[str, Node]
    edges: list[tuple[str, str]]
    subsystems: dict[str, Subsystem]
    expected_losses: ExpectedLosses
    simulation: SimulationConfig
    faults: list[Fault]
    detection: DetectionConfig
    evaluation: EvaluationConfig
    discharge_table: str

    @property
    def meters(self) -> list[str]:
        return [n.meter for n in self.nodes.values()]

    @property
    def unit_meters(self) -> dict[str, str]:
        """Meter -> node for the units whose demand follows production."""
        return {self.nodes[n].meter: n for n in self.simulation.demand}

    def node_of(self, meter: str) -> str:
        return next(name for name, n in self.nodes.items() if n.meter == meter)

    def label(self, location: str) -> str:
        """Turkish display name of a node, subsystem or meter."""
        if location in self.nodes:
            return self.nodes[location].label
        if location in self.subsystems:
            return self.subsystems[location].label
        return f"{location} ({self.nodes[self.node_of(location)].label})"


@lru_cache
def load_facility(path: Path = CONFIG_PATH) -> Facility:
    """Load and validate the facility config."""
    return Facility.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


def build_graph(facility: Facility) -> nx.DiGraph:
    """Directed flow graph with label and meter on every node."""
    graph = nx.DiGraph()
    for name, node in facility.nodes.items():
        graph.add_node(name, label=node.label, meter=node.meter, pos=node.pos)
    graph.add_edges_from(facility.edges)
    if not nx.is_directed_acyclic_graph(graph):
        raise ValueError("Facility graph must be acyclic")
    return graph
