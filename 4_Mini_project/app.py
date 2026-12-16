"""Vehicle Fleet Maintenance Advisor - Streamlit app (AI-39).

Flow: upload CSV -> validate -> pandas decides what is due -> Groq writes notes,
a cost summary and a weekly schedule about that fixed due list.
"""
from __future__ import annotations

import hashlib
import json
import os
from datetime import date
from pathlib import Path

import pandas as pd
import streamlit as st
from dotenv import load_dotenv

import ai_helpers as ai
import fleet_logic as fl

load_dotenv()
APP_DIR = Path(__file__).parent
SAMPLE_PATH = APP_DIR / "data" / "fleet_service.csv"

BROWN, DARK, AMBER, CREAM = "#7B4A1E", "#3B2314", "#F5B301", "#FFF6D6"
TYPE_COLORS = {"Bus": BROWN, "Van": AMBER, "Car": "#C98B3E", "Unknown": "#A89F91"}

st.set_page_config(page_title="Fleet Maintenance Advisor", page_icon="🚛", layout="wide")

st.markdown(
    f"""
<style>
.block-container {{ padding-top: 1.6rem; }}
.banner {{ background: linear-gradient(90deg, {AMBER} 0%, #FFD65A 100%); border: 2px solid {BROWN};
  border-radius: 14px; padding: 18px 26px; margin-bottom: 18px; }}
.banner h1 {{ color: {DARK}; margin: 0; font-size: 2rem; }}
.banner p  {{ color: {BROWN}; margin: 4px 0 0 0; font-weight: 600; }}
[data-testid="stMetric"] {{ background: #FFE9A8; border: 1px solid {BROWN}; border-left: 8px solid {BROWN};
  border-radius: 10px; padding: 10px 14px; }}
[data-testid="stMetricValue"] {{ color: {DARK}; }}
.stTabs [data-baseweb="tab-list"] {{ gap: 6px; }}
.stTabs [data-baseweb="tab"] {{ background: #FBE3A0; border-radius: 8px 8px 0 0; padding: 8px 16px; color: {DARK}; }}
.stTabs [aria-selected="true"] {{ background: {BROWN}; color: #FFF3C4 !important; }}
.pill {{ display:inline-block; padding:2px 10px; border-radius: 999px; font-size: .8rem; font-weight: 700; }}
.pill-over {{ background: {BROWN}; color: #FFF3C4; }}
.pill-due  {{ background: #FFD65A; color: {DARK}; border: 1px solid {BROWN}; }}
</style>
<div class="banner"><h1>🚛 Fleet Maintenance Advisor</h1>
<p>Upload service records. Get the due list, a cost summary and a maintenance note for every vehicle.</p></div>
""",
    unsafe_allow_html=True,
)


# --------------------------------------------------------------------------
# Secrets / settings
# --------------------------------------------------------------------------
def read_setting(name: str):
    try:
        value = st.secrets.get(name)  # may raise if no secrets file exists
    except Exception:
        value = None
    return value or os.getenv(name)


def sig_of(df: pd.DataFrame, *extra) -> str:
    cols = ["vehicle_id", "status", "km_since_service", "days_since_service"]
    text = df[cols].to_csv(index=False) + "|".join(map(str, extra))
    return hashlib.md5(text.encode()).hexdigest()


with st.sidebar:
    st.header("Settings")
    as_of = st.date_input("As-of date", value=date.today(),
                          help="Days since service are counted up to this date.")
    st.markdown(
        f"**Due rule (coded in pandas)**\n\n- Distance: every **{fl.DISTANCE_LIMIT_KM:,} km**\n"
        f"- Time: every **{fl.TIME_LIMIT_DAYS} days**\n- Overdue: a limit exceeded by 20% or more"
    )
    st.divider()
    st.subheader("Groq AI")
    env_key = read_setting("GROQ_API_KEY")
    if env_key:
        st.success("API key loaded from secrets / .env")
        api_key = env_key
    else:
        api_key = st.text_input("GROQ_API_KEY", type="password",
                                help="Used for this session only. Never stored or committed.")
    model = st.text_input("Model", value=read_setting("GROQ_MODEL") or ai.DEFAULT_MODEL)
    max_per_day = st.number_input("Max vehicles per day (schedule)", 1, 30, 6)
    prompt_version = st.selectbox("Schedule prompt version", ["v1", "v2"],
                                  help="v2 adds one rule about the vehicle count (see prompts/CHANGELOG.md).")
    st.divider()
    if SAMPLE_PATH.exists():
        st.download_button("⬇️ Download sample CSV", SAMPLE_PATH.read_bytes(),
                           file_name="fleet_service.csv", mime="text/csv")
    st.caption("Use synthetic data only. Do not upload real personal or confidential data.")

