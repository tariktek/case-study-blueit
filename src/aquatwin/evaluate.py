"""Score the detectors against the injected faults -> reports/metrics.md.

The only module besides simulate.py that reads the ground-truth labels.
"""

from collections.abc import Iterable
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass

import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, roc_auc_score

from aquatwin.detect import (
    Event,
    Signals,
    compute_signals,
    detect_isolation_forest,
    detect_mass_balance,
    event_volume_m3,
    isolation_forest_scores,
)
from aquatwin.facility import DATA_DIR, REPORTS_DIR, Facility, load_facility
from aquatwin.figures import residual_figure, timeseries_figure
from aquatwin.simulate import ANOMALIES_FILE, load_readings, simulate, fault_labels

KIND_OF_TYPE = {"leak": "leak", "drift": "meter_drift", "spike": "excess_use"}
TYPE_TR = {"leak": "Kaçak (leak)", "spike": "Ani tüketim (spike)", "drift": "Sayaç kayması (drift)"}
METHOD_TR = {"mass_balance": "Kütle dengesi", "isolation_forest": "IsolationForest"}


@dataclass(frozen=True)
class LabelResult:
    """How one injected fault was handled."""

    id: str
    type: str
    detected: bool
    diagnosed: bool  # right fault kind at the right location
    delay_h: float  # NaN if missed


@dataclass(frozen=True)
class Score:
    precision: float
    recall: float
    f1: float
    false_alarms_per_day: float
    labels: list[LabelResult]


def label_mask(index: pd.DatetimeIndex, labels: pd.DataFrame) -> np.ndarray:
    """Hours that fall inside any injected fault."""
    mask = np.zeros(len(index), dtype=bool)
    for row in labels.itertuples():
        mask |= np.asarray((index >= row.start) & (index < row.end))
    return mask


def neighbourhood(location: str, facility: Facility) -> set[str]:
    """Locations where an alarm would send the crew close enough: the spot itself and the zones metering it."""
    if location in facility.subsystems:
        return {location}
    meter = facility.nodes[location].meter
    return {location} | {name for name, zone in facility.subsystems.items() if meter in zone.inputs + zone.outputs}


def score_events(events: list[Event], labels: pd.DataFrame, index: pd.DatetimeIndex, facility: Facility) -> Score:
    """Point-wise and event-wise metrics for one run.

    Time overlap alone is not a detection: during a week-long drift any random
    alarm would count. The alarm must also point to the fault's neighbourhood.
    """
    truth = label_mask(index, labels)
    predicted = np.zeros(len(index), dtype=bool)
    for event in events:
        predicted |= event.mask(index)
    tp = int((truth & predicted).sum())
    precision = tp / predicted.sum() if predicted.any() else 0.0
    recall = tp / truth.sum()

    results = []
    explained: set[int] = set()
    for row in labels.itertuples():
        # The alarm itself must fire while the fault is active; a late alarm helps nobody.
        near = neighbourhood(row.node, facility)
        related = [e for e in events if e.start < row.end and e.end >= row.start and e.location in near]
        explained.update(id(e) for e in related)
        hits = [e for e in related if e.alarm_time < row.end]
        delay = min(((e.alarm_time - row.start) / pd.Timedelta(hours=1) for e in hits), default=np.nan)
        diagnosed = any(e.kind == KIND_OF_TYPE[row.type] and e.location == row.node for e in hits)
        results.append(LabelResult(row.id, row.type, bool(hits), diagnosed, max(delay, 0.0)))

    false_alarms = sum(id(e) not in explained for e in events)
    return Score(
        precision,
        recall,
        2 * precision * recall / (precision + recall) if precision + recall else 0.0,
        false_alarms / (len(index) / 24),
        results,
    )


def _run_seed(args: tuple[Facility, int]) -> dict:
    """All scores for one noise realisation (separate process)."""
    facility, seed = args
    labels = fault_labels(facility)
    signals = compute_signals(simulate(facility, seed), facility)
    index = signals.flows.index
    truth = label_mask(index, labels)
    scores = isolation_forest_scores(signals, facility)
    max_z = pd.concat([signals.slow_z.abs(), signals.fast_z.abs()], axis=1).max(axis=1)
    clean = compute_signals(simulate(facility, seed, with_faults=False), facility)
    grid = facility.evaluation
    by_k = {k: facility.detection.model_copy(update={"slow_k": k}) for k in grid.slow_k_grid}
    return {
        "mass_balance": score_events(detect_mass_balance(signals, facility), labels, index, facility),
        "isolation_forest": score_events(detect_isolation_forest(signals, facility, scores), labels, index, facility),
        "ranking": {
            "mass_balance": (average_precision_score(truth, max_z), roc_auc_score(truth, max_z)),
            "isolation_forest": (average_precision_score(truth, scores), roc_auc_score(truth, scores)),
        },
        "k": {k: score_events(detect_mass_balance(signals, facility, cfg), labels, index, facility) for k, cfg in by_k.items()},
        "clean_per_day": {
            k: len(detect_mass_balance(clean, facility, cfg)) / facility.simulation.days for k, cfg in by_k.items()
        },
        "contamination": {
            c: score_events(detect_isolation_forest(signals, facility, scores, c), labels, index, facility)
            for c in grid.contamination_grid
        },
    }


