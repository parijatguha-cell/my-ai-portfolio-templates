"""Generate the synthetic sample dataset data/fleet_service.csv (seeded, reproducible).

Synthetic data only - no real personal or confidential information.
Includes two deliberately bad vehicles to demonstrate data-error handling:
  VAN-901  no service history (blank service fields)
  CAR-902  odometer at service is higher than the current odometer
"""
import csv
import random
from datetime import date, timedelta
from pathlib import Path

random.seed(39)
AS_OF = date(2026, 12, 15)
FLEET = [("BUS", "Bus", 12, 28000, (80_000, 320_000)),
         ("VAN", "Van", 15, 20000, (40_000, 180_000)),
         ("CAR", "Car", 18, 12000, (15_000, 120_000))]
SERVICES = ["Oil change", "General", "Brake", "Tyre"]
WEIGHTS = [0.35, 0.30, 0.15, 0.20]
BASE = {"Oil change": (2500, 4500), "Brake": (4000, 9000), "Tyre": (8000, 26000), "General": (3000, 8000)}
MULT = {"Bus": 1.8, "Van": 1.25, "Car": 1.0}


def cost_for(service, vtype, when):
    months = (when.year - 2025) * 12 + when.month - 1
    value = random.uniform(*BASE[service]) * MULT[vtype] * (1 + 0.012 * months)
    return int(round(value / 50.0) * 50)


rows = []
for prefix, vtype, count, km_year, (lo, hi) in FLEET:
    for i in range(1, count + 1):
        vid = f"{prefix}-{i:03d}"
        current = random.randint(lo, hi)
        days = int(random.triangular(8, 250, 85))
        km_since = int(days / 365 * km_year * random.uniform(0.5, 1.3))
        when, odo = AS_OF - timedelta(days=days), current - km_since
        history = []
        for _ in range(random.choice([2, 3, 3, 4])):
            if odo <= 500:
                break
            svc = random.choices(SERVICES, WEIGHTS)[0]
            history.append((when, odo, svc, cost_for(svc, vtype, when)))
            gap = random.randint(110, 200)
            when = when - timedelta(days=gap)
            odo = odo - int(gap / 365 * km_year * random.uniform(0.7, 1.3))
        for when_i, odo_i, svc, cost in reversed(history):
            rows.append([vid, vtype, when_i.isoformat(), odo_i, current, svc, cost])

# Deliberate edge cases
rows.append(["VAN-901", "Van", "", "", 18450, "", ""])
rows.append(["CAR-902", "Car", "2026-09-10", 60250, 52100, "General", 4200])

out = Path(__file__).resolve().parent.parent / "data" / "fleet_service.csv"
with out.open("w", newline="", encoding="utf-8") as f:
    w = csv.writer(f, lineterminator="\n")
    w.writerow(["vehicle_id", "vehicle_type", "service_date", "odometer_km",
                "current_km", "service_type", "cost"])
    w.writerows(rows)
print(f"Wrote {len(rows)} rows to {out}")