# --------------------------------------------------------------------------
# Upload + validation
# --------------------------------------------------------------------------
source = st.radio("Data source", ["Upload my CSV", "Use bundled sample data"], horizontal=True)
file_obj = None
if source == "Upload my CSV":
    file_obj = st.file_uploader("Upload fleet_service.csv", type=["csv"])
    if file_obj is None:
        st.info("Upload a CSV with columns: " + ", ".join(fl.REQUIRED_COLUMNS)
                + ". Or switch to the bundled sample data above.")
        st.stop()
else:
    if not SAMPLE_PATH.exists():
        st.error("Sample file data/fleet_service.csv is missing from the repository.")
        st.stop()
    file_obj = SAMPLE_PATH

try:
    raw = fl.load_csv(file_obj)
except fl.DataError as exc:
    st.error(f"❌ {exc}")
    st.stop()

st.subheader("Data preview")
st.caption(f"{len(raw):,} rows read.")
st.dataframe(raw, height=240)

res = fl.assess_fleet(raw, as_of)
due, vehicles = res.due, res.vehicles
due_ids = list(due["vehicle_id"])
costs = fl.cost_rows(res)

c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("Vehicles assessed", len(vehicles))
c2.metric("Due", int((due["status"] == "Due").sum()))
c3.metric("Overdue", int((due["status"] == "Overdue").sum()))
c4.metric("Skipped (data issues)", len(res.skipped))
c5.metric("Total service cost", f"₹{costs['cost_n'].sum():,.0f}")

if len(res.skipped):
    st.warning(f"{len(res.skipped)} vehicle(s) could not be assessed because of data errors and are "
               "NOT in the due list. See the Data issues tab.")

tab_due, tab_notes, tab_cost, tab_sched, tab_issues = st.tabs(
    ["🔧 Due list", "📝 Maintenance notes", "💰 Cost trends", "📅 Weekly schedule", "⚠️ Data issues"]
)

# ---- Due list ------------------------------------------------------------
with tab_due:
    if due.empty:
        st.success("No vehicles are due for maintenance on this date.")
    else:
        view = due[["vehicle_id", "vehicle_type", "status", "due_reason", "last_service_date",
                    "last_service_type", "odometer_km", "current_km", "km_since_service",
                    "days_since_service", "km_over_limit", "days_over_limit"]].copy()
        view["last_service_date"] = view["last_service_date"].dt.strftime("%Y-%m-%d")

        def style_row(row):
            if row["status"] == "Overdue":
                return [f"background-color:{BROWN};color:#FFF3C4;font-weight:600"] * len(row)
            return ["background-color:#FFE082;color:" + DARK] * len(row)

        styled = view.style.apply(style_row, axis=1).format(
            {c: "{:,.0f}" for c in ["odometer_km", "current_km", "km_since_service", "km_over_limit"]})
        st.markdown("<span class='pill pill-over'>Overdue</span> <span class='pill pill-due'>Due</span>",
                    unsafe_allow_html=True)
        st.dataframe(styled, hide_index=True)
        st.download_button("⬇️ Download due list (CSV)", view.to_csv(index=False).encode(),
                           file_name="due_list.csv", mime="text/csv")

# ---- Maintenance notes ---------------------------------------------------
with tab_notes:
    if due.empty:
        st.success("Nothing is due, so there are no notes to write.")
    else:
        st.caption("The AI explains why each vehicle on the due list is due. It cannot add or remove vehicles "
                   "and does not diagnose mechanical faults.")
        if not api_key:
            st.warning("Add a GROQ_API_KEY (sidebar, secrets or .env) to generate AI notes.")
        if st.button("Generate maintenance notes", type="primary", disabled=not api_key, key="btn_notes"):
            with st.spinner("Writing notes with Groq..."):
                try:
                    client = ai.make_client(api_key)
                    notes, warns = ai.generate_notes(client, model, due)
                    st.session_state["notes"] = {"sig": sig_of(due, as_of), "notes": notes, "warns": warns}
                except ai.AIError as exc:
                    st.error(f"❌ {exc}")
        state = st.session_state.get("notes")
        if state and state["sig"] == sig_of(due, as_of):
            for w in state["warns"]:
                st.warning(w)
            rows = []
            for r in due.to_dict("records"):
                note, src = state["notes"][r["vehicle_id"]]
                rows.append({"vehicle_id": r["vehicle_id"], "vehicle_type": r["vehicle_type"],
                             "status": r["status"], "note": note, "source": src})
                pill = "pill-over" if r["status"] == "Overdue" else "pill-due"
                with st.container(border=True):
                    st.markdown(f"**{r['vehicle_id']}** · {r['vehicle_type']} "
                                f"<span class='pill {pill}'>{r['status']}</span>", unsafe_allow_html=True)
                    st.write(note)
                    if src != "AI":
                        st.caption("Rule-based note (AI unavailable or invalid)")
            st.download_button("⬇️ Download notes (CSV)", pd.DataFrame(rows).to_csv(index=False).encode(),
                               file_name="maintenance_notes.csv", mime="text/csv")