def _num(value: float, digits: int = 2) -> str:
    return "–" if np.isnan(value) else f"{value:.{digits}f}".replace(".", ",")


def _table(header: list[str], rows: Iterable[list[str]]) -> str:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    return "\n".join(lines + ["| " + " | ".join(r) + " |" for r in rows])


def _summary_row(name: str, scores: list[Score]) -> list[str]:
    def mean(attr: str) -> str:
        return _num(float(np.mean([getattr(s, attr) for s in scores])))

    found = [r for s in scores for r in s.labels]
    return [
        name,
        mean("precision"),
        mean("recall"),
        mean("f1"),
        f"{sum(r.detected for r in found)}/{len(found)}",
        f"{sum(r.diagnosed for r in found)}/{len(found)}",
        mean("false_alarms_per_day"),
    ]


SUMMARY_HEADER = ["Yöntem", "Precision", "Recall", "F1", "Yakalanan olay", "Doğru teşhis", "Yanlış alarm/gün"]


def _type_rows(name: str, scores: list[Score]) -> list[list[str]]:
    rows = []
    for fault_type, label in TYPE_TR.items():
        found = [r for s in scores for r in s.labels if r.type == fault_type]
        delays = [r.delay_h for r in found if r.detected]
        rows.append(
            [
                name,
                label,
                f"{sum(r.detected for r in found)}/{len(found)}",
                f"{sum(r.diagnosed for r in found)}/{len(found)}",
                _num(float(np.median(delays)), 0) if delays else "–",
            ]
        )
    return rows


def _event_rows(events: list[Event], signals: Signals) -> list[list[str]]:
    return [
        [
            e.kind,
            e.location + (f" ({e.meter})" if e.meter else ""),
            f"{e.start:%d.%m %H:%M}",
            f"{e.end:%d.%m %H:%M}",
            f"{e.alarm_time:%d.%m %H:%M}",
            _num(event_volume_m3(e, signals), 0),
            e.ambiguous_with or "",
        ]
        for e in events
    ]


def _write_figures(facility: Facility, signals: Signals, events: list[Event]) -> None:
    out = REPORTS_DIR / "figures"
    out.mkdir(parents=True, exist_ok=True)
    smooth = facility.detection.slow_window_h
    expected = signals.flows[signals.demand.columns] - signals.demand
    figures = {
        f"residual_{zone}": residual_figure(
            signals.balance[zone],
            smooth,
            f"{spec.label}: kütle dengesi farkı",
            [e for e in events if e.location == zone or e.meter in {*spec.inputs, *spec.outputs}
             or (zone == "PROCESS" and e.kind == "leak" and e.location in facility.simulation.demand)],
        )
        for zone, spec in facility.subsystems.items()
    }
    for meter in facility.meters:
        own = [e for e in events if e.location == facility.node_of(meter)]
        figures[f"meter_{meter}"] = timeseries_figure(
            signals.flows[meter], facility.label(meter), own, expected.get(meter)
        )
    for name, fig in figures.items():
        html = fig.to_html(include_plotlyjs="cdn", div_id=name)
        (out / f"{name}.html").write_text(html, encoding="utf-8", newline="\n")


