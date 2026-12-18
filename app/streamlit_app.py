"""AquaTwin dashboard: 3D plant view, KPIs, meter and balance charts, alarms and the Turkish chat."""

from collections import Counter
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

from aquatwin.agent import AgentError, ToolCall, create_agent, setup_problem
from aquatwin.balance import volume_m3
from aquatwin.detect import Event
from aquatwin.facility import DATA_DIR, Facility, load_facility
from aquatwin.figures import KIND_STYLE, residual_figure, timeseries_figure
from aquatwin.plant_view import plant_payload
from aquatwin.simulate import READINGS_FILE, load_readings
from aquatwin.tools import Toolbox

EXAMPLES = [
    "Bu hafta en çok su nerede kaybedildi?",
    "12 Kasım gecesi boyahanede ne oldu?",
    "M05 sayacına güvenebilir miyiz?",
]
PLOT_CONFIG = {"displayModeBar": False}
VIEWS = {"meter": ":material/show_chart: Sayaçlar", "balance": ":material/balance: Su dengesi", "alarms": ":material/notifications: Alarmlar"}
TOOL_STEPS = {
    "get_facility_graph": "Tesis şemasına bakıyorum",
    "get_timeseries": "Sayaç verisini okuyorum",
    "detect_anomalies": "Alarmları tarıyorum",
    "mass_balance": "Su dengesini kuruyorum",
    "get_discharge_limits": "Deşarj limitlerine bakıyorum",
    "simulate_recovery": "Geri kazanımı hesaplıyorum",
}
KIND_SHORT = {"leak": "kaçak", "meter_drift": "sayaç", "excess_use": "tüketim", "unclassified": "belirsiz"}
# White cards on the gray page, a tighter top margin, and a chat that stays in view while scrolling.
STYLE = """<style>
.stMainBlockContainer {padding: 1.1rem 2rem 3rem; max-width: 1760px;}
.st-key-plant_card, .st-key-detail_card, .st-key-chat_card, [data-testid="stMetric"] {background: #fff;}
[data-testid="stColumn"]:has(.st-key-chat_card) {position: sticky; top: 1rem; align-self: flex-start;}
.st-key-chat_log {height: calc(100vh - 300px) !important; min-height: 320px; max-height: 760px;}
</style>"""

plant_view = components.declare_component("plant3d", path=str(Path(__file__).parent / "plant3d"))


@st.cache_resource
def get_toolbox(_facility: Facility, data_version: float) -> Toolbox:
    """Signals and detections for the current data file; data_version invalidates the cache."""
    toolbox = Toolbox(load_readings(_facility), _facility)
    _ = toolbox.balance_events
    return toolbox


def tr_number(value: float, digits: int = 0) -> str:
    """1234.5 -> 1.234,5"""
    return f"{value:,.{digits}f}".translate(str.maketrans(",.", ".,"))


def events_for_zone(facility: Facility, zone: str, events: list[Event]) -> list[Event]:
    """Events whose evidence is visible in this zone's residual."""
    spec = facility.subsystems[zone]
    meters = {*spec.inputs, *spec.outputs}
    return [
        e
        for e in events
        if e.location == zone
        or (e.kind == "meter_drift" and e.meter in meters)
        or (e.kind == "leak" and zone == "PROCESS" and e.location in facility.unit_meters.values())
    ]


def show_tool_calls(calls: list[ToolCall]) -> None:
    """The tool inputs and outputs an answer is based on, folded."""
    if not calls:
        return
    with st.expander(f"Dayanak: {', '.join(dict.fromkeys(call.name for call in calls))}", icon=":material/database:"):
        for call in calls:
            st.markdown(f"{':material/error: ' if call.is_error else ''}`{call.name}`")
            st.json({"girdi": call.arguments, "çıktı": call.result}, expanded=1)


