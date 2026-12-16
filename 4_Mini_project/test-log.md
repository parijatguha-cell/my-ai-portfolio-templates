# Test log

Last offline run: 2026-12-15 08:50 | as-of date used: 2026-12-15 | Python 3.12.3 | pandas 3.0.6

## Offline tests (pandas logic + validation of AI output; the LLM is mocked)

**33 / 33 passed**

| # | Test | Input | Expected | Result |
|---|------|-------|----------|--------|
| T01 | Sample CSV loads with 100+ rows and all columns | data/fleet_service.csv | rows >= 100, 7 columns | PASS |
| T02 | Wrong file: missing column | CSV without 'cost' column | DataError naming the missing column | PASS |
| T03 | Empty file | 0-byte upload | DataError 'file is empty' | PASS |
| T04 | Header-only file | header row, no data | DataError 'no data rows' | PASS |
| T05 | Distance rule at the limit | 10,000 km since service, 44 days | Due, reason Distance | PASS |
| T06 | Distance rule just below the limit | 9,999 km, 105 days | OK (not due) | PASS |
| T07 | Time rule at the limit | 180 days, 500 km | Due, reason Time | PASS |
| T08 | Time rule just below the limit | 179 days, 500 km | OK (not due) | PASS |
| T09 | Overdue status | 12,000 km (V1) / 216 days (V2) / 10,000 km (V3) | V1 Overdue, V2 Overdue, V3 Due | PASS |
| T10 | Both rules trigger | 10,500 km and 200 days | Due, reason 'Distance and time' | PASS |
| T11 | Latest service record is used | old record (due) + new record (fine) | OK, last_service_date = newest | PASS |
| T12 | EDGE: vehicle with no service history | VAN-9 with blank service fields | Not in due list; skipped and flagged 'No service history' | PASS |
| T13 | EDGE: odometer lower than the last service | odometer_km 60,000 > current_km 52,000 | Skipped and flagged, never guessed as due | PASS |
| T14 | Invalid date text is flagged | service_date '15/13/2026' | Skipped with 'Invalid service_date' | PASS |
| T15 | Future service date is flagged | service_date after the as-of date | Skipped with 'in the future' | PASS |
| T16 | Non-numeric odometer is flagged | odometer_km 'abc' | Skipped with 'not a number' | PASS |
| T17 | Due logic on the whole sample matches an independent check | sample CSV, as-of 2026-12-15 | every due/non-due vehicle agrees with a plain-Python recalculation | PASS |
| T18 | Sample: bad vehicles are skipped, not due | VAN-901 and CAR-902 in sample | both in skipped list, neither in due list | PASS |
| T19 | Cost totals computed by pandas | sample CSV | total by type equals a manual sum of valid costs | PASS |
| T20 | Negative cost excluded from totals and flagged | cost -500 and cost 1,000 | total = 1000, warning raised | PASS |
| T21 | Notes validator ignores invented vehicles and fills gaps | AI note for a vehicle not on the list, and one vehicle missing | extra ignored, missing one gets a rule-based note | PASS |
| T22 | Schedule check passes when ids match exactly | AI returns every due id once | no errors | PASS |
| T23 | Schedule rejected: a due vehicle is missing | AI omits 'C' | error names C | PASS |
| T24 | Schedule rejected: AI adds a vehicle | AI adds 'X' | error names X | PASS |
| T25 | Schedule rejected: duplicate, bad day, over capacity | dup id / 'Sunday' / 3 on one day (max 2) | each produces an error | PASS |
| T26 | Schedule retry: first answer invalid, second valid | reply 1 = broken JSON, reply 2 = correct | AI schedule accepted after 1 retry, ids match | PASS |
| T27 | Schedule fallback when the AI keeps failing | AI omits a vehicle twice | rule-based schedule shown with a clear warning; ids match the due list exactly | PASS |
| T28 | API error handled | Groq raises a connection error | fallback schedule + readable message, no crash | PASS |
| T29 | Missing API key handled | make_client(None) | AIError with clear message | PASS |
| T30 | Empty due list never calls the AI | no vehicles due | empty schedule, 0 API calls | PASS |
| T31 | Prompts get only the needed columns (never the whole CSV) | capture the user message sent to the model | no service_date / cost / odometer columns in the payload | PASS |
| T32 | Cost summary guard flags invented figures | AI text quotes 9,999,999 | figure reported as unsupported | PASS |
| T33 | No hardcoded API key in the repo | scan source files for 'gsk_' and a git-ignored .env | no key found; .env and secrets.toml are git-ignored | PASS |

## Live Groq tests

<!-- LIVE:START -->
_No live run recorded yet._ Run `python tests/run_tests.py --live` with your GROQ_API_KEY set, then run it again with `--prompt-version v2`, and write the honest comparison in the README.
<!-- LIVE:END -->