# ---- Cost trends ---------------------------------------------------------
with tab_cost:
    by_type = fl.cost_by_type(res)
    if by_type.empty:
        st.info("No valid cost values were found in this file.")
    else:
        freq_label = st.radio("Trend period", ["Monthly", "Quarterly"], horizontal=True, index=1)
        trend = fl.cost_trend(res, "M" if freq_label == "Monthly" else "Q")
        trend_q = trend if freq_label == "Quarterly" else fl.cost_trend(res, "Q")
        change = fl.period_change(trend_q, as_of)

        left, right = st.columns([1, 2])
        with left:
            st.markdown("**Cost by vehicle type (INR)**")
            show = by_type.rename(columns={"total_cost": "total", "avg_cost": "avg per service"})
            st.dataframe(show.style.format({"total": "₹{:,.0f}", "avg per service": "₹{:,.0f}"}),
                         hide_index=True)
        with right:
            st.markdown(f"**{freq_label} service cost by vehicle type (INR)**")
            if trend.empty:
                st.info("No valid service dates to draw a trend.")
            else:
                st.line_chart(trend, color=[TYPE_COLORS.get(c, "#A89F91") for c in trend.columns])
        if not change.empty:
            st.markdown("**Last two complete quarters**")
            st.dataframe(change.style.format({"previous_cost": "₹{:,.0f}", "latest_cost": "₹{:,.0f}",
                                              "change_pct": "{:+.1f}%"}), hide_index=True)

        if not api_key:
            st.warning("Add a GROQ_API_KEY to generate the AI cost summary. The tables and chart above do not need it.")
        if st.button("Summarise cost trends with AI", type="primary", disabled=not api_key, key="btn_cost"):
            payload = ai.build_cost_payload(by_type, fl.cost_trend(res, "Q"), change)
            with st.spinner("Summarising with Groq..."):
                try:
                    client = ai.make_client(api_key)
                    summary, warns = ai.generate_cost_summary(client, model, payload)
                    st.session_state["cost"] = {"sig": hashlib.md5(json.dumps(payload).encode()).hexdigest(),
                                                "summary": summary, "warns": warns}
                except ai.AIError as exc:
                    st.error(f"❌ {exc}")
        cstate = st.session_state.get("cost")
        if cstate:
            st.markdown(f"#### {cstate['summary']['headline']}")
            for p in cstate["summary"]["points"]:
                st.markdown(f"- {p}")
            for w in cstate["warns"]:
                st.warning(w)
            st.caption("All figures above are computed with pandas; the AI only describes them.")

# ---- Weekly schedule -----------------------------------------------------
with tab_sched:
    if due.empty:
        st.success("Nothing is due, so there is nothing to schedule.")
    else:
        week_start = ai.next_monday(res.as_of)
        st.caption(f"Schedule for the week starting {week_start:%A, %d %b %Y}. "
                   "The AI only chooses the day for vehicles already on the due list.")
        if not api_key:
            st.warning("Add a GROQ_API_KEY to draft the schedule with AI.")
        if st.button("Draft weekly schedule", type="primary", disabled=not api_key, key="btn_sched"):
            with st.spinner("Drafting schedule with Groq..."):
                try:
                    client = ai.make_client(api_key)
                    result = ai.generate_schedule(client, model, due, res.as_of, int(max_per_day), prompt_version)
                    st.session_state["sched"] = {"sig": sig_of(due, as_of, max_per_day, prompt_version),
                                                 "result": result}
                except ai.AIError as exc:
                    st.error(f"❌ {exc}")
        sstate = st.session_state.get("sched")
        if sstate and sstate["sig"] == sig_of(due, as_of, max_per_day, prompt_version):
            result = sstate["result"]
            for w in result.warnings:
                st.warning(w)
            if ai.schedule_matches_due(result.entries, due_ids):
                st.success(f"✅ Check passed: the {len(result.entries)} scheduled vehicle_ids exactly match "
                           f"the {len(due_ids)} vehicles on the due list.")
            else:
                st.error("❌ Check failed: scheduled vehicle_ids do not match the due list. Do not use this schedule.")
            st.caption(f"Drafted by: {result.source}")
            sched_df = pd.DataFrame(result.entries)
            st.dataframe(sched_df, hide_index=True)
            with st.expander("View schedule JSON"):
                st.json(result.json_obj)
            st.download_button("⬇️ Download schedule (JSON)", json.dumps(result.json_obj, indent=2),
                               file_name="weekly_schedule.json", mime="application/json")

# ---- Data issues ---------------------------------------------------------
with tab_issues:
    if res.issues.empty:
        st.success("No data problems found.")
    else:
        st.caption("Rows with errors are flagged, never guessed. 'Row' is the line number in the CSV file.")
        if len(res.skipped):
            st.markdown("**Vehicles that could not be assessed**")
            st.dataframe(res.skipped, hide_index=True)
        st.markdown("**All data issues**")
        st.dataframe(res.issues, hide_index=True)

st.divider()
st.caption("Responsible AI: this tool does not diagnose mechanical faults. Due status comes only from the "
           "coded distance/time rule. Data errors are flagged instead of guessed.")