def show_message(entry: dict) -> None:
    avatar = ":material/person:" if entry["role"] == "user" else ":material/water_drop:"
    with st.chat_message(entry["role"], avatar=avatar):
        st.markdown(entry["text"])
        show_tool_calls(entry.get("calls", []))


def on_unit_click() -> None:
    """A unit clicked in the 3D view opens its meter chart."""
    st.session_state.meter = st.session_state.plant["meter"]
    st.session_state.view = "meter"


def render_kpis(facility: Facility, flows: pd.DataFrame, events: list[Event], totals: dict) -> None:
    intake = sum(volume_m3(flows[m]) for m in facility.subsystems["SUPPLY"].inputs)
    days = len(flows) / 24
    kinds = Counter(KIND_SHORT[e.kind] for e in events)

    def share(volume: float) -> str:
        return f"çekim payı %{tr_number(100 * volume / intake, 1)}" if intake else "–"

    cards = [
        ("Toplam çekim", f"{tr_number(intake)} m³", f"günde {tr_number(intake / days)} m³", None),
        ("Tahmini kaçak", f"{tr_number(totals['total_leak_m3'])} m³", share(totals["total_leak_m3"]), totals["note"]),
        (
            "Aşırı tüketim",
            f"{tr_number(totals['total_excess_use_m3'])} m³",
            share(totals["total_excess_use_m3"]),
            "Fazla çekilip drenaja giden su.",
        ),
        ("Alarm", str(len(events)), " · ".join(f"{n} {kind}" for kind, n in kinds.most_common()) or "bu dönemde yok", None),
    ]
    for column, (label, value, detail, note) in zip(st.columns(4), cards):
        column.metric(label, value, detail, delta_color="off", delta_arrow="off", help=note, border=True, height="stretch")


def render_meter(facility: Facility, toolbox: Toolbox, mask: np.ndarray, events: list[Event]) -> None:
    meter = st.selectbox("Sayaç", facility.meters, format_func=facility.label, key="meter")
    expected = (toolbox.signals.flows - toolbox.signals.demand).get(meter) if meter in facility.unit_meters else None
    st.plotly_chart(
        timeseries_figure(
            toolbox.signals.flows.loc[mask, meter],
            "Ölçülen akış",
            [e for e in events if e.location == facility.node_of(meter)],
            expected[mask] if expected is not None else None,
        ),
        config=PLOT_CONFIG,
        key="meter_chart",
    )


def render_balance(facility: Facility, toolbox: Toolbox, mask: np.ndarray, events: list[Event]) -> None:
    zone = st.selectbox("Bölge", list(facility.subsystems), format_func=facility.label, key="zone")
    st.plotly_chart(
        residual_figure(
            toolbox.signals.balance.loc[mask, zone],
            facility.detection.slow_window_h,
            "Giren − çıkan − beklenen kayıp",
            events_for_zone(facility, zone, events),
        ),
        config=PLOT_CONFIG,
        key="balance_chart",
    )


def render_alarms(rows: list[dict]) -> None:
    if not rows:
        st.caption("Bu dönemde alarm yok.")
        return
    st.dataframe(
        pd.DataFrame(
            {
                "Teşhis": f"{KIND_STYLE[row['kind']][1]} {KIND_STYLE[row['kind']][2]}",
                "Konum": row["label"],
                "Başlangıç": pd.Timestamp(row["start"]).strftime("%d.%m %H:%M"),
                "Bitiş": pd.Timestamp(row["end"]).strftime("%d.%m %H:%M"),
                "Hacim": "–" if row["volume_m3"] is None else f"{tr_number(row['volume_m3'], 1)} m³",
                "Başka olasılık": row.get("could_also_be", ""),
            }
            for row in rows
        ),
        hide_index=True,
        height="content",
    )


