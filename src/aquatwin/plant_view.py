"""Data for the 3D plant view: hourly flows, zones and detected events as plain JSON types."""

import numpy as np
import pandas as pd

from aquatwin.detect import Event
from aquatwin.facility import Facility
from aquatwin.figures import KIND_STYLE


def plant_payload(facility: Facility, flows: pd.DataFrame, events: list[Event]) -> dict:
    """Everything the browser needs to play the selected period. Missing readings stay null."""
    index = pd.DatetimeIndex(flows.index)
    shown = []
    for event in sorted(events, key=lambda e: e.start):
        hours = np.flatnonzero(event.mask(index))
        if len(hours):
            shown.append(
                {
                    "kind": event.kind,
                    "location": event.location,
                    "label": facility.label(event.location),
                    "start": int(hours[0]),
                    "end": int(hours[-1]),
                }
            )
    used = {event["kind"] for event in shown}
    return {
        "start_ms": int(index[0].timestamp() * 1000),
        "hours": len(index),
        "timezone": facility.timezone,
        "nodes": [
            {"id": name, "label_text": node.label, "meter": node.meter, "pos": list(node.pos)}
            for name, node in facility.nodes.items()
        ],
        "zones": [
            {"id": name, "inputs": zone.inputs, "outputs": zone.outputs} for name, zone in facility.subsystems.items()
        ],
        "intake": facility.subsystems["SUPPLY"].inputs,
        "flows": {
            meter: [None if pd.isna(value) else round(float(value), 1) for value in flows[meter]]
            for meter in facility.meters
        },
        "events": shown,
        "kinds": {
            kind: {"color": color, "icon": icon, "label": label}
            for kind, (color, icon, label) in KIND_STYLE.items()
            if kind in used
        },
    }
