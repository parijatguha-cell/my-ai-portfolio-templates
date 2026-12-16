"""Fleet maintenance business logic - pure pandas, no LLM and no Streamlit.

Everything that decides WHAT is true lives here: the due rule, every count,
total, average and filter. The LLM (ai_helpers.py) only writes words about
the numbers computed in this file and can never change the due list.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

REQUIRED_COLUMNS = [
    "vehicle_id",
    "vehicle_type",
    "service_date",
    "odometer_km",
    "current_km",
    "service_type",
    "cost",
]
VALID_VEHICLE_TYPES = ["Bus", "Van", "Car"]
VALID_SERVICE_TYPES = ["Oil change", "Brake", "Tyre", "General"]

# ---- The coded due rule (the ONLY thing that decides if a vehicle is due) ----
DISTANCE_LIMIT_KM = 10_000   # due when km since last service >= 10,000
TIME_LIMIT_DAYS = 180        # due when days since last service >= 180
OVERDUE_FACTOR = 1.2         # "Overdue" = limit exceeded by 20% or more


class DataError(Exception):
    """Raised when the uploaded file is wrong or empty (shown to the user)."""


# --------------------------------------------------------------------------
# Loading
# --------------------------------------------------------------------------
def _clean_cell(value):
    if pd.isna(value):
        return np.nan
    text = str(value).strip()
    return text if text else np.nan


def load_csv(source) -> pd.DataFrame:
    """Read a CSV (path or file-like) as text and check the required columns."""
    try:
        raw = pd.read_csv(source, dtype=str)
    except pd.errors.EmptyDataError:
        raise DataError(
            "The file is empty. Upload a CSV with a header row and at least one data row."
        ) from None
    except Exception as exc:  # unreadable / binary / wrong format
        raise DataError(
            f"The file could not be read as a CSV ({type(exc).__name__}). "
            "Please upload a valid .csv file."
        ) from exc

    raw.columns = [str(c).strip().lower().replace(" ", "_") for c in raw.columns]
    missing = [c for c in REQUIRED_COLUMNS if c not in raw.columns]
    if missing:
        raise DataError(
            "Wrong file: missing required column(s): "
            + ", ".join(missing)
            + ". Expected columns: "
            + ", ".join(REQUIRED_COLUMNS)
            + "."
        )

    raw = raw[REQUIRED_COLUMNS].copy()
    for col in raw.columns:
        raw[col] = raw[col].map(_clean_cell).astype(object)
    raw = raw.dropna(how="all")
    if raw.empty:
        raise DataError("The file has a header row but no data rows.")
    return raw


# --------------------------------------------------------------------------
# Assessment
# --------------------------------------------------------------------------
@dataclass
class FleetResult:
    as_of: pd.Timestamp
    vehicles: pd.DataFrame   # one row per assessable vehicle (latest service)
    due: pd.DataFrame        # vehicles whose status is Due / Overdue
    skipped: pd.DataFrame    # vehicles that could not be assessed (data errors)
    issues: pd.DataFrame     # every data problem found, row by row
    clean: pd.DataFrame      # typed copy of the uploaded rows


VEHICLE_COLUMNS = [
    "vehicle_id", "vehicle_type", "last_service_date", "last_service_type",
    "odometer_km", "current_km",
]
ISSUE_COLUMNS = ["row", "vehicle_id", "severity", "issue"]


def _as_ts(value) -> pd.Timestamp:
    return pd.Timestamp(value).normalize()


def assess_fleet(raw: pd.DataFrame, as_of) -> FleetResult:
    """Validate rows, pick each vehicle's latest service and apply the due rule."""
    as_of_ts = _as_ts(as_of)
    df = raw.copy()
    df["row"] = df.index + 2  # line number in the CSV file (header = line 1)
    df["vehicle_type"] = df["vehicle_type"].map(
        lambda v: v.title() if isinstance(v, str) else v
    )
    df["service_type"] = df["service_type"].map(
        lambda v: v.capitalize() if isinstance(v, str) else v
    )
    df["date_p"] = pd.to_datetime(df["service_date"], format="ISO8601", errors="coerce")
    df["date_p"] = df["date_p"].dt.normalize()
    df["odo_n"] = pd.to_numeric(df["odometer_km"], errors="coerce")
    df["cur_n"] = pd.to_numeric(df["current_km"], errors="coerce")
    df["cost_n"] = pd.to_numeric(df["cost"], errors="coerce")

    issues: list[dict] = []
    blocking: dict[int, list[str]] = {}

    def add(row, vid, msg, block=False):
        issues.append({"row": row, "vehicle_id": vid, "issue": msg, "blocking": block})
        if block:
            blocking.setdefault(row, []).append(msg)

    for r in df.itertuples(index=False):
        row = int(r.row)
        if pd.isna(r.vehicle_id):
            add(row, "(blank)", "vehicle_id is blank - row ignored", True)
            continue
        vid = r.vehicle_id

        if all(pd.isna(x) for x in (r.service_date, r.odometer_km, r.service_type, r.cost)):
            add(row, vid, "No service history: service_date, odometer_km, "
                          "service_type and cost are all blank", True)
            continue

        # service date
        if pd.isna(r.service_date):
            add(row, vid, "service_date is blank", True)
        elif pd.isna(r.date_p):
            add(row, vid, f"Invalid service_date '{r.service_date}' (use YYYY-MM-DD)", True)
        elif r.date_p > as_of_ts:
            add(row, vid, f"service_date {r.date_p.date()} is in the future", True)

        # odometer at service
        if pd.isna(r.odometer_km):
            add(row, vid, "odometer_km is blank", True)
        elif pd.isna(r.odo_n):
            add(row, vid, f"odometer_km '{r.odometer_km}' is not a number", True)
        elif r.odo_n < 0:
            add(row, vid, "odometer_km is negative", True)

        # current odometer
        if pd.isna(r.current_km):
            add(row, vid, "current_km is blank", True)
        elif pd.isna(r.cur_n):
            add(row, vid, f"current_km '{r.current_km}' is not a number", True)
        elif r.cur_n < 0:
            add(row, vid, "current_km is negative", True)

        if pd.notna(r.odo_n) and pd.notna(r.cur_n) and r.cur_n < r.odo_n:
            add(row, vid,
                f"Odometer inconsistency: current_km ({r.cur_n:,.0f}) is lower than "
                f"odometer_km at service ({r.odo_n:,.0f})", True)

        # cost (does not block the due rule, but is excluded from totals)
        if pd.isna(r.cost):
            add(row, vid, "cost is blank (excluded from cost totals)")
        elif pd.isna(r.cost_n):
            add(row, vid, f"cost '{r.cost}' is not a number (excluded from cost totals)")
        elif r.cost_n < 0:
            add(row, vid, "cost is negative (excluded from cost totals)")

        if pd.isna(r.vehicle_type):
            add(row, vid, "vehicle_type is blank")
        elif r.vehicle_type not in VALID_VEHICLE_TYPES:
            add(row, vid, f"Unexpected vehicle_type '{r.vehicle_type}' (expected Bus, Van or Car)")
        if pd.notna(r.service_type) and r.service_type not in VALID_SERVICE_TYPES:
            add(row, vid, f"Unexpected service_type '{r.service_type}'")

    df["cost_ok"] = df["cost_n"].notna() & (df["cost_n"] >= 0) & df["vehicle_id"].notna()
    dup = (
        df.duplicated(subset=["vehicle_id", "service_date", "odometer_km", "service_type"], keep="first")
        & df["vehicle_id"].notna() & df["service_date"].notna()
    )
    for r in df[dup].itertuples(index=False):
        add(int(r.row), r.vehicle_id, "Duplicate record (excluded from cost totals)")
    df.loc[dup, "cost_ok"] = False

    # ---- one row per vehicle: the latest valid service ----
    vehicle_rows, skipped_rows = [], []
    for vid, g in df[df["vehicle_id"].notna()].groupby("vehicle_id", sort=True):
        usable = g[g["date_p"].notna()]
        if usable.empty:
            msgs = []
            for rn in g["row"]:
                for m in blocking.get(int(rn), []):
                    if m not in msgs:
                        msgs.append(m)
            skipped_rows.append({"vehicle_id": vid, "reason": "; ".join(msgs) or "No usable service record"})
            continue
        last = usable.sort_values(["date_p", "row"]).iloc[-1]
        if int(last["row"]) in blocking:
            skipped_rows.append({"vehicle_id": vid, "reason": "; ".join(blocking[int(last["row"])])})
            continue
        vehicle_rows.append({
            "vehicle_id": vid,
            "vehicle_type": last["vehicle_type"],
            "last_service_date": last["date_p"],
            "last_service_type": last["service_type"],
            "odometer_km": float(last["odo_n"]),
            "current_km": float(last["cur_n"]),
        })

    vehicles = pd.DataFrame(vehicle_rows, columns=VEHICLE_COLUMNS)
    vehicles = _apply_due_rule(vehicles, as_of_ts)
    due = vehicles[vehicles["status"] != "OK"].copy()
    due["_rank"] = due["status"].map({"Overdue": 0, "Due": 1})
    due = (
        due.sort_values(["_rank", "km_over_limit", "days_over_limit"], ascending=[True, False, False])
        .drop(columns="_rank")
        .reset_index(drop=True)
    )

    skipped = pd.DataFrame(skipped_rows, columns=["vehicle_id", "reason"])
    issues_df = pd.DataFrame(issues, columns=["row", "vehicle_id", "issue", "blocking"])
    if not issues_df.empty:
        hard = issues_df["blocking"] & (
            issues_df["vehicle_id"].isin(set(skipped["vehicle_id"])) | (issues_df["vehicle_id"] == "(blank)")
        )
        issues_df["severity"] = np.where(hard, "Error", "Warning")
        ignored = issues_df["blocking"] & ~hard
        issues_df.loc[ignored, "issue"] = issues_df.loc[ignored, "issue"] + " - record ignored, latest valid record used"
    else:
        issues_df["severity"] = pd.Series(dtype=object)
    issues_df = issues_df.sort_values("row").reset_index(drop=True)[ISSUE_COLUMNS + ["blocking"]].drop(columns="blocking")

    return FleetResult(as_of_ts, vehicles, due, skipped, issues_df, df)