def main() -> None:
    facility = load_facility()
    labels = pd.read_csv(DATA_DIR / ANOMALIES_FILE, parse_dates=["start", "end"])
    signals = compute_signals(load_readings(facility), facility)
    index = signals.flows.index
    events = {
        "mass_balance": detect_mass_balance(signals, facility),
        "isolation_forest": detect_isolation_forest(signals, facility),
    }
    demo = {m: score_events(e, labels, index, facility) for m, e in events.items()}
    _write_figures(facility, signals, events["mass_balance"])

    seeds = facility.evaluation.robustness_seeds
    with ProcessPoolExecutor(max_workers=4) as pool:
        runs = list(pool.map(_run_seed, [(facility, s) for s in seeds]))

    def pooled(method: str) -> list[Score]:
        return [r[method] for r in runs]

    leaks = labels[labels.type == "leak"]
    true_leak = float(((leaks.end - leaks.start) / pd.Timedelta(hours=1) * leaks.magnitude).sum())
    est_leak = sum(event_volume_m3(e, signals) for e in events["mass_balance"] if e.kind == "leak")
    cfg = facility.detection

    ranking_rows = []
    for method, name in METHOD_TR.items():
        ap, auc = np.mean([r["ranking"][method] for r in runs], axis=0)
        ranking_rows.append([name, _num(float(ap)), _num(float(auc))])
    abnormal_share = label_mask(index, labels).mean()

    report = f"""# Tespit metrikleri

> `make eval` ile üretilir. Veri **sentetiktir**; sayılar gerçek tesis performansı değildir.

**Tanımlar.** *Yakalanan*: alarm, arıza sürerken ve arızanın yakınını (kendisi ya da onu ölçen denge bölgesi)
göstererek çalmış. *Doğru teşhis*: ayrıca arıza tipi ve konumu da tam doğru (IsolationForest tip üretmez, bu sütun onda
yapısal olarak 0'dır). *Yanlış alarm*: zamanı veya yeri hiçbir arızayla eşleşmeyen olay. Precision/recall saat bazındadır.
Ayar: pencere {cfg.slow_window_h} sa, k = {_num(cfg.slow_k, 1)}, en az {cfg.slow_min_consecutive_h} ardışık saat.

## 1. Ayrılmış veri: {len(seeds)} farklı gürültü gerçekleşmesi (seed {seeds[0]}–{seeds[-1]})

Ana sonuç budur. Ayarlar 1–5 numaralı seed'lerle seçildi, bu seed'ler seçimde kullanılmadı. Arıza takvimi aynı, gürültü farklıdır.

{_table(SUMMARY_HEADER, [_summary_row(METHOD_TR[m], pooled(m)) for m in METHOD_TR])}

### Arıza tipine göre

{_table(["Yöntem", "Tip", "Yakalanan", "Doğru teşhis", "Medyan gecikme (sa)"],
        [row for m in METHOD_TR for row in _type_rows(METHOD_TR[m], pooled(m))])}

### Eşikten bağımsız sıralama kalitesi

Saatlerin %{100 * abnormal_share:.0f}'i anormal olduğundan rastgele bir skorun average precision değeri ≈ {_num(abnormal_share)} olur.

{_table(["Yöntem", "Average precision", "ROC AUC"], ranking_rows)}

## 2. Demo verisi (seed {facility.seed}, arayüzde görülen)

{_table(SUMMARY_HEADER, [_summary_row(METHOD_TR[m], [demo[m]]) for m in METHOD_TR])}

### Arıza bazında (kütle dengesi)

{_table(["Arıza", "Tip", "Konum", "Yakalandı", "Doğru teşhis", "Gecikme (sa)"],
        [[r.id, r.type, row.node, "evet" if r.detected else "**hayır**", "evet" if r.diagnosed else "**hayır**", _num(r.delay_h, 0)]
         for r, row in zip(demo["mass_balance"].labels, labels.itertuples(), strict=True)])}

### Kütle dengesinin ürettiği olaylar

{_table(["Teşhis", "Konum", "Başlangıç", "Bitiş", "Alarm", "Hacim (m³)", "Karışabileceği sayaç"],
        _event_rows(events["mass_balance"], signals))}

Kaçak hacmi: gerçek {_num(true_leak, 0)} m³, tahmin {_num(est_leak, 0)} m³.

## 3. Duyarlılık (ayrılmış seed'ler)

### Kütle dengesi eşiği `slow_k`

{_table([*SUMMARY_HEADER, "Arızasız veride alarm/gün"],
        [[*_summary_row(f"k = {_num(k, 1)}", [r["k"][k] for r in runs]),
          _num(float(np.mean([r["clean_per_day"][k] for r in runs])))] for k in facility.evaluation.slow_k_grid])}

### IsolationForest `contamination`

{_table(SUMMARY_HEADER, [_summary_row(f"c = {_num(c)}", [r["contamination"][c] for r in runs])
                         for c in facility.evaluation.contamination_grid])}
"""
    (REPORTS_DIR / "metrics.md").write_text(report, encoding="utf-8", newline="\n")
    print(f"Wrote {REPORTS_DIR / 'metrics.md'}")


if __name__ == "__main__":
    main()
