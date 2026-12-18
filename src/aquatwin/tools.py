"""Agent tools: plain functions with small, JSON-serialisable results.

Every number the agent may quote is computed here. No Streamlit or LLM imports.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from functools import cached_property
from typing import Any, Literal

import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field

from aquatwin.balance import expected_losses, volume_m3
from aquatwin.detect import (
    Event,
    Method,
    Signals,
    compute_signals,
    detect_isolation_forest,
    detect_mass_balance,
    event_volume_m3,
)
from aquatwin.facility import LIMITS_PATH, Facility, build_graph

MAX_SERIES_POINTS = 24
MAX_EVENTS = 15

MeterId = Literal["M01", "M02", "M03", "M04", "M05", "M06", "M07", "M08", "M09"]
Location = Literal[
    "FACILITY", "SUPPLY", "DISTRIBUTION", "PROCESS", "TREATMENT",
    "MAINS", "WELL", "SOFTENING", "DYEING", "WASHING", "COOLING_TOWER", "BOILER", "WWTP", "DISCHARGE",
]  # fmt: skip


class ToolError(ValueError):
    """A problem the model can fix by changing its input."""


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Window(_Input):
    start: str = Field(description="Başlangıç, dahil. ISO biçimi, Europe/Istanbul: 2026-11-12 veya 2026-11-12T22:00")
    end: str = Field(description="Bitiş, dahil. Yalnız tarih verilirse o günün sonuna kadar.")


class GraphInput(_Input):
    pass


class TimeseriesInput(_Window):
    meter: MeterId
    agg: Literal["hourly", "daily"] = Field("hourly", description="Uzun dönemler için daily kullan.")


class MassBalanceInput(_Window):
    location: Location = Field(description="Alt sistem, düğüm veya tüm tesis için FACILITY.")


class DetectInput(_Window):
    method: Method = Field(
        "mass_balance", description="Normalde mass_balance. isolation_forest yalnız karşılaştırma içindir."
    )


class LimitsInput(_Input):
    parameter: str | None = Field(None, description="Ör. KOİ, pH, Renk. Boş bırakılırsa tüm tablo döner.")


class RecoveryInput(_Input):
    source_node: Literal["DYEING", "WASHING", "COOLING_TOWER", "BOILER"]
    ratio: float = Field(description="Geri kazanılan pay, 0 ile 1 arası (yüzde 30 için 0.3).")


@dataclass(frozen=True)
class ToolSpec:
    """Name, Turkish description for the model, input schema and handler."""

    name: str
    description: str
    input_model: type[BaseModel]
    handler: Callable[..., dict[str, Any]]

    def schema(self) -> dict[str, Any]:
        """Tool definition in the Claude API format."""
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": self.input_model.model_json_schema(),
        }


def _r(value: float, digits: int = 1) -> float | None:
    return None if pd.isna(value) else round(float(value), digits)


def _iso(ts: pd.Timestamp) -> str:
    return ts.strftime("%Y-%m-%dT%H:%M")


def _fold(text: str) -> str:
    """Case-insensitive comparison that treats Turkish dotted and dotless i alike."""
    return text.strip().replace("İ", "i").replace("I", "i").replace("ı", "i").lower()


class Toolbox:
    """The agent's tools bound to one set of readings."""

    def __init__(self, readings: pd.DataFrame, facility: Facility) -> None:
        self.facility = facility
        self.signals: Signals = compute_signals(readings, facility)
        self.index = self.signals.flows.index

    @cached_property
    def balance_events(self) -> list[Event]:
        return detect_mass_balance(self.signals, self.facility)

    @cached_property
    def forest_events(self) -> list[Event]:
        return detect_isolation_forest(self.signals, self.facility)

    def window(self, start: str, end: str) -> np.ndarray:
        """Boolean mask for an inclusive period; a bare end date covers that whole day."""
        try:
            lo, hi = (self._localise(pd.Timestamp(text)) for text in (start, end))
        except ValueError as error:
            raise ToolError(f"Tarih okunamadı: {error}") from error
        if len(end.strip()) <= len("2026-11-12"):
            hi += pd.Timedelta(hours=23)
        mask = np.asarray((self.index >= lo) & (self.index <= hi))
        if not mask.any():
            raise ToolError(f"Bu aralıkta veri yok. Veri {_iso(self.index[0])} ile {_iso(self.index[-1])} arasında.")
        return mask

    def _localise(self, ts: pd.Timestamp) -> pd.Timestamp:
        return ts.tz_localize(self.index.tz) if ts.tzinfo is None else ts.tz_convert(self.index.tz)

    def _period(self, mask: np.ndarray) -> dict[str, Any]:
        hours = self.index[mask]
        return {"start": _iso(hours[0]), "end": _iso(hours[-1]), "hours": int(mask.sum())}

    # --- tools -----------------------------------------------------------

    def get_facility_graph(self) -> dict[str, Any]:
        """Nodes, pipes, meters and the zones a balance can be closed on."""
        graph = build_graph(self.facility)
        return {
            "nodes": [{"node": n, "label": d["label"], "meter": d["meter"]} for n, d in graph.nodes(data=True)],
            "edges": [f"{a} -> {b}" for a, b in graph.edges],
            "subsystems": [
                {"subsystem": name, "label": s.label, "inflow_meters": s.inputs, "outflow_meters": s.outputs}
                for name, s in self.facility.subsystems.items()
            ],
            "data_period": self._period(np.ones(len(self.index), dtype=bool)),
            "synthetic_data": True,
        }

    def get_timeseries(self, meter: str, start: str, end: str, agg: str = "hourly") -> dict[str, Any]:
        """Summary statistics and a thinned series for one meter."""
        mask = self.window(start, end)
        flow = self.signals.flows[meter][mask]
        result: dict[str, Any] = {
            "meter": meter,
            "location": self.facility.label(meter),
            "period": self._period(mask),
            "mean_flow_m3h": _r(flow.mean()),
            "min_flow_m3h": _r(flow.min()),
            "max_flow_m3h": _r(flow.max()),
            "max_at": _iso(flow.idxmax()) if flow.notna().any() else None,
            "total_volume_m3": _r(volume_m3(flow)),
            "missing_hours": int(flow.isna().sum()),
        }
        if meter in self.signals.demand:
            result |= self._demand_summary(meter, mask)
            if len(flow) > 7 * 24:
                result["weekly_deviation_pct"] = self._weekly_deviation(meter, mask)
        if agg == "daily":
            series = flow.resample("D").apply(volume_m3)
            result["series_unit"] = "m3/gün"
        else:
            step = int(np.ceil(len(flow) / MAX_SERIES_POINTS))
            series = flow.resample(f"{step}h", origin="start").mean()
            result["series_unit"] = f"m3/h, {step} saatlik ortalama"
        result["series"] = [[_iso(ts), _r(v)] for ts, v in series.items()]
        return result

    def _demand_summary(self, meter: str, mask: np.ndarray) -> dict[str, Any]:
        """Metered volume against what production explains."""
        deviation = volume_m3(self.signals.demand[meter][mask])
        expected = volume_m3(self.signals.flows[meter][mask]) - deviation
        return {
            "production_based_expected_m3": _r(expected),
            "deviation_from_expected_m3": _r(deviation),
            "deviation_from_expected_pct": _r(100 * deviation / expected) if expected else None,
        }

    def _weekly_deviation(self, meter: str, mask: np.ndarray) -> list[list[Any]]:
        """Deviation per 7-day block. Averaging a week exposes slow drift that stays below the alarm."""
        starts = np.flatnonzero(mask)[:: 7 * 24]
        rows = []
        for start in starts:
            block = mask.copy()
            block[:start] = block[start + 7 * 24 :] = False
            first, last = self.index[block][0], self.index[block][-1]
            pct = self._demand_summary(meter, block)["deviation_from_expected_pct"]
            rows.append([f"{first:%Y-%m-%d}/{last:%Y-%m-%d}", pct])
        return rows

    def mass_balance(self, location: str, start: str, end: str) -> dict[str, Any]:
        """Water in, water out, expected loss and what stays unexplained."""
        mask = self.window(start, end)
        if location in self.facility.nodes:
            return self._node_balance(location, mask)

        balance = self.signals.balance[mask]
        losses = expected_losses(self.signals.flows, self.facility)[mask]
        zones = self.facility.subsystems
        result: dict[str, Any] = {"location": location, "period": self._period(mask)}
        if location == "FACILITY":
            first, *_, last = zones.values()
            inputs, outputs = first.inputs, last.outputs
            residual, loss = balance.sum(axis=1, skipna=False), losses.sum(axis=1, skipna=False)
            result["label"] = "Tüm tesis"
            # The whole-site residual is the sum of its zones, so show where it comes from.
            result["unexplained_by_subsystem_m3"] = {name: _r(volume_m3(balance[name])) for name in zones}
        else:
            inputs, outputs = zones[location].inputs, zones[location].outputs
            residual, loss = balance[location], losses[location]
            result["label"] = self.facility.label(location)

        flows = self.signals.flows[mask]
        # Blank every term where any meter is missing, so the four volumes add up.
        valid = residual.notna()
        total_in, total_out, total_loss = (
            volume_m3(term.where(valid)) for term in (flows[inputs].sum(axis=1), flows[outputs].sum(axis=1), loss)
        )
        unexplained = volume_m3(residual)
        return result | {
            "inflow_m3": _r(total_in),
            "outflow_m3": _r(total_out),
            "expected_loss_m3": _r(total_loss),
            "unexplained_m3": _r(unexplained),
            "unexplained_pct_of_inflow": _r(100 * unexplained / total_in) if total_in else None,
            "unexplained_mean_m3h": _r(residual.mean(), 2),
            "hours_filled_with_mean": int((~valid).sum()),
            "note": "Açıklanamayan hacim ölçüm gürültüsünü ve sayaç sapmasını da içerir. Kaçak kararı için "
            "detect_anomalies kullan.",
        }

    def _node_balance(self, node: str, mask: np.ndarray) -> dict[str, Any]:
        """A node has one meter, so compare it with production instead of closing a balance."""
        meter = self.facility.nodes[node].meter
        volume = volume_m3(self.signals.flows[meter][mask])
        result: dict[str, Any] = {
            "location": node,
            "period": self._period(mask),
            "label": self.facility.label(node),
            "meter": meter,
            "metered_volume_m3": _r(volume),
            "related_subsystems": [n for n, z in self.facility.subsystems.items() if meter in z.inputs + z.outputs],
            "note": "Bu düğümün tek sayacı var, kendi başına denge kapatılamaz. Kayıp için ilgili alt sisteme bak.",
        }
        if meter in self.signals.demand:
            result |= self._demand_summary(meter, mask)
        ratio = self._loss_ratio(node)
        if ratio:
            result["expected_loss_ratio_pct"] = _r(100 * ratio)
            result["expected_loss_m3"] = _r(ratio * volume)
            result["loss_note"] = (
                "Beklenen kayıp varsayılan katsayıyla hesaplanır, ayrıca ölçülmez (blöf sayacı yok). Tüketim üretime "
                "göre beklenen düzeydeyse olağan dışı kayıp belirtisi yoktur."
            )
        return result

    def _loss_ratio(self, node: str) -> float:
        """Share of a unit's intake that never reaches the drain."""
        k = self.facility.expected_losses
        return {"COOLING_TOWER": k.cooling_evaporation_drift_ratio, "BOILER": k.boiler_steam_ratio}.get(node, 0.0)

    def detect_anomalies(self, start: str, end: str, method: str = "mass_balance") -> dict[str, Any]:
        """Fault events overlapping a period, with totals ready to quote."""
        mask = self.window(start, end)
        source = self.balance_events if method == "mass_balance" else self.forest_events
        events = [e for e in source if (e.mask(self.index) & mask).any()]
        rows = [self._event_row(e, mask) for e in events]
        result: dict[str, Any] = {"period": self._period(mask), "method": method, "event_count": len(rows)}
        if method == "mass_balance":
            result |= self._event_totals(events, mask)
        # Largest volumes first when the list must be cut, then back to time order.
        ranked = sorted(rows, key=lambda r: (-(r["volume_m3"] or 0), -r["severity_z"]))
        result["events"] = sorted(ranked[:MAX_EVENTS], key=lambda r: r["start"])
        if len(rows) > MAX_EVENTS:
            result["omitted_smaller_events"] = len(rows) - MAX_EVENTS
        return result

    def _event_totals(self, events: list[Event], mask: np.ndarray) -> dict[str, Any]:
        volumes = [(e, event_volume_m3(e, self.signals, mask)) for e in events]
        leaks: dict[str, float] = {}
        for event, volume in volumes:
            if event.kind == "leak":
                leaks[event.location] = leaks.get(event.location, 0.0) + volume
        return {
            "total_leak_m3": _r(sum(leaks.values())),
            "of_which_could_be_meter_error_m3": _r(
                sum(v for e, v in volumes if e.kind == "leak" and e.ambiguous_with)
            ),
            "leak_by_location_m3": {k: _r(v) for k, v in sorted(leaks.items(), key=lambda kv: -kv[1])},
            "total_excess_use_m3": _r(sum(v for e, v in volumes if e.kind == "excess_use")),
            "note": "Hacimler yalnız istenen dönemi ve alarm eşiği aşılan saatleri kapsar; gerçek kayıp daha yüksek "
            "olabilir. leak: su kayboldu. excess_use: fazla su çekildi ama drenaja gitti. meter_drift: su kaybı "
            "değil, sayaç hatası.",
        }

    def _event_row(self, event: Event, mask: np.ndarray) -> dict[str, Any]:
        has_volume = event.kind in ("leak", "excess_use")
        row: dict[str, Any] = {
            "kind": event.kind,
            "location": event.location,
            "label": self.facility.label(event.location),
            "start": _iso(event.start),
            "end": _iso(event.end),
            "severity_z": event.peak_z,
            "volume_m3": _r(event_volume_m3(event, self.signals, mask)) if has_volume else None,
        }
        if event.meter:
            row["meter"] = event.meter
        if event.kind == "meter_drift" and event.meter in self.signals.demand:
            summary = self._demand_summary(event.meter, event.mask(self.index))
            row["reading_vs_expected_pct"] = summary["deviation_from_expected_pct"]
        if event.ambiguous_with:
            row["could_also_be"] = event.ambiguous_with
        return row

    def get_discharge_limits(self, parameter: str | None = None) -> dict[str, Any]:
        """Verified regulation limits for the facility's subsector."""
        data = json.loads(LIMITS_PATH.read_text(encoding="utf-8"))
        table = data["tables"][self.facility.discharge_table]
        limits = table["limits"]
        if parameter:
            wanted = _fold(parameter)
            limits = [row for row in limits if wanted in (_fold(row["parameter"]), _fold(row["name"]))]
            if not limits:
                names = ", ".join(row["parameter"] for row in table["limits"])
                raise ToolError(f"'{parameter}' bu tabloda yok. Tablodaki parametreler: {names}")
        return {
            "regulation": data["regulation"],
            "table": f"Tablo {self.facility.discharge_table}: {table['title']}",
            "sample_type": data["sample_type"],
            "scope": data["scope"],
            "limits": limits,
            "source": data["source"]["annex_url"],
            "accessed": data["source"]["accessed"],
            "note": "Tesiste su kalitesi ölçümü yok; uyum durumu bu veriden değerlendirilemez.",
        }

    def simulate_recovery(self, source_node: str, ratio: float) -> dict[str, Any]:
        """What-if: reuse a share of one unit's drain water instead of fresh intake."""
        if not 0 < ratio <= 1:
            raise ToolError("ratio 0 ile 1 arasında olmalı (yüzde 30 için 0.3).")
        hours = 24 * 30
        # Means skip the few missing hours instead of counting them as zero flow.
        mean_flow = self.signals.flows.mean()
        drain = mean_flow[self.facility.nodes[source_node].meter] * hours * (1 - self._loss_ratio(source_node))
        intake = mean_flow[self.facility.subsystems["SUPPLY"].inputs].sum() * hours
        saving = ratio * drain
        return {
            "source_node": source_node,
            "label": self.facility.label(source_node),
            "ratio_pct": _r(100 * ratio),
            "recoverable_drain_m3_per_month": _r(drain, 0),
            "saving_m3_per_month": _r(saving, 0),
            "current_intake_m3_per_month": _r(intake, 0),
            "new_intake_m3_per_month": _r(intake - saving, 0),
            "intake_reduction_pct": _r(100 * saving / intake),
            "assumptions": "30 günlük ay, veri dönemi ortalaması. Su kalitesi, arıtma verimi ve maliyet dahil değil.",
        }

    # --- dispatch --------------------------------------------------------

    @cached_property
    def specs(self) -> dict[str, ToolSpec]:
        """Tools by name, in a fixed order."""
        specs = [
            ToolSpec(
                "get_facility_graph",
                "Tesisin akış haritasını verir: düğümler, hatlar, sayaçlar, alt sistemler ve veri dönemi. Bir konumun "
                "hangi sayaçla ölçüldüğünü veya alt sistem sınırlarını bilmen gerektiğinde çağır.",
                GraphInput,
                self.get_facility_graph,
            ),
            ToolSpec(
                "get_timeseries",
                "Tek bir sayacın dönem özetini verir: ortalama, en yüksek değer ve saati, toplam hacim, eksik saat, "
                "ünitelerde üretime göre beklenenden sapma (bir haftadan uzun dönemde hafta hafta) ve seyreltilmiş seri. "
                "Belirli bir sayacı veya geceyi yakından incelemek için kullan. Sayaç güvenilirliği sorularında tüm dönemi "
                "iste: yavaş sayaç kayması alarm üretmeden haftalık sapmada görünebilir.",
                TimeseriesInput,
                self.get_timeseries,
            ),
            ToolSpec(
                "mass_balance",
                "Bir alt sistemin veya tüm tesisin (FACILITY) su dengesini kapatır: giren, çıkan, beklenen kayıp, "
                "açıklanamayan hacim. Tek düğüm verilirse (ör. COOLING_TOWER) tüketimi üretime göre beklenenle "
                "karşılaştırır ve beklenen buharlaşma/buhar kaybını verir. 'Bu kayıp normal mi?' soruları için uygundur.",
                MassBalanceInput,
                self.mass_balance,
            ),
            ToolSpec(
                "detect_anomalies",
                "Dönemdeki arıza olaylarını teşhisiyle listeler: leak (kaçak), excess_use (fazla su drenaja gitti), "
                "meter_drift (sayaç yanlış ölçüyor). Konum, zaman, hacim ve hazır toplamlar döner. 'Nerede, ne zaman, "
                "ne kadar kaybettik?' soruları için ilk araçtır. Alarm olmaması yavaş bir sayaç kaymasını dışlamaz.",
                DetectInput,
                self.detect_anomalies,
            ),
            ToolSpec(
                "get_discharge_limits",
                "Tesisin alt sektörü için yönetmelikteki atık su deşarj limitlerini kaynağıyla verir. Limit değerlerini "
                "hafızandan yazma, her zaman bu aracı kullan.",
                LimitsInput,
                self.get_discharge_limits,
            ),
            ToolSpec(
                "simulate_recovery",
                "Varsayım senaryosu: bir ünitenin drenaj suyunun belirli bir payı geri kazanılırsa aylık tasarrufu ve "
                "yeni toplam çekimi hesaplar.",
                RecoveryInput,
                self.simulate_recovery,
            ),
        ]
        return {spec.name: spec for spec in specs}

    def call(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Validate model-supplied arguments and run a tool.

        Raises ToolError or pydantic.ValidationError when the input is unusable.
        """
        if name not in self.specs:
            raise ToolError(f"Bilinmeyen araç: {name}")
        spec = self.specs[name]
        return spec.handler(**spec.input_model.model_validate(arguments).model_dump())