def _apply_due_rule(v: pd.DataFrame, as_of_ts: pd.Timestamp) -> pd.DataFrame:
    v = v.copy()
    if v.empty:
        for col in ["km_since_service", "days_since_service", "km_over_limit", "days_over_limit"]:
            v[col] = pd.Series(dtype="int64")
        v["status"] = pd.Series(dtype=object)
        v["due_reason"] = pd.Series(dtype=object)
        return v
    v["km_since_service"] = (v["current_km"] - v["odometer_km"]).astype(int)
    v["days_since_service"] = (as_of_ts - v["last_service_date"]).dt.days.astype(int)
    by_km = v["km_since_service"] >= DISTANCE_LIMIT_KM
    by_days = v["days_since_service"] >= TIME_LIMIT_DAYS
    overdue = (v["km_since_service"] >= DISTANCE_LIMIT_KM * OVERDUE_FACTOR) | (
        v["days_since_service"] >= TIME_LIMIT_DAYS * OVERDUE_FACTOR
    )
    v["status"] = np.select([overdue, by_km | by_days], ["Overdue", "Due"], default="OK")
    v["due_reason"] = np.select(
        [by_km & by_days, by_km, by_days],
        ["Distance and time", "Distance", "Time"],
        default="",
    )
    v["km_over_limit"] = (v["km_since_service"] - DISTANCE_LIMIT_KM).clip(lower=0)
    v["days_over_limit"] = (v["days_since_service"] - TIME_LIMIT_DAYS).clip(lower=0)
    return v


