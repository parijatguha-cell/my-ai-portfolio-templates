"""Groq LLM helpers for the Fleet Maintenance Advisor.

Rules enforced here (see the AI-39 brief, section 04 and 05):
  * The LLM never decides which vehicles are due - it only receives the due list.
  * Every AI answer is validated; invalid output is rejected and a clear
    rule-based fallback is used instead.
  * Prompts only receive the columns they need (never the whole CSV).
  * No numbers are computed by the LLM - it only narrates pandas results.
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from fleet_logic import DISTANCE_LIMIT_KM, TIME_LIMIT_DAYS

PROMPT_DIR = Path(__file__).parent / "prompts"
DEFAULT_MODEL = "llama-3.3-70b-versatile"
WEEK_DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
NOTE_CHUNK = 20

NOTE_FIELDS = ["vehicle_id", "vehicle_type", "status", "due_reason",
               "km_since_service", "days_since_service", "last_service_type"]
SCHEDULE_FIELDS = ["vehicle_id", "vehicle_type", "status", "km_over_limit", "days_over_limit"]


class AIError(Exception):
    """A readable problem with the AI step (shown in the UI)."""


# --------------------------------------------------------------------------
# Low-level helpers
# --------------------------------------------------------------------------
def load_prompt(name: str) -> str:
    return (PROMPT_DIR / name).read_text(encoding="utf-8").strip()


def make_client(api_key: str | None):
    if not api_key:
        raise AIError("No GROQ_API_KEY found. Add it to Streamlit secrets or a .env file "
                      "(or paste it in the sidebar for this session).")
    from groq import Groq
    return Groq(api_key=api_key, timeout=45.0, max_retries=2)


def _friendly_error(exc: Exception) -> str:
    name = type(exc).__name__
    if name in ("AuthenticationError", "PermissionDeniedError"):
        return "Groq rejected the API key. Check GROQ_API_KEY."
    if name == "RateLimitError":
        return "Groq rate limit reached. Wait a minute and try again."
    if name in ("APIConnectionError", "APITimeoutError"):
        return "Could not reach the Groq API (network problem or timeout). Try again."
    if name in ("NotFoundError", "BadRequestError"):
        return f"Groq did not accept the request ({name}). Check the model name in the sidebar."
    return f"Groq API error ({name}): {str(exc)[:200]}"


def call_llm(client, model: str, system: str, user: str, *,
             json_mode: bool = True, temperature: float = 0.2, max_tokens: int = 2500) -> str:
    kwargs = dict(
        model=model,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
        temperature=temperature,
        max_tokens=max_tokens,
    )
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}
    try:
        resp = client.chat.completions.create(**kwargs)
        text = resp.choices[0].message.content
    except Exception as exc:  # network, auth, rate limit, bad model ...
        raise AIError(_friendly_error(exc)) from exc
    if not text or not str(text).strip():
        raise AIError("The model returned an empty answer.")
    return str(text).strip()


def parse_json_object(text: str) -> dict:
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE).strip()
    obj = json.loads(text)  # raises ValueError (JSONDecodeError) if invalid
    if not isinstance(obj, dict):
        raise ValueError("JSON root is not an object")
    return obj


def _records(df: pd.DataFrame, fields: list[str]) -> list[dict]:
    """Only the needed columns, as plain JSON types."""
    return json.loads(df[fields].to_json(orient="records"))


# --------------------------------------------------------------------------
# 1) Maintenance notes
# --------------------------------------------------------------------------
def fallback_note(row) -> str:
    return (f"Due by {str(row['due_reason']).lower()}: {int(row['km_since_service']):,} km and "
            f"{int(row['days_since_service'])} days since the last service "
            f"(limits: {DISTANCE_LIMIT_KM:,} km / {TIME_LIMIT_DAYS} days).")


def validate_notes(text: str, expected_ids: set[str]) -> tuple[dict, list[str]]:
    """Return ({vehicle_id: note}, problems). Unknown ids are dropped."""
    try:
        obj = parse_json_object(text)
        items = obj["notes"]
        if not isinstance(items, list):
            raise ValueError
    except (ValueError, KeyError, TypeError):
        return {}, ["The AI notes were not valid JSON in the expected format."]
    good, extra = {}, 0
    for item in items:
        if not isinstance(item, dict):
            continue
        vid, note = item.get("vehicle_id"), item.get("note")
        if vid not in expected_ids:
            extra += 1
            continue
        if isinstance(note, str) and note.strip() and vid not in good:
            good[vid] = note.strip()
    problems = []
    if extra:
        problems.append(f"The AI mentioned {extra} vehicle(s) that are not on the due list - ignored.")
    return good, problems


def generate_notes(client, model: str, due: pd.DataFrame) -> tuple[dict, list[str]]:
    """Return ({vehicle_id: (note, source)}, warnings)."""
    notes: dict[str, tuple[str, str]] = {}
    warnings: list[str] = []
    if due.empty:
        return notes, warnings
    system = load_prompt("maintenance_note.txt")
    api_failed = False
    for start in range(0, len(due), NOTE_CHUNK):
        chunk = due.iloc[start:start + NOTE_CHUNK]
        expected = set(chunk["vehicle_id"])
        good: dict[str, str] = {}
        if not api_failed:
            payload = {
                "rules": {"distance_limit_km": DISTANCE_LIMIT_KM, "time_limit_days": TIME_LIMIT_DAYS},
                "vehicles": _records(chunk, NOTE_FIELDS),
            }
            try:
                text = call_llm(client, model, system, "DATA:\n" + json.dumps(payload), max_tokens=3000)
                good, problems = validate_notes(text, expected)
                warnings.extend(problems)
            except AIError as exc:
                warnings.append(str(exc))
                api_failed = True
        for row in chunk.to_dict("records"):
            vid = row["vehicle_id"]
            if vid in good:
                notes[vid] = (good[vid], "AI")
            else:
                notes[vid] = (fallback_note(row), "Rule-based fallback")
    n_fb = sum(1 for _, src in notes.values() if src != "AI")
    if n_fb:
        warnings.append(f"{n_fb} vehicle(s) use a rule-based note because the AI note was unavailable or invalid.")
    return notes, warnings


# --------------------------------------------------------------------------
# 2) Weekly schedule (JSON)
# --------------------------------------------------------------------------
@dataclass
class ScheduleResult:
    entries: list[dict]
    json_obj: dict
    source: str                      # "AI" or "Rule-based fallback"
    warnings: list[str] = field(default_factory=list)


def validate_schedule(obj, due_ids: list[str], max_per_day: int) -> tuple[list[dict], list[str]]:
    """Strict check: the scheduled vehicle_ids must EXACTLY match the due list."""
    errors: list[str] = []
    if not isinstance(obj, dict) or not isinstance(obj.get("schedule"), list):
        return [], ['Output must be a JSON object with a "schedule" list.']
    entries, ids = [], []
    for i, item in enumerate(obj["schedule"], 1):
        if not isinstance(item, dict):
            errors.append(f"Entry {i} is not an object.")
            continue
        vid, day = item.get("vehicle_id"), item.get("day")
        if not isinstance(vid, str) or not isinstance(day, str):
            errors.append(f"Entry {i} needs text values for vehicle_id and day.")
            continue
        day_norm = day.strip().title()
        if day_norm not in WEEK_DAYS:
            errors.append(f"Entry {i} ({vid}) uses day '{day}', which is not allowed.")
            continue
        reason = item.get("reason")
        reason = reason.strip()[:200] if isinstance(reason, str) and reason.strip() else ""
        ids.append(vid)
        entries.append({"vehicle_id": vid, "day": day_norm, "reason": reason})
    due_set = set(due_ids)
    missing = sorted(due_set - set(ids))
    extra = sorted(set(ids) - due_set)
    dupes = sorted(v for v, n in Counter(ids).items() if n > 1)
    if missing:
        errors.append("Missing due vehicle(s): " + ", ".join(missing[:10]) + (" ..." if len(missing) > 10 else ""))
    if extra:
        errors.append("Vehicle(s) not on the due list were added: " + ", ".join(extra[:10]))
    if dupes:
        errors.append("Duplicate vehicle(s): " + ", ".join(dupes[:10]))
    for day, n in Counter(e["day"] for e in entries).items():
        if n > max_per_day:
            errors.append(f"{day} has {n} vehicles (maximum {max_per_day}).")
    return entries, errors


def schedule_matches_due(entries: list[dict], due_ids: list[str]) -> bool:
    ids = [e["vehicle_id"] for e in entries]
    return len(ids) == len(set(ids)) and set(ids) == set(due_ids)


def fallback_schedule(due: pd.DataFrame, max_per_day: int) -> list[dict]:
    """Deterministic schedule: due list is already sorted Overdue-first."""
    entries = []
    for i, row in enumerate(due.to_dict("records")):
        day = WEEK_DAYS[(i // max_per_day) % len(WEEK_DAYS)]
        entries.append({
            "vehicle_id": row["vehicle_id"], "day": day,
            "reason": f"{row['status']} by {str(row['due_reason']).lower()} (rule-based slot).",
        })
    return entries


def next_monday(as_of) -> date:
    d = as_of.date() if hasattr(as_of, "date") else as_of
    return d + timedelta(days=(7 - d.weekday()) % 7 or 7)


def _enrich(entries: list[dict], due: pd.DataFrame, week_start: date) -> list[dict]:
    meta = due.set_index("vehicle_id")
    out = []
    for e in entries:
        m = meta.loc[e["vehicle_id"]]
        status = str(m["status"])
        out.append({
            "date": (week_start + timedelta(days=WEEK_DAYS.index(e["day"]))).isoformat(),
            "day": e["day"],
            "vehicle_id": e["vehicle_id"],
            "vehicle_type": str(m["vehicle_type"]),
            "priority": "High" if status == "Overdue" else "Medium",
            "status": status,
            "reason": e["reason"] or f"{status} by {str(m['due_reason']).lower()}.",
        })
    out.sort(key=lambda x: (x["date"], 0 if x["status"] == "Overdue" else 1, x["vehicle_id"]))
    return out


def generate_schedule(client, model: str, due: pd.DataFrame, as_of, max_per_day: int = 6,
                      prompt_version: str = "v1") -> ScheduleResult:
    week_start = next_monday(as_of)
    n = len(due)
    warnings: list[str] = []
    if n == 0:
        return ScheduleResult([], _json_obj([], week_start, "none", model, as_of), "none", warnings)

    cap = max(int(max_per_day), math.ceil(n / len(WEEK_DAYS)))
    if cap != max_per_day:
        warnings.append(f"Daily limit raised to {cap} so all {n} due vehicles fit in one week.")
    due_ids = list(due["vehicle_id"])
    system = load_prompt(f"schedule_prompt_{prompt_version}.txt")
    payload = {
        "vehicle_count": n,
        "allowed_days": WEEK_DAYS,
        "max_vehicles_per_day": cap,
        "vehicles": _records(due, SCHEDULE_FIELDS),
    }
    accepted: list[dict] | None = None
    errors: list[str] = []
    for attempt in (1, 2):
        user = "DATA:\n" + json.dumps(payload)
        if attempt == 2:
            user += "\n\nYour previous answer was rejected: " + " ".join(errors) + " Fix this and answer again."
        try:
            text = call_llm(client, model, system, user, max_tokens=4000)
        except AIError as exc:
            warnings.append(str(exc))
            break  # an API failure will not be fixed by a retry
        try:
            obj = parse_json_object(text)
        except ValueError:
            errors = ["The output was not valid JSON."]
            warnings.append(f"Attempt {attempt}: the AI schedule was not valid JSON.")
            continue
        entries, errors = validate_schedule(obj, due_ids, cap)
        if not errors:
            accepted = entries
            break
        warnings.append(f"Attempt {attempt}: AI schedule rejected - " + " ".join(errors))

    if accepted is None:
        accepted = fallback_schedule(due, cap)
        source = "Rule-based fallback"
        warnings.append("Showing a rule-based fallback schedule because the AI schedule was unavailable or invalid.")
    else:
        source = "AI"
    final = _enrich(accepted, due, week_start)
    return ScheduleResult(final, _json_obj(final, week_start, source, model, as_of), source, warnings)


def _json_obj(entries, week_start, source, model, as_of) -> dict:
    return {
        "week_starting": week_start.isoformat(),
        "as_of_date": (as_of.date() if hasattr(as_of, "date") else as_of).isoformat(),
        "drafted_by": source if source != "AI" else f"AI ({model})",
        "total_vehicles": len(entries),
        "schedule": entries,
    }


# --------------------------------------------------------------------------
# 3) Cost trend summary
# --------------------------------------------------------------------------
_NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")


def _numbers(text: str) -> list[float]:
    out = []
    for m in _NUM.findall(text):
        try:
            out.append(float(m.replace(",", "").rstrip(".")))
        except ValueError:
            pass
    return out


def unsupported_numbers(text: str, payload: dict) -> list[float]:
    """Numbers in the AI text that do not appear in the pandas figures it was given."""
    allowed = _numbers(json.dumps(payload))
    bad = [n for n in _numbers(text)
           if not any(abs(n - a) <= max(0.5, 0.01 * abs(a)) for a in allowed)]
    return sorted(set(bad))


def build_cost_payload(by_type: pd.DataFrame, trend_q: pd.DataFrame, change: pd.DataFrame) -> dict:
    quarterly = []
    for ts, row in trend_q.iterrows():
        item = {"period": f"{ts.year}-Q{ts.quarter}"}
        item.update({str(k): round(float(v)) for k, v in row.items()})
        quarterly.append(item)
    return {
        "currency": "INR",
        "by_vehicle_type": json.loads(by_type.to_json(orient="records")),
        "quarterly_total_cost": quarterly,
        "latest_vs_previous_quarter": json.loads(change.to_json(orient="records")),
        "note": "The latest quarter may be incomplete.",
    }


def validate_cost_summary(text: str) -> tuple[dict, list[str]]:
    try:
        obj = parse_json_object(text)
        headline, points = obj["headline"], obj["points"]
        if not isinstance(headline, str) or not headline.strip():
            raise ValueError
        if not isinstance(points, list) or not points or not all(isinstance(p, str) and p.strip() for p in points):
            raise ValueError
    except (ValueError, KeyError, TypeError):
        return {}, ["The cost summary was not valid JSON with a headline and points."]
    return {"headline": headline.strip(), "points": [p.strip() for p in points[:6]]}, []


def generate_cost_summary(client, model: str, payload: dict) -> tuple[dict, list[str]]:
    """Return ({headline, points}, warnings). Raises AIError if no valid summary."""
    system = load_prompt("cost_summary.txt")
    user = "DATA:\n" + json.dumps(payload)
    problems: list[str] = []
    for attempt in (1, 2):
        text = call_llm(client, model, system, user, max_tokens=1200)
        summary, problems = validate_cost_summary(text)
        if summary:
            break
    if not summary:
        raise AIError(problems[0] + " Try again.")
    warnings = []
    bad = unsupported_numbers(summary["headline"] + " " + " ".join(summary["points"]), payload)
    if bad:
        shown = ", ".join(f"{b:,.0f}" if b == int(b) else f"{b:,.1f}" for b in bad[:6])
        warnings.append(f"The AI used figure(s) that are not in the computed tables ({shown}). "
                        "Trust the tables above, not the text.")
    return summary, warnings