def render_plant(facility: Facility, toolbox: Toolbox, start: date, end: date) -> None:
    mask = toolbox.window(str(start), str(end))
    flows = toolbox.signals.flows[mask]
    events = [e for e in toolbox.balance_events if (e.mask(toolbox.index) & mask).any()]
    totals = toolbox.call("detect_anomalies", {"start": str(start), "end": str(end)})

    # Assigning the state to itself keeps a choice alive while its widget is on a hidden view.
    for key, default in {"meter": "M05", "zone": "DISTRIBUTION", "view": "meter"}.items():
        st.session_state[key] = st.session_state.get(key) or default

    with st.container(border=True, key="plant_card"):
        payload = plant_payload(facility, flows, events) | {"selected": st.session_state.meter}
        plant_view(plant=payload, key="plant", on_change=on_unit_click, default=None)
    render_kpis(facility, flows, events, totals)
    with st.container(border=True, key="detail_card"):
        view = st.segmented_control(
            "Görünüm", list(VIEWS), format_func=VIEWS.get, key="view", required=True, label_visibility="collapsed"
        )
        if view == "meter":
            render_meter(facility, toolbox, mask, events)
        elif view == "balance":
            render_balance(facility, toolbox, mask, events)
        else:
            render_alarms(totals["events"])


def render_chat(toolbox: Toolbox) -> None:
    problem = setup_problem()
    ready = problem is None
    history: list[dict] = st.session_state.setdefault("history", [])
    question = None
    with st.container(border=True, key="chat_card"):
        st.subheader("Asistana sor")
        if problem:
            st.info(f"{problem} Grafikler sohbet olmadan da çalışır.")
        log = st.container(height=600, border=False, autoscroll=True, key="chat_log")
        with log:
            for entry in history:
                show_message(entry)
            if not history:
                st.markdown("Sayaçlar, kayıplar ve alarmlar hakkında soru sorun. Örneğin:")
                for example in EXAMPLES:
                    if st.button(example, disabled=not ready, width="stretch"):
                        question = example
        question = st.chat_input("Ör. Soğutma kulesindeki kayıp normal mi?", disabled=not ready) or question
    if not question:
        return

    if "agent" not in st.session_state or st.session_state.agent.toolbox is not toolbox:
        st.session_state.agent = create_agent(toolbox)
    history.append({"role": "user", "text": question})
    with log:
        show_message(history[-1])
        with st.chat_message("assistant", avatar=":material/water_drop:"):
            status = st.status("Soruyu inceliyorum…")
            try:
                reply = st.session_state.agent.ask(
                    question, on_tool=lambda call: status.update(label=f"{TOOL_STEPS.get(call.name, call.name)}…")
                )
            except AgentError as error:
                history.append({"role": "assistant", "text": f"⚠️ {error}"})
            else:
                history.append({"role": "assistant", "text": reply.text, "calls": reply.tool_calls})
    st.rerun()


def main() -> None:
    st.set_page_config(page_title="AquaTwin", page_icon="💧", layout="wide")
    st.html(STYLE)
    facility = load_facility()
    path = DATA_DIR / READINGS_FILE
    if not path.exists():
        st.error("Veri bulunamadı. Önce `make data` çalıştırın.")
        st.stop()
    toolbox = get_toolbox(facility, path.stat().st_mtime)

    first, last = toolbox.index[0].date(), toolbox.index[-1].date()
    title, dates = st.columns([4, 1], vertical_alignment="bottom")
    with title:
        st.title(":blue[:material/water_drop:] AquaTwin: boyahane su ikizi", anchor=False)
        st.caption("Bu ekrandaki tüm sayaç verisi **sentetiktir**, gerçek bir tesise ait değildir.")
    period = dates.date_input("Dönem", (first, last), min_value=first, max_value=last, format="DD.MM.YYYY")
    if len(period) != 2:
        st.info("Bitiş tarihini de seçin.")
        st.stop()

    plant, chat = st.columns([13, 7], gap="medium")
    with plant:
        render_plant(facility, toolbox, *period)
    with chat:
        render_chat(toolbox)


main()