# --------------------------------------------------------------------------
# Cost summaries (all numbers computed here, never by the LLM)
# --------------------------------------------------------------------------
def cost_rows(result: FleetResult) -> pd.DataFrame:
    c = result.clean[result.clean["cost_ok"]].copy()
    c["vehicle_type"] = c["vehicle_type"].fillna("Unknown")
    return c


def cost_by_type(result: FleetResult) -> pd.DataFrame:
    c = cost_rows(result)
    cols = ["vehicle_type", "vehicles", "services", "total_cost", "avg_cost"]
    if c.empty:
        return pd.DataFrame(columns=cols)
    out = (
        c.groupby("vehicle_type")
        .agg(vehicles=("vehicle_id", "nunique"), services=("cost_n", "size"),
             total_cost=("cost_n", "sum"), avg_cost=("cost_n", "mean"))
        .reset_index()
        .sort_values("total_cost", ascending=False)
        .reset_index(drop=True)
    )
    out["total_cost"] = out["total_cost"].round(0)
    out["avg_cost"] = out["avg_cost"].round(0)
    return out[cols]


def cost_trend(result: FleetResult, freq: str = "M") -> pd.DataFrame:
    """Total cost per period (rows) and vehicle type (columns). freq: 'M' or 'Q'."""
    c = cost_rows(result)
    c = c[c["date_p"].notna()]
    if c.empty:
        return pd.DataFrame()
    c["period"] = c["date_p"].dt.to_period(freq).dt.start_time
    pivot = c.pivot_table(index="period", columns="vehicle_type", values="cost_n",
                          aggfunc="sum", fill_value=0)
    full = pd.date_range(pivot.index.min(), pivot.index.max(), freq="MS" if freq == "M" else "QS")
    return pivot.reindex(full, fill_value=0).rename_axis("period")


def period_change(trend_q: pd.DataFrame, as_of=None) -> pd.DataFrame:
    """Last two COMPLETE quarters per vehicle type (computed with pandas).

    A quarter that has not finished by `as_of` is left out so that a part-quarter
    is never compared with a full one.
    """
    cols = ["vehicle_type", "previous_period", "latest_period", "previous_cost", "latest_cost", "change_pct"]
    if as_of is not None and not trend_q.empty:
        as_of_ts = _as_ts(as_of)
        trend_q = trend_q[trend_q.index + pd.DateOffset(months=3) - pd.Timedelta(days=1) <= as_of_ts]
    if trend_q.empty or len(trend_q) < 2:
        return pd.DataFrame(columns=cols)
    prev_ts, last_ts = trend_q.index[-2], trend_q.index[-1]
    rows = []
    for vtype in trend_q.columns:
        prev, last = float(trend_q.loc[prev_ts, vtype]), float(trend_q.loc[last_ts, vtype])
        pct = round((last - prev) / prev * 100, 1) if prev > 0 else None
        rows.append({
            "vehicle_type": vtype,
            "previous_period": f"{prev_ts.year}-Q{prev_ts.quarter}",
            "latest_period": f"{last_ts.year}-Q{last_ts.quarter}",
            "previous_cost": round(prev), "latest_cost": round(last), "change_pct": pct,
        })
    return pd.DataFrame(rows, columns=cols)
