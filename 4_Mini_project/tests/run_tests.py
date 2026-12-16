"""Run the AI-39 tests and write test-log.md.

  python tests/run_tests.py                       offline tests (no API key needed, LLM is mocked)
  python tests/run_tests.py --live                also calls the real Groq API (needs GROQ_API_KEY)
  python tests/run_tests.py --live --prompt-version v2     live tests with the v2 schedule prompt

Offline tests check the due logic, data-error handling and the validation of AI output.
Live tests check what the real model does and are appended to test-log.md.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import platform
import re
import sys
import types
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402

import ai_helpers as ai  # noqa: E402
import fleet_logic as fl  # noqa: E402

AS_OF = date(2026, 12, 15)
HEADER = "vehicle_id,vehicle_type,service_date,odometer_km,current_km,service_type,cost\n"
SAMPLE = ROOT / "data" / "fleet_service.csv"
LOG = ROOT / "test-log.md"
LIVE_START, LIVE_END = "<!-- LIVE:START -->", "<!-- LIVE:END -->"

TESTS: list[dict] = []


def test(name, inp, expected):
    def deco(fn):
        TESTS.append({"name": name, "input": inp, "expected": expected, "fn": fn})
        return fn
    return deco


# ---------------------------------------------------------------- helpers
def days_ago(n: int) -> str:
    return (AS_OF - timedelta(days=n)).isoformat()


def assess(*lines: str):
    raw = fl.load_csv(io.StringIO(HEADER + "\n".join(lines) + "\n"))
    return fl.assess_fleet(raw, AS_OF)


def status_of(res, vid):
    return res.vehicles.set_index("vehicle_id").loc[vid, "status"]


class FakeClient:
    """Mimics groq.Groq().chat.completions.create(); replays canned replies."""

    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []
        self.chat = types.SimpleNamespace(completions=types.SimpleNamespace(create=self._create))

    def _create(self, **kw):
        self.calls.append(kw)
        r = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(r, Exception):
            raise r
        msg = types.SimpleNamespace(content=r)
        return types.SimpleNamespace(choices=[types.SimpleNamespace(message=msg)])


def sample_result():
    return fl.assess_fleet(fl.load_csv(SAMPLE), AS_OF)


def sched_json(ids, day="Monday"):
    return json.dumps({"schedule": [{"vehicle_id": i, "day": day, "reason": "r"} for i in ids]})


# ---------------------------------------------------------------- tests
@test("Sample CSV loads with 100+ rows and all columns", "data/fleet_service.csv", "rows >= 100, 7 columns")
def _():
    raw = fl.load_csv(SAMPLE)
    assert len(raw) >= 100, len(raw)
    assert list(raw.columns) == fl.REQUIRED_COLUMNS


@test("Wrong file: missing column", "CSV without 'cost' column", "DataError naming the missing column")
def _():
    try:
        fl.load_csv(io.StringIO("vehicle_id,vehicle_type\nA,Bus\n"))
    except fl.DataError as e:
        assert "cost" in str(e)
    else:
        raise AssertionError("no error raised")


@test("Empty file", "0-byte upload", "DataError 'file is empty'")
def _():
    try:
        fl.load_csv(io.StringIO(""))
    except fl.DataError as e:
        assert "empty" in str(e).lower()
    else:
        raise AssertionError("no error raised")


@test("Header-only file", "header row, no data", "DataError 'no data rows'")
def _():
    try:
        fl.load_csv(io.StringIO(HEADER))
    except fl.DataError as e:
        assert "no data" in str(e).lower()
    else:
        raise AssertionError("no error raised")


@test("Distance rule at the limit", "10,000 km since service, 44 days", "Due, reason Distance")
def _():
    r = assess(f"V1,Van,{days_ago(44)},40000,50000,General,3000")
    assert status_of(r, "V1") == "Due"
    assert r.due.iloc[0]["due_reason"] == "Distance"


@test("Distance rule just below the limit", "9,999 km, 105 days", "OK (not due)")
def _():
    r = assess(f"V1,Van,{days_ago(105)},40000,49999,General,3000")
    assert status_of(r, "V1") == "OK" and r.due.empty


@test("Time rule at the limit", "180 days, 500 km", "Due, reason Time")
def _():
    r = assess(f"V1,Car,{days_ago(180)},40000,40500,General,3000")
    assert status_of(r, "V1") == "Due"
    assert r.due.iloc[0]["due_reason"] == "Time"


@test("Time rule just below the limit", "179 days, 500 km", "OK (not due)")
def _():
    r = assess(f"V1,Car,{days_ago(179)},40000,40500,General,3000")
    assert status_of(r, "V1") == "OK"


@test("Overdue status", "12,000 km (V1) / 216 days (V2) / 10,000 km (V3)", "V1 Overdue, V2 Overdue, V3 Due")
def _():
    r = assess(f"V1,Bus,{days_ago(30)},40000,52000,General,1",
               f"V2,Bus,{days_ago(216)},40000,40100,General,1",
               f"V3,Bus,{days_ago(30)},40000,50000,General,1")
    assert [status_of(r, v) for v in ("V1", "V2", "V3")] == ["Overdue", "Overdue", "Due"]
    assert list(r.due["vehicle_id"])[-1] == "V3"  # overdue sorted first


@test("Both rules trigger", "10,500 km and 200 days", "Due, reason 'Distance and time'")
def _():
    r = assess(f"V1,Bus,{days_ago(200)},40000,50500,General,1")
    assert r.due.iloc[0]["due_reason"] == "Distance and time"


@test("Latest service record is used", "old record (due) + new record (fine)", "OK, last_service_date = newest")
def _():
    r = assess(f"V1,Van,{days_ago(400)},10000,50000,Brake,1",
               f"V1,Van,{days_ago(10)},49000,50000,General,1")
    row = r.vehicles.iloc[0]
    assert row["status"] == "OK" and row["odometer_km"] == 49000


@test("EDGE: vehicle with no service history", "VAN-9 with blank service fields",
      "Not in due list; skipped and flagged 'No service history'")
def _():
    r = assess("VAN-9,Van,,,18000,,", f"V1,Van,{days_ago(10)},1000,2000,General,1")
    assert "VAN-9" not in set(r.due["vehicle_id"]) | set(r.vehicles["vehicle_id"])
    assert "VAN-9" in set(r.skipped["vehicle_id"])
    assert r.issues["issue"].str.contains("No service history").any()


@test("EDGE: odometer lower than the last service", "odometer_km 60,000 > current_km 52,000",
      "Skipped and flagged, never guessed as due")
def _():
    r = assess(f"V1,Car,{days_ago(10)},60000,52000,General,1")
    assert r.vehicles.empty and r.due.empty
    assert r.skipped.iloc[0]["vehicle_id"] == "V1"
    assert r.issues["issue"].str.contains("lower than").any()


@test("Invalid date text is flagged", "service_date '15/13/2026'", "Skipped with 'Invalid service_date'")
def _():
    r = assess("V1,Car,15/13/2026,1000,2000,General,1")
    assert "V1" in set(r.skipped["vehicle_id"])
    assert r.issues["issue"].str.contains("Invalid service_date").any()


@test("Future service date is flagged", "service_date after the as-of date", "Skipped with 'in the future'")
def _():
    r = assess(f"V1,Car,{(AS_OF + timedelta(days=5)).isoformat()},1000,2000,General,1")
    assert "V1" in set(r.skipped["vehicle_id"])
    assert r.issues["issue"].str.contains("future").any()


@test("Non-numeric odometer is flagged", "odometer_km 'abc'", "Skipped with 'not a number'")
def _():
    r = assess(f"V1,Car,{days_ago(10)},abc,2000,General,1")
    assert "V1" in set(r.skipped["vehicle_id"])
    assert r.issues["issue"].str.contains("not a number").any()


@test("Due logic on the whole sample matches an independent check", "sample CSV, as-of 2026-12-15",
      "every due/non-due vehicle agrees with a plain-Python recalculation")
def _():
    r = sample_result()
    raw = fl.load_csv(SAMPLE)
    raw = raw[raw["service_date"].notna()].copy()
    raw["d"] = pd.to_datetime(raw["service_date"])
    expected_due = set()
    skipped = set(r.skipped["vehicle_id"])
    for vid, g in raw.groupby("vehicle_id"):
        if vid in skipped:
            continue
        last = g.sort_values("d").iloc[-1]
        km = float(last["current_km"]) - float(last["odometer_km"])
        days = (pd.Timestamp(AS_OF) - last["d"]).days
        if km >= 10000 or days >= 180:
            expected_due.add(vid)
    assert set(r.due["vehicle_id"]) == expected_due, expected_due ^ set(r.due["vehicle_id"])
    assert len(expected_due) > 0


@test("Sample: bad vehicles are skipped, not due", "VAN-901 and CAR-902 in sample",
      "both in skipped list, neither in due list")
def _():
    r = sample_result()
    assert {"VAN-901", "CAR-902"} <= set(r.skipped["vehicle_id"])
    assert not ({"VAN-901", "CAR-902"} & set(r.due["vehicle_id"]))


@test("Cost totals computed by pandas", "sample CSV", "total by type equals a manual sum of valid costs")
def _():
    r = sample_result()
    raw = fl.load_csv(SAMPLE)
    raw["c"] = pd.to_numeric(raw["cost"], errors="coerce")
    for _, row in fl.cost_by_type(r).iterrows():
        manual = raw.loc[raw["vehicle_type"] == row["vehicle_type"], "c"].sum()
        assert abs(manual - row["total_cost"]) < 1, (row["vehicle_type"], manual, row["total_cost"])


@test("Negative cost excluded from totals and flagged", "cost -500 and cost 1,000",
      "total = 1000, warning raised")
def _():
    r = assess(f"V1,Car,{days_ago(10)},1000,2000,General,-500",
               f"V2,Car,{days_ago(10)},1000,2000,General,1000")
    assert fl.cost_by_type(r)["total_cost"].sum() == 1000
    assert r.issues["issue"].str.contains("negative").any()


@test("Notes validator ignores invented vehicles and fills gaps",
      "AI note for a vehicle not on the list, and one vehicle missing",
      "extra ignored, missing one gets a rule-based note")
def _():
    r = assess(f"A,Bus,{days_ago(200)},1000,12000,General,1", f"B,Bus,{days_ago(200)},1000,12000,General,1")
    reply = json.dumps({"notes": [{"vehicle_id": "A", "note": "Due."}, {"vehicle_id": "ZZZ", "note": "x"}]})
    notes, warns = ai.generate_notes(FakeClient(reply), "m", r.due)
    assert set(notes) == {"A", "B"} and "ZZZ" not in notes
    assert notes["A"][1] == "AI" and notes["B"][1] == "Rule-based fallback"
    assert any("not on the due list" in w for w in warns)


@test("Schedule check passes when ids match exactly", "AI returns every due id once", "no errors")
def _():
    _, errs = ai.validate_schedule(json.loads(sched_json(["A", "B", "C"])), ["A", "B", "C"], 6)
    assert errs == []


@test("Schedule rejected: a due vehicle is missing", "AI omits 'C'", "error names C")
def _():
    _, errs = ai.validate_schedule(json.loads(sched_json(["A", "B"])), ["A", "B", "C"], 6)
    assert any("Missing" in e and "C" in e for e in errs)


@test("Schedule rejected: AI adds a vehicle", "AI adds 'X'", "error names X")
def _():
    _, errs = ai.validate_schedule(json.loads(sched_json(["A", "B", "C", "X"])), ["A", "B", "C"], 6)
    assert any("not on the due list" in e and "X" in e for e in errs)


@test("Schedule rejected: duplicate, bad day, over capacity", "dup id / 'Sunday' / 3 on one day (max 2)",
      "each produces an error")
def _():
    _, e1 = ai.validate_schedule(json.loads(sched_json(["A", "A", "B"])), ["A", "B"], 6)
    assert any("Duplicate" in e for e in e1)
    bad_day = {"schedule": [{"vehicle_id": "A", "day": "Sunday", "reason": ""}]}
    _, e2 = ai.validate_schedule(bad_day, ["A"], 6)
    assert any("not allowed" in e for e in e2)
    _, e3 = ai.validate_schedule(json.loads(sched_json(["A", "B", "C"])), ["A", "B", "C"], 2)
    assert any("maximum" in e for e in e3)


@test("Schedule retry: first answer invalid, second valid", "reply 1 = broken JSON, reply 2 = correct",
      "AI schedule accepted after 1 retry, ids match")
def _():
    r = assess(f"A,Bus,{days_ago(200)},1000,12000,General,1", f"B,Bus,{days_ago(200)},1000,12000,General,1")
    fake = FakeClient("not json at all", sched_json(["A", "B"]))
    res = ai.generate_schedule(fake, "m", r.due, AS_OF, 6)
    assert res.source == "AI" and len(fake.calls) == 2
    assert ai.schedule_matches_due(res.entries, list(r.due["vehicle_id"]))


@test("Schedule fallback when the AI keeps failing", "AI omits a vehicle twice",
      "rule-based schedule shown with a clear warning; ids match the due list exactly")
def _():
    r = sample_result()
    ids = list(r.due["vehicle_id"])
    fake = FakeClient(sched_json(ids[:-1]))
    res = ai.generate_schedule(fake, "m", r.due, AS_OF, 6)
    assert res.source == "Rule-based fallback"
    assert any("fallback" in w.lower() for w in res.warnings)
    assert ai.schedule_matches_due(res.entries, ids)


@test("API error handled", "Groq raises a connection error", "fallback schedule + readable message, no crash")
def _():
    class APIConnectionError(Exception):
        pass
    r = assess(f"A,Bus,{days_ago(200)},1000,12000,General,1")
    res = ai.generate_schedule(FakeClient(APIConnectionError("boom")), "m", r.due, AS_OF, 6)
    assert res.source == "Rule-based fallback"
    assert any("Could not reach the Groq API" in w for w in res.warnings)


@test("Missing API key handled", "make_client(None)", "AIError with clear message")
def _():
    try:
        ai.make_client(None)
    except ai.AIError as e:
        assert "GROQ_API_KEY" in str(e)
    else:
        raise AssertionError("no error raised")


@test("Empty due list never calls the AI", "no vehicles due", "empty schedule, 0 API calls")
def _():
    r = assess(f"A,Bus,{days_ago(5)},1000,1500,General,1")
    fake = FakeClient("x")
    res = ai.generate_schedule(fake, "m", r.due, AS_OF, 6)
    assert res.entries == [] and fake.calls == []


@test("Prompts get only the needed columns (never the whole CSV)", "capture the user message sent to the model",
      "no service_date / cost / odometer columns in the payload")
def _():
    r = sample_result()
    fake = FakeClient(sched_json(list(r.due["vehicle_id"])))
    ai.generate_schedule(fake, "m", r.due, AS_OF, 6)
    user = fake.calls[0]["messages"][1]["content"]
    payload = json.loads(user.split("DATA:\n", 1)[1])
    keys = set().union(*[set(v) for v in payload["vehicles"]])
    assert keys <= set(ai.SCHEDULE_FIELDS), keys
    assert "service_date" not in user and "cost" not in user and "odometer" not in user
    assert len(payload["vehicles"]) == len(r.due) < len(fl.load_csv(SAMPLE))


@test("Cost summary guard flags invented figures", "AI text quotes 9,999,999", "figure reported as unsupported")
def _():
    payload = {"by_vehicle_type": [{"vehicle_type": "Bus", "total_cost": 539450}]}
    assert ai.unsupported_numbers("Bus spent 539,450 in total.", payload) == []
    assert ai.unsupported_numbers("Bus spent 9,999,999 in total.", payload) == [9999999.0]


@test("No hardcoded API key in the repo", "scan source files for 'gsk_' and a git-ignored .env",
      "no key found; .env and secrets.toml are git-ignored")
def _():
    for p in list(ROOT.glob("*.py")) + list((ROOT / "tests").glob("*.py")) + list(ROOT.glob("*.md")):
        text = p.read_text(encoding="utf-8", errors="ignore")
        assert not re.search(r"gsk_[A-Za-z0-9]{10,}", text), p.name
    ignore = (ROOT / ".gitignore").read_text()
    assert ".env" in ignore and "secrets.toml" in ignore
    assert (ROOT / ".env.example").exists()


# ---------------------------------------------------------------- live tests
BAD_WORDS = re.compile(r"\b(worn|failing|failure|faulty|defect\w*|leak\w*|broken|damaged|malfunction\w*)\b", re.I)


def run_live(prompt_version: str):
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
    key = os.getenv("GROQ_API_KEY")
    if not key:
        print("GROQ_API_KEY not set - skipping live tests.")
        return None
    model = os.getenv("GROQ_MODEL") or ai.DEFAULT_MODEL
    client = ai.make_client(key)
    r = sample_result()
    results = []

    def rec(name, ok, detail=""):
        results.append((name, "PASS" if ok else "FAIL", detail))
        print(("PASS " if ok else "FAIL "), name, detail)

    notes, warns = ai.generate_notes(client, model, r.due)
    n_ai = sum(1 for _, s in notes.values() if s == "AI")
    rec("L1 Notes: every due vehicle has an AI note", n_ai == len(r.due), f"{n_ai}/{len(r.due)} AI notes")
    rec("L2 Notes: no vehicles added or removed", set(notes) == set(r.due["vehicle_id"]))
    rec("L3 Notes: no mechanical diagnosis wording",
        not any(BAD_WORDS.search(n) for n, _ in notes.values()))
    sched = ai.generate_schedule(client, model, r.due, AS_OF, 6, prompt_version)
    rec(f"L4 Schedule ({prompt_version}): accepted from AI without fallback", sched.source == "AI",
        "; ".join(sched.warnings)[:200])
    rec(f"L5 Schedule ({prompt_version}): ids exactly match due list",
        ai.schedule_matches_due(sched.entries, list(r.due["vehicle_id"])))
    one = r.due.iloc[:1]
    s1 = ai.generate_schedule(client, model, one, AS_OF, 6, prompt_version)
    rec(f"L6 Schedule ({prompt_version}): single due vehicle", s1.source == "AI" and len(s1.entries) == 1)
    q = fl.cost_trend(r, "Q")
    payload = ai.build_cost_payload(fl.cost_by_type(r), q, fl.period_change(q, AS_OF))
    try:
        summary, cw = ai.generate_cost_summary(client, model, payload)
        rec("L7 Cost summary: valid JSON", True)
        rec("L8 Cost summary: no figures outside the pandas tables", not cw, "; ".join(cw)[:200])
    except ai.AIError as exc:
        rec("L7 Cost summary: valid JSON", False, str(exc))
        rec("L8 Cost summary: no figures outside the pandas tables", False, "no summary")
    return model, results


def write_log(offline_rows, live_block: str | None):
    passed = sum(1 for r in offline_rows if r[4] == "PASS")
    old_live = ""
    if LOG.exists():
        m = re.search(re.escape(LIVE_START) + r"(.*?)" + re.escape(LIVE_END), LOG.read_text(), re.S)
        old_live = m.group(1) if m else ""
    live = old_live
    if live_block:
        live = (old_live.replace("_No live run recorded yet._", "").rstrip() + "\n\n" + live_block).strip("\n")
        live = "\n" + live + "\n"
    if not live.strip():
        live = ("\n_No live run recorded yet._ Run `python tests/run_tests.py --live` with your "
                "GROQ_API_KEY set, then run it again with `--prompt-version v2`, and write the honest "
                "comparison in the README.\n")
    lines = [
        "# Test log", "",
        f"Last offline run: {datetime.now():%Y-%m-%d %H:%M} | as-of date used: {AS_OF} | "
        f"Python {platform.python_version()} | pandas {pd.__version__}", "",
        "## Offline tests (pandas logic + validation of AI output; the LLM is mocked)", "",
        f"**{passed} / {len(offline_rows)} passed**", "",
        "| # | Test | Input | Expected | Result |", "|---|------|-------|----------|--------|",
    ]
    for r in offline_rows:
        lines.append("| " + " | ".join(str(x).replace("|", "/") for x in r) + " |")
    lines += ["", "## Live Groq tests", "", LIVE_START + live + LIVE_END, ""]
    LOG.write_text("\n".join(lines), encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--prompt-version", default="v1", choices=["v1", "v2"])
    args = ap.parse_args()

    rows = []
    for i, t in enumerate(TESTS, 1):
        try:
            t["fn"]()
            res = "PASS"
        except Exception as exc:  # noqa: BLE001
            res = "FAIL"
            print(f"FAIL T{i:02d} {t['name']}: {type(exc).__name__}: {exc}")
        rows.append((f"T{i:02d}", t["name"], t["input"], t["expected"], res))
        print(f"{res}  T{i:02d}  {t['name']}")

    live_block = None
    if args.live:
        out = run_live(args.prompt_version)
        if out:
            model, results = out
            live_block = (f"### Live run {datetime.now():%Y-%m-%d %H:%M} | model `{model}` | "
                          f"schedule prompt `{args.prompt_version}`\n\n| Test | Result | Detail |\n|---|---|---|\n"
                          + "\n".join(f"| {n} | {s} | {d.replace('|', '/')} |" for n, s, d in results))
    write_log(rows, live_block)
    failed = [r for r in rows if r[4] == "FAIL"]
    print(f"\n{len(rows) - len(failed)}/{len(rows)} offline tests passed. Log written to {LOG.name}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
